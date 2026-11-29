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
