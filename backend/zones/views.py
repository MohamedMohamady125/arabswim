from django.db.models import Count, Q
from django.db.models.functions import Lower

from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.permissions import IsAdminOrReadOnly
from core.uploads import validate_image
from championships.models import Championship
from championships.serializers import ChampionshipListSerializer
from importer.parsers.base import format_centiseconds
from medals.models import Medal
from swimmers.models import Swimmer
from swimmers.serializers import SwimmerListSerializer
from teams.models import Team
from teams.serializers import TeamListSerializer
from .models import Zone, ZoneBoardMember
from .serializers import (
    ZoneBoardMemberSerializer, ZoneCreateUpdateSerializer,
    ZoneDetailSerializer, ZoneListSerializer,
)
from . import aggregates


def _records_name_q(member_names, club_field='swimmer__club', result_field='swimmer__results__team'):
    """OR of case-insensitive name matches across the member clubs — mirrors the
    team records/stats name filter, widened to the member set."""
    q = Q()
    for n in member_names:
        q |= Q(**{f'{club_field}__iexact': n}) | Q(**{f'{result_field}__iexact': n})
    return q


class ZoneViewSet(viewsets.ModelViewSet):
    queryset = Zone.objects.select_related('country').prefetch_related('trophies')
    permission_classes = [IsAdminOrReadOnly]
    pagination_class = None
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ['name']
    ordering_fields = ['name', 'founded_year']

    def get_serializer_class(self):
        if self.action == 'list':
            return ZoneListSerializer
        if self.action in ('create', 'update', 'partial_update'):
            return ZoneCreateUpdateSerializer
        return ZoneDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        country = self.request.query_params.get('country')
        if country:
            # Postel's Law: a non-numeric id matches nothing instead of 500ing
            qs = qs.filter(country_id=country) if str(country).isdigit() else qs.none()
        return qs

    # ── aggregation helpers ──────────────────────────────────────
    def _club_names_lc(self, zone):
        """Lower-cased names of this zone's member clubs."""
        return [n.lower() for n in Team.objects.filter(zone=zone).values_list('name', flat=True)]

    def _roster(self, club_names_lc):
        """Swimmers whose CURRENT club is a member club (case-insensitive),
        matching the single-current-club domain rule and the team swimmer
        count — so a swimmer who moved on isn't counted in two zones."""
        if not club_names_lc:
            return Swimmer.objects.none()
        return (Swimmer.objects.annotate(club_lc=Lower('club'))
                .filter(club_lc__in=club_names_lc, is_relay_team=False)
                .select_related('nationality'))

    def _medal_qs(self, roster_ids, club_names_lc):
        """Medals of roster swimmers, won while swimming for a member club
        (case-insensitive team match)."""
        if not roster_ids or not club_names_lc:
            return Medal.objects.none()
        return (Medal.objects.filter(swimmer_id__in=roster_ids)
                .annotate(team_lc=Lower('result__team'))
                .filter(team_lc__in=club_names_lc))

    @action(detail=True, methods=['get'])
    def profile(self, request, pk=None):
        zone = self.get_object()
        clubs = Team.objects.filter(zone=zone).select_related('country')
        club_lc = self._club_names_lc(zone)
        roster = self._roster(club_lc)
        roster_ids = list(roster.values_list('id', flat=True))
        meets = Championship.objects.filter(zone=zone, is_published=True).select_related('country')

        counts = {'gold': 0, 'silver': 0, 'bronze': 0, 'total': 0}
        by_type = {'GOLD': 'gold', 'SILVER': 'silver', 'BRONZE': 'bronze'}
        for row in self._medal_qs(roster_ids, club_lc).values('medal_type').annotate(n=Count('id')):
            key = by_type.get(row['medal_type'])
            if key:
                counts[key] = row['n']
                counts['total'] += row['n']

        return Response({
            'zone': ZoneDetailSerializer(zone).data,
            'board': ZoneBoardMemberSerializer(zone.board_members.all(), many=True).data,
            'clubs': TeamListSerializer(clubs, many=True).data,
            'roster': SwimmerListSerializer(roster, many=True).data,
            'meets': ChampionshipListSerializer(meets, many=True).data,
            'medal_counts': counts,
        })

    @action(detail=True, methods=['get'])
    def medals(self, request, pk=None):
        zone = self.get_object()
        club_lc = self._club_names_lc(zone)
        roster_ids = list(self._roster(club_lc).values_list('id', flat=True))
        qs = (self._medal_qs(roster_ids, club_lc)
              .select_related('swimmer', 'championship', 'championship__country', 'event', 'result')
              .order_by('-championship__date'))
        rows = [{
            'id': m.id,
            'medal_type': m.medal_type,
            'swimmer_id': m.swimmer_id,
            'swimmer_name': m.swimmer.name,
            'event_name': m.event.name,
            'event_id': m.event_id,
            'championship_id': m.championship_id,
            'championship_name': m.championship.name,
            'championship_pool': m.championship.pool,
            'championship_date': str(m.championship.date),
            'championship_country': m.championship.country.name if m.championship.country else '',
            'team': m.result.team if m.result else '',
            'time': format_centiseconds(m.result.time_centiseconds) if m.result and m.result.time_centiseconds else '',
            'fina_points': m.result.fina_points if m.result else None,
            'is_relay': m.event.is_relay,
        } for m in qs]
        return Response(rows)

    # ── club-parity report endpoints (aggregated over member clubs) ──
    @action(detail=True, methods=['get'])
    def records(self, request, pk=None):
        """Records held by swimmers of the zone's member clubs."""
        from records.models import Record
        zone = self.get_object()
        names = aggregates.member_club_names(zone)
        if not names:
            return Response([])
        records = (Record.objects.filter(_records_name_q(names))
                   .select_related('swimmer', 'swimmer__nationality', 'event', 'country')
                   .distinct().order_by('event__sort_order', 'event__distance'))
        data = [{
            'id': r.id,
            'record_type': r.record_type,
            'event_name': r.event.name,
            'swimmer_id': r.swimmer_id,
            'swimmer_name': r.swimmer.name,
            'nationality_code': r.swimmer.nationality.code if r.swimmer.nationality else '',
            'nationality_flag': r.swimmer.nationality.flag_url if r.swimmer.nationality else '',
            'time': format_centiseconds(r.time_centiseconds),
            'pool': r.pool,
            'date': r.result_date,
            'sex': r.swimmer.sex,
            'age_category': r.age_category,
            'meet_name': r.meet_name,
            'location': r.location,
            'is_relay': r.event.is_relay,
            'photo': r.swimmer.photo.url if r.swimmer.photo else None,
            'country_code': (r.country.code if r.country_id else
                             (r.swimmer.nationality.code if r.swimmer.nationality else '')),
            'country_name': (r.country.name if r.country_id else
                             (r.swimmer.nationality.name if r.swimmer.nationality else '')),
        } for r in records]
        return Response(data)

    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        """Aggregate stats across the zone's member clubs."""
        from records.models import Record
        zone = self.get_object()
        names = aggregates.member_club_names(zone)
        if names:
            swimmers = (Swimmer.objects.filter(_records_name_q(names, club_field='club', result_field='results__team'))
                        .exclude(is_relay_team=True).distinct())
            records_count = Record.objects.filter(_records_name_q(names)).distinct().count()
        else:
            swimmers = Swimmer.objects.none()
            records_count = 0
        swimmer_ids = list(swimmers.values_list('id', flat=True))
        results_qs = aggregates.full_report_results(zone)
        medals_qs = aggregates.full_report_medals(zone)
        total_medals = medals_qs.aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        )
        champ_count = results_qs.values('championship').distinct().count()
        best_fina = (results_qs.filter(fina_points__isnull=False)
                     .order_by('-fina_points').select_related('swimmer', 'event').first())
        top_medalist = (medals_qs.values('swimmer_id', 'swimmer__name')
                        .annotate(count=Count('id')).order_by('-count').first())
        return Response({
            'swimmers': len(swimmer_ids),
            'results': results_qs.count(),
            'championships': champ_count,
            'medals': total_medals,
            'records': records_count,
            'best_fina': {
                'points': best_fina.fina_points,
                'swimmer_name': best_fina.swimmer.name,
                'swimmer_id': best_fina.swimmer_id,
                'event_name': best_fina.event.name,
            } if best_fina else None,
            'top_medalist': {
                'swimmer_id': top_medalist['swimmer_id'],
                'swimmer_name': top_medalist['swimmer__name'],
                'count': top_medalist['count'],
            } if top_medalist else None,
        })

    @action(detail=True, methods=['get'])
    def times(self, request, pk=None):
        """Every swim of the zone's roster (same shape as the team Times tab)."""
        zone = self.get_object()
        results = (aggregates.full_report_results(zone)
                   .select_related('swimmer', 'swimmer__nationality', 'championship', 'championship__country', 'event')
                   .order_by('event__sort_order', 'event__distance', 'time_centiseconds'))
        event_filter = request.query_params.get('event')
        gender = request.query_params.get('gender')
        year = request.query_params.get('year')
        if event_filter:
            results = results.filter(event_id=event_filter) if event_filter.isdigit() else results.none()
        if gender:
            results = results.filter(swimmer__sex=gender)
        if year:
            results = results.filter(championship__date__year=int(year)) if year.isdigit() else results.none()
        data = [{
            'id': r.id,
            'event_name': r.event.name,
            'event_id': r.event.id,
            'is_relay': r.event.is_relay,
            'swimmer_id': r.swimmer.id,
            'swimmer_name': r.swimmer.name,
            'swimmer_sex': r.swimmer.sex,
            'time': r.formatted_time,
            'time_centiseconds': r.time_centiseconds,
            'fina_points': r.fina_points,
            'championship_name': r.championship.name,
            'championship_date': str(r.championship.date),
            'championship_location': r.championship.location,
            'championship_country': r.championship.country.name if r.championship.country else '',
            'pool': r.championship.pool,
            'team': r.team,
            'age_at_competition': r.age_at_competition,
        } for r in results]
        return Response(data)

    @action(detail=True, methods=['get'])
    def progression(self, request, pk=None):
        """Time progression for the zone's swimmers by stroke."""
        from django.db.models import Min
        zone = self.get_object()
        stroke = request.query_params.get('stroke', 'Freestyle')
        pool = request.query_params.get('pool', 'LCM')

        def _fmt_cs(cs):
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            return f'{minutes}:{seconds:02d}.{centis:02d}' if minutes else f'{seconds}.{centis:02d}'

        base_qs = aggregates.full_report_results(zone).filter(
            swimmer__is_relay_team=False, championship__pool=pool, event__is_relay=False,
            event__stroke=stroke, time_centiseconds__gt=0,
        )
        event_stats = (base_qs.values('event_id', 'event__name', 'event__sort_order')
                       .annotate(count=Count('id'), best=Min('time_centiseconds'))
                       .order_by('event__sort_order', 'event__distance'))
        lines = []
        for es in event_stats:
            chrono = (base_qs.filter(event_id=es['event_id'])
                      .select_related('championship', 'swimmer').order_by('-championship__date')[:5])
            points = [{
                'date': r.championship.date.isoformat(),
                'time': _fmt_cs(r.time_centiseconds),
                'time_cs': r.time_centiseconds,
                'meet': r.championship.name,
                'swimmer': r.swimmer.name,
                'fina': r.fina_points,
            } for r in reversed(list(chrono))]
            if points:
                lines.append({'event_id': es['event_id'], 'event_name': es['event__name'], 'points': points})
        return Response(lines)

    @action(detail=True, methods=['get'], url_path='season-progression')
    def season_progression(self, request, pk=None):
        """Season-by-season squad level for the zone, one pool and sex."""
        zone = self.get_object()
        pool = request.query_params.get('pool', 'LCM')
        gender = request.query_params.get('gender', 'M')
        if gender not in ('M', 'F'):
            gender = 'M'

        def _fmt_cs(cs):
            minutes, rest = divmod(int(cs), 6000)
            seconds, centis = divmod(rest, 100)
            return f'{minutes}:{seconds:02d}.{centis:02d}' if minutes else f'{seconds}.{centis:02d}'

        rows = (aggregates.full_report_results(zone)
                .filter(swimmer__is_relay_team=False, event__is_relay=False, is_hc=False,
                        championship__pool=pool, swimmer__sex=gender, time_centiseconds__gt=0)
                .exclude(event__stroke='Open Water')
                .values_list('championship__date__year', 'swimmer_id', 'swimmer__name', 'event_id',
                             'event__name', 'event__stroke', 'event__distance', 'event__sort_order',
                             'time_centiseconds', 'fina_points'))
        years, events = {}, {}
        for year, sid, sname, eid, ename, stroke, dist, order, cs, pts in rows:
            y = years.setdefault(year, {'swimmers': {}, 'swims': 0, 'best': None})
            y['swims'] += 1
            pts = pts or 0
            if pts > y['swimmers'].get(sid, 0) or sid not in y['swimmers']:
                y['swimmers'][sid] = pts
            if y['best'] is None or pts > y['best'][0]:
                y['best'] = (pts, sname, sid, ename, cs)
            ev = events.setdefault(eid, {'event_id': eid, 'name': ename, 'stroke': stroke,
                                         'distance': dist, 'order': order or 0, 'seasons': {}})
            cur = ev['seasons'].get(year)
            if cur is None or cs < cur['cs']:
                ev['seasons'][year] = {'cs': cs, 'time': _fmt_cs(cs), 'swimmer': sname,
                                       'swimmer_id': sid, 'points': pts}
        seasons = sorted(years)
        squad = []
        for year in seasons:
            y = years[year]
            scored = [p for p in y['swimmers'].values() if p > 0]
            b = y['best']
            squad.append({
                'year': year, 'swimmers': len(y['swimmers']), 'swims': y['swims'],
                'avg_points': round(sum(scored) / len(scored)) if scored else 0,
                'best_points': b[0] if b else 0,
                'best_swimmer': b[1] if b else '', 'best_swimmer_id': b[2] if b else None,
                'best_event': b[3] if b else '', 'best_time': _fmt_cs(b[4]) if b else '',
            })
        out = []
        for ev in sorted(events.values(), key=lambda e: (e['order'], e['distance'] or 0)):
            ys = sorted(ev['seasons'])
            first, last = ev['seasons'][ys[0]], ev['seasons'][ys[-1]]
            best_year = min(ys, key=lambda yy: ev['seasons'][yy]['cs'])
            out.append({
                'event_id': ev['event_id'], 'name': ev['name'], 'stroke': ev['stroke'],
                'distance': ev['distance'],
                'seasons': {str(yy): ev['seasons'][yy] for yy in ys},
                'record_year': best_year,
                'change_cs': last['cs'] - first['cs'] if len(ys) > 1 else None,
                'change_pct': round((last['cs'] - first['cs']) / first['cs'] * 100, 2) if len(ys) > 1 else None,
                'from_year': ys[0], 'to_year': ys[-1],
            })
        return Response({'pool': pool, 'gender': gender, 'seasons': seasons, 'squad': squad, 'events': out})

    @action(detail=True, methods=['get'])
    def depth(self, request, pk=None):
        """Squad depth per event across the zone's member clubs."""
        from django.db.models import Min, Max
        zone = self.get_object()
        pool = request.query_params.get('pool', 'LCM')
        gender = request.query_params.get('gender')

        def _fmt_cs(cs):
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            return f'{minutes}:{seconds:02d}.{centis:02d}' if minutes else f'{seconds}.{centis:02d}'

        base = aggregates.full_report_results(zone).filter(
            swimmer__is_relay_team=False, event__is_relay=False,
            time_centiseconds__gt=0, championship__pool=pool,
        )
        if gender in ('M', 'F'):
            base = base.filter(swimmer__sex=gender)

        event_id = request.query_params.get('event')
        if event_id:
            if not event_id.isdigit():
                event_id = 0
            rows = (base.filter(event_id=event_id)
                    .select_related('swimmer', 'championship', 'event').order_by('time_centiseconds'))
            seen, swimmers, event = set(), [], None
            for r in rows:
                event = event or r.event
                if r.swimmer_id in seen:
                    continue
                seen.add(r.swimmer_id)
                sw = r.swimmer
                dob = getattr(sw, 'date_of_birth', None)
                swimmers.append({
                    'swimmer_id': sw.id, 'name': sw.name, 'sex': sw.sex,
                    'birth_year': dob.year if dob else getattr(sw, 'birth_year', None),
                    'photo': sw.photo.url if sw.photo else None,
                    'time': _fmt_cs(r.time_centiseconds), 'time_cs': r.time_centiseconds,
                    'fina_points': r.fina_points, 'age': r.age_at_competition,
                    'meet_id': r.championship_id, 'meet_name': r.championship.name,
                    'date': str(r.championship.date) if r.championship.date else None,
                    'round_type': r.round_type,
                })
            if event is None:
                from core.models import Event
                event = Event.objects.filter(id=event_id).first()
            return Response({
                'event': {'id': event.id, 'name': event.name, 'stroke': event.stroke,
                          'distance': event.distance} if event else None,
                'pool': pool, 'gender': gender or '',
                # keep the team-shaped key so the shared DepthTab renders unchanged
                'team': {'id': zone.id, 'name': zone.name, 'is_academy': False, 'is_national_team': False},
                'swimmers': swimmers,
            })

        best = (base.values('event_id', 'event__name', 'event__stroke', 'event__distance',
                            'event__sort_order', 'swimmer_id', 'swimmer__name')
                .annotate(best_cs=Min('time_centiseconds'), best_fina=Max('fina_points')))
        events = {}
        for row in best:
            eid = row['event_id']
            ev = events.setdefault(eid, {
                'event_id': eid, 'event_name': row['event__name'],
                'stroke': row['event__stroke'], 'distance': row['event__distance'],
                'sort_order': row['event__sort_order'] or 0, 'swimmers': [],
            })
            ev['swimmers'].append({
                'swimmer_id': row['swimmer_id'], 'name': row['swimmer__name'],
                'time': _fmt_cs(row['best_cs']), 'time_cs': row['best_cs'],
                'fina_points': row['best_fina'],
            })
        out = []
        for ev in events.values():
            ev['swimmers'].sort(key=lambda s: (s['time_cs'], s['name'] or ''))
            out.append({
                'event_id': ev['event_id'], 'event_name': ev['event_name'],
                'stroke': ev['stroke'], 'distance': ev['distance'],
                'swimmer_count': len(ev['swimmers']), 'top': ev['swimmers'][:5],
            })
        out.sort(key=lambda e: (events[e['event_id']]['sort_order'], e['distance']))
        return Response(out)

    @action(detail=True, methods=['get'])
    def prediction(self, request, pk=None):
        """Project next-season best times per swimmer/event across member clubs."""
        from datetime import date
        from django.db.models import Min
        from importer.points import calculate_points
        zone = self.get_object()
        pool = request.query_params.get('pool', 'LCM')
        current_year = date.today().year

        def _fmt_cs(cs):
            cs = int(round(cs))
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            return f'{minutes}:{seconds:02d}.{centis:02d}' if minutes else f'{seconds}.{centis:02d}'

        seasonal = (aggregates.full_report_results(zone)
                    .filter(swimmer__is_relay_team=False, event__is_relay=False,
                            championship__pool=pool, time_centiseconds__gt=0)
                    .values('swimmer_id', 'swimmer__name', 'swimmer__sex', 'swimmer__birth_year',
                            'event_id', 'event__name', 'event__stroke', 'event__distance',
                            'championship__date__year')
                    .annotate(best_cs=Min('time_centiseconds'))
                    .order_by('swimmer_id', 'event_id', 'championship__date__year'))

        club_rec = {}
        for r in (aggregates.full_report_results(zone)
                  .filter(swimmer__is_relay_team=False, event__is_relay=False, is_hc=False,
                          championship__pool=pool, time_centiseconds__gt=0)
                  .order_by('time_centiseconds')
                  .values('event_id', 'swimmer__sex', 'swimmer_id', 'swimmer__name', 'time_centiseconds')):
            club_rec.setdefault((r['event_id'], r['swimmer__sex']), r)

        groups = {}
        for row in seasonal:
            key = (row['swimmer_id'], row['event_id'])
            groups.setdefault(key, {
                'swimmer_id': row['swimmer_id'], 'swimmer_name': row['swimmer__name'],
                'event_id': row['event_id'], 'event_name': row['event__name'],
                'sex': row['swimmer__sex'], 'birth_year': row['swimmer__birth_year'],
                'stroke': row['event__stroke'], 'distance': row['event__distance'], 'seasons': [],
            })['seasons'].append({'year': row['championship__date__year'], 'best_cs': row['best_cs']})

        items = []
        for g in groups.values():
            seasons = g['seasons']
            last_year = seasons[-1]['year']
            if len(seasons) < 2 or last_year < current_year - 2:
                continue
            fit = seasons[-4:]
            n = len(fit)
            mean_x = sum(s['year'] for s in fit) / n
            mean_y = sum(s['best_cs'] for s in fit) / n
            sxx = sum((s['year'] - mean_x) ** 2 for s in fit)
            if sxx == 0:
                continue
            slope = sum((s['year'] - mean_x) * (s['best_cs'] - mean_y) for s in fit) / sxx
            current_best = seasons[-1]['best_cs']
            predicted_cs = current_best + slope
            predicted_cs = max(current_best * 0.92, min(current_best * 1.08, predicted_cs))
            delta_cs = predicted_cs - current_best
            delta_pct = round((delta_cs / current_best) * 100, 2)
            trend = 'improving' if delta_cs < -25 else 'declining' if delta_cs > 25 else 'steady'
            rec = club_rec.get((g['event_id'], g['sex']))
            rec_cs = rec['time_centiseconds'] if rec else None
            items.append({
                'swimmer_id': g['swimmer_id'], 'swimmer_name': g['swimmer_name'],
                'event_id': g['event_id'], 'event_name': g['event_name'], 'sex': g['sex'],
                'age': (current_year - g['birth_year']) if g['birth_year'] else None,
                'stroke': g['stroke'], 'distance': g['distance'],
                'current_points': calculate_points(current_best, g['event_name'], g['sex'], pool),
                'predicted_points': calculate_points(int(round(predicted_cs)), g['event_name'], g['sex'], pool),
                'club_record': _fmt_cs(rec_cs) if rec_cs else None,
                'club_record_cs': rec_cs,
                'club_record_holder': rec['swimmer__name'] if rec else None,
                'club_record_holder_id': rec['swimmer_id'] if rec else None,
                'beats_club_record': bool(rec_cs and round(predicted_cs) < rec_cs),
                'pool': pool,
                'seasons': [{'year': s['year'], 'best_cs': s['best_cs'], 'best': _fmt_cs(s['best_cs'])}
                            for s in seasons],
                'current_best': _fmt_cs(current_best), 'current_best_cs': current_best,
                'predicted': _fmt_cs(predicted_cs), 'predicted_cs': int(round(predicted_cs)),
                'delta_cs': int(round(delta_cs)), 'delta_pct': delta_pct,
                'target_year': last_year + 1, 'trend': trend,
            })
        items.sort(key=lambda x: x['delta_pct'])

        swimmers = {i['swimmer_id'] for i in items}
        up = [i for i in items if i['trend'] == 'improving']
        by_stroke = {}
        for i in items:
            b = by_stroke.setdefault(i['stroke'], {'stroke': i['stroke'], 'n': 0, 'sum': 0.0})
            b['n'] += 1
            b['sum'] += i['delta_pct']
        summary = {
            'swimmers': len(swimmers), 'projections': len(items), 'improving': len(up),
            'steady': sum(1 for i in items if i['trend'] == 'steady'),
            'declining': sum(1 for i in items if i['trend'] == 'declining'),
            'swimmers_improving': len({i['swimmer_id'] for i in up}),
            'avg_gain_pct': round(-sum(i['delta_pct'] for i in up) / len(up), 2) if up else 0,
            'record_threats': sum(1 for i in items if i['beats_club_record']),
            'target_year': max((i['target_year'] for i in items), default=current_year + 1),
            'by_stroke': sorted(
                ({'stroke': b['stroke'], 'count': b['n'], 'avg_pct': round(b['sum'] / b['n'], 2)}
                 for b in by_stroke.values() if b['n'] >= 3),
                key=lambda b: b['avg_pct']),
        }
        return Response({'pool': pool, 'items': items[:400], 'summary': summary,
                         'next_meets': self._meet_outlook(zone)})

    def _meet_outlook(self, zone):
        """Upcoming-meet medal outlook for the zone (its member clubs combined).
        A zone behaves like a club — it never races as a national team."""
        try:
            from predictions.views import _upcoming_qs, _get_or_compute
        except Exception:
            return []
        names = {n.strip().lower() for n in aggregates.member_club_names(zone)}
        if not names:
            return []
        out = []
        for ch in _upcoming_qs()[:8]:
            national = bool(ch.classification_id) and ch.classification.name in ('National', 'Other')
            # Mirror the team outlook for a club (never a national team): keep
            # National/Other meets in the zone's own country, matched by club name.
            if not national:
                continue
            if ch.country_id != zone.country_id:
                continue
            try:
                data = _get_or_compute(ch).data or {}
            except Exception:
                continue
            exp = {'gold': 0.0, 'silver': 0.0, 'bronze': 0.0}
            chances = []
            for ev in data.get('events', []):
                for f in ev.get('field', []):
                    if (f.get('club') or '').strip().lower() not in names:
                        continue
                    exp['gold'] += (f.get('p_gold') or 0) / 100
                    exp['silver'] += (f.get('p_silver') or 0) / 100
                    exp['bronze'] += (f.get('p_bronze') or 0) / 100
                    if (f.get('p_medal') or 0) >= 15:
                        chances.append({
                            'swimmer_id': f.get('swimmer_id'), 'name': f.get('name'),
                            'event': ev.get('event'), 'gender': ev.get('gender'),
                            'age_group': ev.get('age_group'), 'seed': f.get('seed'),
                            'p_medal': f.get('p_medal'), 'p_gold': f.get('p_gold'),
                            'status': f.get('status'), 'place_range': f.get('place_range'),
                        })
            if not chances:
                continue
            chances.sort(key=lambda c: (-(c['p_gold'] or 0), -(c['p_medal'] or 0)))
            out.append({
                'id': ch.id, 'name': ch.name, 'date': ch.date, 'end_date': ch.end_date,
                'pool': ch.pool, 'location': ch.location,
                'expected': {k: round(v, 1) for k, v in exp.items()},
                'expected_total': round(sum(exp.values()), 1),
                'gold_favourites': sum(1 for c in chances if (c['p_gold'] or 0) >= 50),
                'medal_chances': len(chances), 'chances': chances[:8],
            })
            if len(out) == 2:
                break
        return out

    @action(detail=True, methods=['get'])
    def ranking(self, request, pk=None):
        """Rank the zones of this zone's country by medals won by their clubs."""
        zone = self.get_object()
        rows = []
        peers = Zone.objects.filter(country=zone.country)
        for z in peers:
            counts = {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0}
            for r in (aggregates.full_report_medals(z)
                      .values('medal_type').annotate(n=Count('id'))):
                if r['medal_type'] in counts:
                    counts[r['medal_type']] = r['n']
            total = counts['GOLD'] + counts['SILVER'] + counts['BRONZE']
            rows.append({
                'zone_id': z.id, 'zone_name': z.name,
                'logo': z.logo.url if z.logo else None,
                'gold': counts['GOLD'], 'silver': counts['SILVER'],
                'bronze': counts['BRONZE'], 'total': total,
            })
        rows.sort(key=lambda r: (-r['total'], r['zone_name']))
        return Response(rows)


class ZoneBoardMemberViewSet(viewsets.ModelViewSet):
    queryset = ZoneBoardMember.objects.select_related('zone')
    serializer_class = ZoneBoardMemberSerializer
    permission_classes = [IsAdminOrReadOnly]
    pagination_class = None
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        qs = super().get_queryset()
        zone = self.request.query_params.get('zone')
        if zone:
            qs = qs.filter(zone_id=zone) if str(zone).isdigit() else qs.none()
        return qs
