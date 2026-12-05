from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.db.models import Count, Max, Q

from .models import Team, Trophy, BoardMember, TrainingSession
from .serializers import (
    TeamListSerializer, TeamDetailSerializer, TeamCreateUpdateSerializer, TrophySerializer,
    BoardMemberSerializer, TrainingSessionSerializer
)


class TrainingSessionViewSet(viewsets.ModelViewSet):
    """Monthly training calendar entries for clubs and academies."""
    queryset = TrainingSession.objects.select_related('team', 'academy')
    serializer_class = TrainingSessionSerializer
    pagination_class = None

    def get_permissions(self):
        from core.permissions import CanManageTrainingSession
        return [CanManageTrainingSession()]

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get('team'):
            qs = qs.filter(team_id=p['team'])
        if p.get('academy'):
            qs = qs.filter(academy_id=p['academy'])
        # Zone roll-up: all sessions of the zone's member clubs.
        zone = p.get('zone')
        if zone:
            qs = qs.filter(team__zone_id=zone) if str(zone).isdigit() else qs.none()
        month = p.get('month')  # YYYY-MM
        if month:
            try:
                y, m = month.split('-')
                qs = qs.filter(date__year=int(y), date__month=int(m))
            except ValueError:
                pass
        return qs
from swimmers.serializers import SwimmerListSerializer
from swimmers.models import Swimmer
from championships.models import Result
from medals.models import Medal


