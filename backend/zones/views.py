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