class TeamViewSet(viewsets.ModelViewSet):
    queryset = Team.objects.select_related('country').prefetch_related('trophies')
    pagination_class = None

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        # Batch swimmer counts in 1 query instead of N+1 (club is a text
        # field, not FK, so Django annotation doesn't work here).
        from django.db.models.functions import Lower
        counts = dict(
            Swimmer.objects.values(club_lower=Lower('club'))
            .annotate(n=Count('id')).values_list('club_lower', 'n')
        )
        teams = list(qs)
        for t in teams:
            t.swimmers_count_annotated = counts.get(t.name.lower(), 0)
        serializer = self.get_serializer(teams, many=True)
        return Response(serializer.data)

    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name']
    ordering_fields = ['name', 'founded_year']
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        # Club/federation accounts may edit their own team's portal;
        # everything else (create/destroy/merge/dedupe) stays admin-only.
        if self.action in ('update', 'partial_update', 'upload_logo', 'upload_banner'):
            from core.permissions import CanManageTeamPortal
            return [CanManageTeamPortal()]
        return super().get_permissions()

    def perform_update(self, serializer):
        # Renaming a club must carry its roster along: swimmers/results are
        # linked to clubs by name string, not FK.
        old_name = serializer.instance.name
        # The owner account fills in its page; what the page IS (its name,
        # country and kind) stays with Arab Swim. Renaming also rewrites every
        # result and roster line, so it is never an owner's call.
        from core.permissions import is_admin
        if not is_admin(self.request.user):
            # 'zone' is organizational: which zone a club belongs to is Arab
            # Swim's call, not the owner's — otherwise an owner could slot
            # their club into any zone and skew that zone's aggregates.
            for locked in ('name', 'country', 'is_national_team', 'is_academy', 'zone'):
                serializer.validated_data.pop(locked, None)
        # A country picked by hand locks it against import re-stamping —
        # manual edits always win.
        if 'country' in serializer.validated_data:
            serializer.validated_data['country_manually_set'] = True
        team = serializer.save()
        if team.name != old_name:
            Result.objects.filter(team__iexact=old_name).update(team=team.name)
            Swimmer.objects.filter(club__iexact=old_name).update(club=team.name)

    def get_serializer_class(self):
        if self.action == 'list':
            return TeamListSerializer
        if self.action in ['create', 'update', 'partial_update']:
            return TeamCreateUpdateSerializer
        return TeamDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        country = self.request.query_params.get('country')
        is_national = self.request.query_params.get('is_national_team')
        if country:
            qs = qs.filter(country_id=country) if country.isdigit() else qs.none()
        if is_national and is_national.lower() in ('true', 'false'):
            qs = qs.filter(is_national_team=is_national.lower() == 'true')
        is_academy = self.request.query_params.get('is_academy')
        if is_academy and is_academy.lower() in ('true', 'false'):
            qs = qs.filter(is_academy=is_academy.lower() == 'true')
        return qs

    # ── helpers for full-report logic ──────────────────────────────
    def _roster_ids(self, team):
        """Swimmer IDs (non-relay) who have competed for this team."""
        return (
            Result.objects.filter(team__iexact=team.name, swimmer__is_relay_team=False)
            .values_list('swimmer_id', flat=True).distinct()
        )

    def _roster_seasons(self, team):
        """{swimmer_id: {years}} — the seasons (calendar years) each swimmer
        was with this team.

        A swimmer belongs to the squad of every year they raced for the team,
        and to no other: someone who swam here in 2021 and moved on is in the
        2021 squad only. The "current club" on a profile counts for the
        current year — unless the swimmer's latest swim on file was already
        for this team, in which case their results tell the whole story (a
        swimmer last seen here in 2021 is not in this year's squad).
        """
        from django.utils import timezone
        seasons = {}
        rows = (Result.objects
                .filter(team__iexact=team.name, swimmer__is_relay_team=False)
                .values_list('swimmer_id', 'championship__date__year').distinct())
        for sid, year in rows:
            seasons.setdefault(sid, set()).add(year)
        current = list(Swimmer.objects.filter(club__iexact=team.name, is_relay_team=False)
                       .values_list('id', flat=True))
        if current:
            this_year = timezone.localdate().year
            last_team = {}
            for sid, name in (Result.objects.filter(swimmer_id__in=current)
                              .order_by('swimmer_id', '-championship__date', '-id')
                              .values_list('swimmer_id', 'team')):
                last_team.setdefault(sid, name)
            mine = team.name.strip().lower()
            for sid in current:
                if (last_team.get(sid) or '').strip().lower() != mine:
                    seasons.setdefault(sid, set()).add(this_year)
        return seasons

    def _other_arab_club_names(self, team):
        """Names of other Arab clubs (non-national) in the system."""
        return list(
            Team.objects.filter(is_national_team=False)
            .exclude(name__iexact=team.name)
            .values_list('name', flat=True)
        )

    def _full_report_results(self, team):
        """All results for roster swimmers, excluding other Arab clubs.

        Includes: this club, foreign clubs, national teams.
        Excludes: other Arab clubs in our system.
        """
        roster = self._roster_ids(team)
        qs = Result.objects.filter(swimmer_id__in=roster)
        for name in self._other_arab_club_names(team):
            qs = qs.exclude(team__iexact=name)
        return qs

    def _full_report_medals(self, team):
        """All medals for roster swimmers, excluding other Arab clubs."""
        roster = self._roster_ids(team)
        qs = Medal.objects.filter(swimmer_id__in=roster, result__isnull=False)
        for name in self._other_arab_club_names(team):
            qs = qs.exclude(result__team__iexact=name)
        return qs

    # ── endpoints ───────────────────────────────────────────────
    @action(detail=True, methods=['get'])
    def profile(self, request, pk=None):
        team = self.get_object()
        serializer = TeamDetailSerializer(team)

        # Roster
        # Everyone who has raced for the team, plus swimmers whose current
        # club is set to it (e.g. added by an admin before their first
        # result) — a manual club assignment always shows. Same scope as
        # the swimmer count in /stats/.
        roster = Swimmer.objects.filter(
            Q(id__in=self._roster_ids(team)) | Q(club__iexact=team.name),
            is_relay_team=False,
        ).select_related('nationality').distinct()
        roster_data = SwimmerListSerializer(roster, many=True).data
        seasons = self._roster_seasons(team)
        for row in roster_data:
            row['seasons'] = sorted(seasons.get(row['id'], ()), reverse=True)
        roster_years = sorted({y for row in roster_data for y in row['seasons']}, reverse=True)

        # Best swimmers: by max FINA points across full report
        best_swimmers = (
            self._full_report_results(team)
            .filter(swimmer__is_relay_team=False)
            .values('swimmer__id', 'swimmer__name', 'swimmer__nationality__name',
                    'swimmer__nationality__code', 'swimmer__nationality__flag_url')
            .annotate(max_fina=Max('fina_points'))
            .filter(max_fina__isnull=False, max_fina__gt=0)
            .order_by('-max_fina')[:10]
        )
        best_list = [
            {
                'swimmer_id': s['swimmer__id'],
                'name': s['swimmer__name'],
                'nationality': s['swimmer__nationality__name'],
                'nationality_code': s['swimmer__nationality__code'],
                'flag_url': s['swimmer__nationality__flag_url'],
                'fina_points': s['max_fina'],
            }
            for s in best_swimmers
        ]

        # Medal breakdown — exclude "Other" classification entirely
        team_medals = self._full_report_medals(team).select_related(
            'championship', 'championship__classification_category',
            'championship__classification')
        # Exclude medals from "Other" classification
        team_medals = team_medals.exclude(
            championship__classification__name__iexact='other')

        medal_counts = {'national': {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0},
                        'international': {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0}}
        # Detailed breakdown by classification name
        classification_breakdown = {}
        for m in team_medals:
            cat = 'international'
            if m.championship.classification_category:
                cat_name = m.championship.classification_category.name.lower()
                if 'national' in cat_name or 'local' in cat_name:
                    cat = 'national'
            medal_counts[cat][m.medal_type] += 1

            # Track by classification name
            cls_name = (m.championship.classification.name
                        if m.championship.classification else 'Uncategorized')
            if cls_name not in classification_breakdown:
                classification_breakdown[cls_name] = {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0}
            classification_breakdown[cls_name][m.medal_type] += 1

        # Convert to sorted list
        classification_list = [
            {'name': name, **counts}
            for name, counts in sorted(
                classification_breakdown.items(),
                key=lambda x: -(x[1]['GOLD'] + x[1]['SILVER'] + x[1]['BRONZE'])
            )
        ]

        return Response({
            'team': serializer.data,
            'roster': roster_data,
            'roster_years': roster_years,
            'best_swimmers': best_list,
            'medal_counts': medal_counts,
            'classification_breakdown': classification_list,
        })

    @action(detail=True, methods=['get'])
    def times(self, request, pk=None):
        team = self.get_object()
        results = (
            self._full_report_results(team)
            .select_related('swimmer', 'swimmer__nationality', 'championship', 'championship__country', 'event')
            .order_by('event__sort_order', 'event__distance', 'time_centiseconds')
        )

        event_filter = request.query_params.get('event')
        gender = request.query_params.get('gender')
        year = request.query_params.get('year')
        # Postel's Law: a malformed id/year matches nothing instead of a 500
        if event_filter:
            results = results.filter(event_id=event_filter) if event_filter.isdigit() else results.none()
        if gender:
            results = results.filter(swimmer__sex=gender)
        if year:
            results = results.filter(championship__date__year=int(year)) if year.isdigit() else results.none()

        data = []
        for r in results:
            data.append({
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
            })

        return Response(data)

    @action(detail=True, methods=['get'])
    def medals(self, request, pk=None):
        from importer.parsers.base import format_centiseconds
        team = self.get_object()
        team_medals = (
            self._full_report_medals(team)
            .select_related('swimmer', 'championship', 'championship__country', 'event', 'result')
            .order_by('-championship__date')
        )

        data = []
        for m in team_medals:
            data.append({
                'id': m.id,
                'medal_type': m.medal_type,
                'swimmer_id': m.swimmer.id,
                'swimmer_name': m.swimmer.name,
                'event_name': m.event.name,
                'event_id': m.event.id,
                'championship_id': m.championship_id,
                'championship_name': m.championship.name,
                'championship_pool': m.championship.pool,
                'championship_date': str(m.championship.date),
                'championship_location': m.championship.location,
                'championship_country': m.championship.country.name if m.championship.country else '',
                'team': m.result.team if m.result else '',
                'time': format_centiseconds(m.result.time_centiseconds) if m.result and m.result.time_centiseconds else '',
                'fina_points': m.result.fina_points if m.result else None,
                'round_type': m.result.round_type if m.result else '',
                'category': m.result.category if m.result else '',
                'is_relay': m.event.is_relay,
            })

        return Response(data)

    @action(detail=True, methods=['get'])
    def progression(self, request, pk=None):
        """Time progression for a team's swimmers by stroke."""
        team = self.get_object()
        from django.db.models import Min, Count

        stroke = request.query_params.get('stroke', 'Freestyle')
        pool = request.query_params.get('pool', 'LCM')

        def _fmt_cs(cs):
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            if minutes:
                return f'{minutes}:{seconds:02d}.{centis:02d}'
            return f'{seconds}.{centis:02d}'

        base_qs = self._full_report_results(team).filter(
            swimmer__is_relay_team=False,
            championship__pool=pool, event__is_relay=False,
            event__stroke=stroke, time_centiseconds__gt=0,
        )

        event_stats = (
            base_qs
            .values('event_id', 'event__name', 'event__sort_order')
            .annotate(count=Count('id'), best=Min('time_centiseconds'))
            .order_by('event__sort_order', 'event__distance')
        )

        lines = []
        for es in event_stats:
            chrono_results = (
                base_qs.filter(event_id=es['event_id'])
                .select_related('championship', 'swimmer')
                .order_by('-championship__date')[:5]
            )
            points = []
            for r in reversed(list(chrono_results)):
                points.append({
                    'date': r.championship.date.isoformat(),
                    'time': _fmt_cs(r.time_centiseconds),
                    'time_cs': r.time_centiseconds,
                    'meet': r.championship.name,
                    'swimmer': r.swimmer.name,
                    'fina': r.fina_points,
                })
            if points:
                lines.append({
                    'event_id': es['event_id'],
                    'event_name': es['event__name'],
                    'points': points,
                })

        return Response(lines)

    @action(detail=True, methods=['get'], url_path='season-progression')
    def season_progression(self, request, pk=None):
        """How the squad's level moves season by season, for one pool and sex:
        the squad as a whole (swimmers, average and best World Aquatics
        points) and the club's best time in every event each season."""
        team = self.get_object()
        pool = request.query_params.get('pool', 'LCM')
        gender = request.query_params.get('gender', 'M')
        if gender not in ('M', 'F'):
            gender = 'M'

        def _fmt_cs(cs):
            minutes, rest = divmod(int(cs), 6000)
            seconds, centis = divmod(rest, 100)
            return f'{minutes}:{seconds:02d}.{centis:02d}' if minutes else f'{seconds}.{centis:02d}'

        rows = (self._full_report_results(team)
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
                ev['seasons'][year] = {'cs': cs, 'time': _fmt_cs(cs), 'swimmer': sname, 'swimmer_id': sid,
                                       'points': pts}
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
        """Squad depth per event: how many swimmers the club fields in each
        event and its strongest few times. Shows where the roster is deep vs
        thin. ?pool=LCM &gender=M|F filter the view."""
        team = self.get_object()
        from django.db.models import Min, Max

        pool = request.query_params.get('pool', 'LCM')
        gender = request.query_params.get('gender')

        def _fmt_cs(cs):
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            if minutes:
                return f'{minutes}:{seconds:02d}.{centis:02d}'
            return f'{seconds}.{centis:02d}'

        base = self._full_report_results(team).filter(
            swimmer__is_relay_team=False, event__is_relay=False,
            time_centiseconds__gt=0, championship__pool=pool,
        )
        if gender in ('M', 'F'):
            base = base.filter(swimmer__sex=gender)

        # ?event=<id> → the full depth chart of one event: every swimmer
        # with their best swim, where and when it was set
        event_id = request.query_params.get('event')
        if event_id:
            if not event_id.isdigit():  # malformed id: an empty chart, not a 500
                event_id = 0
            rows = (base.filter(event_id=event_id)
                    .select_related('swimmer', 'championship', 'event')
                    .order_by('time_centiseconds'))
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
                    'fina_points': r.fina_points,
                    'age': r.age_at_competition,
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
                'team': {'id': team.id, 'name': team.name, 'is_academy': team.is_academy,
                         'is_national_team': team.is_national_team},
                'swimmers': swimmers,
            })

        # One best time per swimmer per event.
        best = (base.values(
            'event_id', 'event__name', 'event__stroke', 'event__distance',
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
                'swimmer_count': len(ev['swimmers']),
                'top': ev['swimmers'][:5],
            })
        out.sort(key=lambda e: (events[e['event_id']]['sort_order'], e['distance']))
        return Response(out)

    @action(detail=True, methods=['post'], url_path='upload_logo')
    def upload_logo(self, request, pk=None):
        team = self.get_object()
        logo = request.FILES.get('logo')
        from core.uploads import validate_image
        err = validate_image(logo)
        if err:
            return Response({'error': err}, status=400)
        team.logo = logo
        team.save()
        return Response({'message': 'Logo uploaded successfully', 'logo': team.logo.url})

    @action(detail=True, methods=['post'], url_path='upload_banner')
    def upload_banner(self, request, pk=None):
        team = self.get_object()
        banner = request.FILES.get('banner')
        from core.uploads import validate_image
        err = validate_image(banner)
        if err:
            return Response({'error': err}, status=400)
        team.banner = banner
        team.save()
        return Response({'message': 'Banner uploaded successfully', 'banner': team.banner.url})


    @action(detail=False, methods=['post'], url_path='bulk-delete')
    def bulk_delete(self, request):
        """Delete several teams at once.
        POST /api/v1/teams/bulk-delete/  Body: { ids: [int, ...] }
        Only Team records (and their trophies) are removed — results and
        swimmers keep their club names as plain text.
        """
        ids = request.data.get('ids', [])
        if not isinstance(ids, list) or not ids:
            return Response({'error': 'ids (non-empty list) required'}, status=400)
        deleted, _ = Team.objects.filter(id__in=ids).delete()
        return Response({'deleted': deleted})

    @action(detail=False, methods=['post'], url_path='sync-from-results')
    def sync_from_results(self, request):
        """Create missing Team records from swimmer clubs and result team
        names, then drop orphan auto-created teams.
        POST /api/v1/teams/sync-from-results/
        """
        from .utils import auto_create_teams, cleanup_orphan_teams
        created = auto_create_teams()
        deleted = cleanup_orphan_teams()
        return Response({'created': created, 'deleted_orphans': deleted})

    @action(detail=False, methods=['post'], url_path='merge')
    def merge_teams(self, request):
        """Merge two duplicate teams. Keeps one, transfers everything from the other.
        POST /api/v1/teams/merge/
        Body: { keep_id: int, remove_id: int }
        """
        keep_id = request.data.get('keep_id')
        remove_id = request.data.get('remove_id')
        if not keep_id or not remove_id:
            return Response({'error': 'keep_id and remove_id required'}, status=400)
        if int(keep_id) == int(remove_id):
            return Response({'error': 'Cannot merge a team with itself'}, status=400)

        try:
            keep = Team.objects.get(id=keep_id)
            remove = Team.objects.get(id=remove_id)
        except Team.DoesNotExist:
            return Response({'error': 'Team not found'}, status=404)

        from .utils import merge_team_records
        remove_name = remove.name
        stats = merge_team_records(keep, remove)

        return Response({
            'message': f'Merged "{remove_name}" into "{keep.name}"',
            'team_id': keep.id,
            **stats,
        })

    @action(detail=False, methods=['post'], url_path='auto-dedupe')
    def auto_dedupe(self, request):
        """Find and merge all duplicate teams in one pass.

        Groups teams by a normalized name key (case/punctuation/squad-suffix
        insensitive) and consolidates national-team variants ("Bahrain Team A",
        "BRN Bahrain") into a single "<Country>" national team.

        POST /api/v1/teams/auto-dedupe/  Body: { dry_run: bool }
        dry_run=true returns the merge plan without changing anything.
        """
        from .utils import normalize_team_key, national_team_country, merge_team_records, rename_team

        dry_run = bool(request.data.get('dry_run'))

        # Group every team by its dedupe key
        groups = {}
        nat_countries = {}
        for t in Team.objects.select_related('country'):
            country = national_team_country(t.name, t.country)
            if country:
                key = f'__national__{country.code}'
                nat_countries[key] = country
            else:
                key = normalize_team_key(t.name)
            if not key:
                continue
            groups.setdefault(key, []).append(t)

        def team_weight(t):
            linked = (Result.objects.filter(team__iexact=t.name).count()
                      + Swimmer.objects.filter(club__iexact=t.name).count())
            return (linked, 1 if t.logo else 0, -t.id)

        plan = []
        totals = {'teams_merged': 0, 'results_updated': 0, 'swimmers_updated': 0, 'trophies_transferred': 0}

        for key, teams in groups.items():
            country = nat_countries.get(key)
            if len(teams) < 2 and not country:
                continue

            teams_sorted = sorted(teams, key=team_weight, reverse=True)
            keep = teams_sorted[0]
            if country:
                # Prefer the team already named exactly after the country
                exact = [t for t in teams if t.name.strip().lower() == country.name.lower()]
                if exact:
                    keep = exact[0]
            removes = [t for t in teams_sorted if t.id != keep.id]

            final_name = country.name if country else keep.name
            if not removes and keep.name == final_name and (not country or keep.is_national_team):
                continue

            plan.append({
                'keep': keep.name,
                'keep_id': keep.id,
                'final_name': final_name,
                'remove': [t.name for t in removes],
                'national_team': country.name if country else None,
            })

            if not dry_run:
                for r in removes:
                    stats = merge_team_records(keep, r)
                    totals['teams_merged'] += 1
                    for k in ('results_updated', 'swimmers_updated', 'trophies_transferred'):
                        totals[k] += stats[k]
                if country:
                    rename_team(keep, country.name)
                    if not keep.is_national_team:
                        keep.is_national_team = True
                        keep.save()

        return Response({'dry_run': dry_run, 'groups': plan, **totals})

    @action(detail=False, methods=['get'], url_path='find-duplicates')
    def find_duplicates(self, request):
        """Find teams with similar names for merge suggestions."""
        from django.db.models.functions import Lower
        teams = Team.objects.select_related('country').order_by('name')
        # Also find Result.team values that don't match any Team.name
        team_names_lower = set(t.name.lower() for t in teams)
        orphan_clubs = (
            Result.objects.exclude(team='')
            .exclude(team__isnull=True)
            .values('team')
            .annotate(count=Count('id'))
            .order_by('-count')
        )
        orphans = [
            {'name': o['team'], 'result_count': o['count']}
            for o in orphan_clubs
            if o['team'].lower() not in team_names_lower
        ]

        return Response({
            'teams': TeamListSerializer(teams, many=True).data,
            'orphan_clubs': orphans[:50],
        })

    @action(detail=True, methods=['get'])
    def records(self, request, pk=None):
        """Records held by swimmers of this team."""
        from records.models import Record
        from importer.parsers.base import format_centiseconds
        team = self.get_object()
        records = Record.objects.filter(
            Q(swimmer__club__iexact=team.name) |
            Q(swimmer__results__team__iexact=team.name)
        ).select_related(
            'swimmer', 'swimmer__nationality', 'event', 'country'
        ).distinct().order_by('event__sort_order', 'event__distance')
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
            # NATIONAL records belong to a nation — name it on the card
            'country_code': (r.country.code if r.country_id else
                             (r.swimmer.nationality.code if r.swimmer.nationality else '')),
            'country_name': (r.country.name if r.country_id else
                             (r.swimmer.nationality.name if r.swimmer.nationality else '')),
        } for r in records]
        return Response(data)

    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        """Aggregate stats for a team."""
        from django.db.models import Min
        from records.models import Record
        team = self.get_object()
        swimmers = Swimmer.objects.filter(
            Q(club__iexact=team.name) | Q(results__team__iexact=team.name)
        ).exclude(is_relay_team=True).distinct()
        swimmer_ids = list(swimmers.values_list('id', flat=True))
        # Same scope as the profile/medals endpoints, so the overview numbers
        # match the Medals tab instead of counting roster swimmers' medals
        # won at other clubs
        results_qs = self._full_report_results(team)
        medals_qs = self._full_report_medals(team)
        total_medals = medals_qs.aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        )
        champ_count = results_qs.values('championship').distinct().count()
        best_fina = results_qs.filter(fina_points__isnull=False).order_by('-fina_points').select_related('swimmer', 'event').first()
        # Most decorated swimmer
        top_medalist = medals_qs.values('swimmer_id', 'swimmer__name').annotate(
            count=Count('id')
        ).order_by('-count').first()
        return Response({
            'swimmers': len(swimmer_ids),
            'results': results_qs.count(),
            'championships': champ_count,
            'medals': total_medals,
            # same scope as the /records/ endpoint, so the number matches the Records tab
            'records': Record.objects.filter(
                Q(swimmer__club__iexact=team.name) | Q(swimmer__results__team__iexact=team.name)
            ).distinct().count(),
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
    def ranking(self, request, pk=None):
        """Rank this team among its real peers by medals won for the team.

        Peers are entities of the same kind: a national team is ranked
        against the other national teams; a club or academy against the
        clubs/academies based in the same country. Medals count for the
        team they were won for (the result's team), so a swimmer's medals
        from another club or country never inflate a peer. A club whose
        swims mostly took place in another country (a visiting foreign club
        that inherited the host meet's country) is not a peer.
        """
        from django.db.models.functions import Lower
        team = self.get_object()
        if team.is_national_team:
            peers_qs = Team.objects.filter(is_national_team=True)
        else:
            peers_qs = Team.objects.filter(country=team.country, is_national_team=False)
        peers = {t.id: t for t in peers_qs}
        peers[team.id] = team
        by_name = {t.name.lower(): t for t in peers.values()}
        names = list(by_name)

        # Where does each peer actually race? (dominant championship country)
        visiting = set()
        if not team.is_national_team and team.country_id:
            home = {}
            for row in (Result.objects.annotate(tl=Lower('team')).filter(tl__in=names)
                        .values('tl', 'championship__country_id').annotate(n=Count('id'))):
                cur = home.get(row['tl'])
                if cur is None or row['n'] > cur[1]:
                    home[row['tl']] = (row['championship__country_id'], row['n'])
            visiting = {tl for tl, (cid, _n) in home.items()
                        if cid and cid != team.country_id and tl != team.name.lower()}

        counts = {}
        for row in (Medal.objects.filter(result__isnull=False)
                    .annotate(tl=Lower('result__team')).filter(tl__in=names)
                    .values('tl', 'medal_type').annotate(n=Count('id'))):
            c = counts.setdefault(row['tl'], {'gold': 0, 'silver': 0, 'bronze': 0})
            key = row['medal_type'].lower()
            if key in c:
                c[key] += row['n']
        # The current team uses the same scope as its Medals tab / overview
        # so its number is identical everywhere on the page
        own = self._full_report_medals(team).aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
        )
        counts[team.name.lower()] = own

        ranking = []
        for tl, t in by_name.items():
            if tl in visiting:
                continue
            c = counts.get(tl) or {'gold': 0, 'silver': 0, 'bronze': 0}
            total = c['gold'] + c['silver'] + c['bronze']
            # Zero-medal teams aren't rankable "by medals"; always keep the
            # requested team so its row appears
            if not total and t.id != team.id:
                continue
            ranking.append({
                'team_id': t.id,
                'team_name': t.name,
                'logo': t.logo.url if t.logo else None,
                'is_academy': t.is_academy,
                'is_current': t.id == team.id,
                'gold': c['gold'], 'silver': c['silver'], 'bronze': c['bronze'],
                'total': total,
            })
        ranking.sort(key=lambda r: (-r['total'], -r['gold'], -r['silver'], -r['bronze'], r['team_name']))
        for i, r in enumerate(ranking):
            r['rank'] = i + 1
        return Response(ranking)

    @action(detail=True, methods=['get'])
    def prediction(self, request, pk=None):
        """Project next-season best times per swimmer/event.

        Linear fit over seasonal bests (min 2 seasons, active within the
        last 2 years). Returns items sorted by projected improvement.
        """
        team = self.get_object()
        pool = request.query_params.get('pool', 'LCM')
        from datetime import date
        current_year = date.today().year

        def _fmt_cs(cs):
            cs = int(round(cs))
            minutes = cs // 6000
            seconds = (cs % 6000) // 100
            centis = cs % 100
            if minutes:
                return f'{minutes}:{seconds:02d}.{centis:02d}'
            return f'{seconds}.{centis:02d}'

        from django.db.models import Min
        seasonal = (
            self._full_report_results(team)
            .filter(swimmer__is_relay_team=False, event__is_relay=False,
                    championship__pool=pool, time_centiseconds__gt=0)
            .values('swimmer_id', 'swimmer__name', 'swimmer__sex', 'swimmer__birth_year',
                    'event_id', 'event__name', 'event__stroke', 'event__distance',
                    'championship__date__year')
            .annotate(best_cs=Min('time_centiseconds'))
            .order_by('swimmer_id', 'event_id', 'championship__date__year')
        )

        # the club's own record per event and sex in this pool: what a
        # projected time is measured against
        club_rec = {}
        for r in (self._full_report_results(team)
                  .filter(swimmer__is_relay_team=False, event__is_relay=False, is_hc=False,
                          championship__pool=pool, time_centiseconds__gt=0)
                  .order_by('time_centiseconds')
                  .values('event_id', 'swimmer__sex', 'swimmer_id', 'swimmer__name', 'time_centiseconds')):
            club_rec.setdefault((r['event_id'], r['swimmer__sex']), r)
        from importer.points import calculate_points

        groups = {}
        for row in seasonal:
            key = (row['swimmer_id'], row['event_id'])
            groups.setdefault(key, {
                'swimmer_id': row['swimmer_id'],
                'swimmer_name': row['swimmer__name'],
                'event_id': row['event_id'],
                'event_name': row['event__name'],
                'sex': row['swimmer__sex'],
                'birth_year': row['swimmer__birth_year'],
                'stroke': row['event__stroke'],
                'distance': row['event__distance'],
                'seasons': [],
            })['seasons'].append(
                {'year': row['championship__date__year'], 'best_cs': row['best_cs']})

        items = []
        for g in groups.values():
            seasons = g['seasons']
            last_year = seasons[-1]['year']
            if len(seasons) < 2 or last_year < current_year - 2:
                continue
            # Least-squares fit best_cs = a + b*year over the last 4 seasons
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
            # A projection can't be slower than a total collapse or absurdly
            # fast — clamp within ±8% of the current best.
            predicted_cs = max(current_best * 0.92, min(current_best * 1.08, predicted_cs))
            delta_cs = predicted_cs - current_best
            delta_pct = round((delta_cs / current_best) * 100, 2)
            trend = 'improving' if delta_cs < -25 else 'declining' if delta_cs > 25 else 'steady'
            rec = club_rec.get((g['event_id'], g['sex']))
            rec_cs = rec['time_centiseconds'] if rec else None
            items.append({
                'swimmer_id': g['swimmer_id'],
                'swimmer_name': g['swimmer_name'],
                'event_id': g['event_id'],
                'event_name': g['event_name'],
                'sex': g['sex'],
                'age': (current_year - g['birth_year']) if g['birth_year'] else None,
                'stroke': g['stroke'],
                'distance': g['distance'],
                'current_points': calculate_points(current_best, g['event_name'], g['sex'], pool),
                'predicted_points': calculate_points(int(round(predicted_cs)), g['event_name'], g['sex'], pool),
                'club_record': _fmt_cs(rec_cs) if rec_cs else None,
                'club_record_cs': rec_cs,
                'club_record_holder': rec['swimmer__name'] if rec else None,
                'club_record_holder_id': rec['swimmer_id'] if rec else None,
                # a projected time under the standing club record
                'beats_club_record': bool(rec_cs and round(predicted_cs) < rec_cs),
                'pool': pool,
                'seasons': [
                    {'year': s['year'], 'best_cs': s['best_cs'], 'best': _fmt_cs(s['best_cs'])}
                    for s in seasons
                ],
                'current_best': _fmt_cs(current_best),
                'current_best_cs': current_best,
                'predicted': _fmt_cs(predicted_cs),
                'predicted_cs': int(round(predicted_cs)),
                'delta_cs': int(round(delta_cs)),
                'delta_pct': delta_pct,
                'target_year': last_year + 1,
                'trend': trend,
            })

        items.sort(key=lambda x: x['delta_pct'])

        # the squad as a whole
        swimmers = {i['swimmer_id'] for i in items}
        up = [i for i in items if i['trend'] == 'improving']
        by_stroke = {}
        for i in items:
            b = by_stroke.setdefault(i['stroke'], {'stroke': i['stroke'], 'n': 0, 'sum': 0.0})
            b['n'] += 1
            b['sum'] += i['delta_pct']
        summary = {
            'swimmers': len(swimmers),
            'projections': len(items),
            'improving': len(up),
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
                         'next_meets': self._meet_outlook(team)})

    def _meet_outlook(self, team):
        """What the upcoming-meet predictions say about this team: its expected
        medals and best medal chances at the next meets it can enter."""
        try:
            from predictions.views import _upcoming_qs, _get_or_compute
        except Exception:
            return []
        name = (team.name or '').strip().lower()
        country = team.country.name.lower() if team.country_id else ''
        out = []
        for ch in _upcoming_qs()[:8]:
            national = bool(ch.classification_id) and ch.classification.name in ('National', 'Other')
            # a club races at its own country's meets, a national team at meets between nations
            if team.is_national_team == national:
                continue
            if national and ch.country_id != team.country_id:
                continue
            try:
                data = _get_or_compute(ch).data or {}
            except Exception:
                continue
            exp = {'gold': 0.0, 'silver': 0.0, 'bronze': 0.0}
            chances = []
            for ev in data.get('events', []):
                for f in ev.get('field', []):
                    mine = ((f.get('club') or '').strip().lower() == name if national
                            else (f.get('country_name') or '').strip().lower() == country)
                    if not mine:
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
                'medal_chances': len(chances),
                'chances': chances[:8],
            })
            if len(out) == 2:
                break
        return out


class TrophyViewSet(viewsets.ModelViewSet):
    queryset = Trophy.objects.all()
    serializer_class = TrophySerializer
    pagination_class = None

    def get_permissions(self):
        from core.permissions import CanManageTeamPortal
        return [CanManageTeamPortal()]

    def get_queryset(self):
        qs = super().get_queryset()
        team = self.request.query_params.get('team')
        if team:
            qs = qs.filter(team_id=team)
        return qs


class BoardMemberViewSet(viewsets.ModelViewSet):
    queryset = BoardMember.objects.select_related('team')
    serializer_class = BoardMemberSerializer
    pagination_class = None
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        from core.permissions import CanManageTeamPortal
        return [CanManageTeamPortal()]

    def get_queryset(self):
        qs = super().get_queryset()
        team = self.request.query_params.get('team')
        if team:
            qs = qs.filter(team_id=team)
        return qs
