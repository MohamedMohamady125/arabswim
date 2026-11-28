from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from django.db.models import Q

from core.permissions import IsAdminOrReadOnly
from core.uploads import validate_image
from championships.models import Championship, Result
from championships.serializers import ChampionshipListSerializer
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
from importer.parsers.base import format_centiseconds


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
            qs = qs.filter(country_id=country)
        return qs

    @action(detail=True, methods=['post'], url_path='upload_logo')
    def upload_logo(self, request, pk=None):
        zone = self.get_object()
        logo = request.FILES.get('logo')
        err = validate_image(logo)
        if err:
            return Response({'error': err}, status=400)
        zone.logo = logo
        zone.save()
        return Response({'message': 'Logo uploaded successfully', 'logo': zone.logo.url})

    @action(detail=True, methods=['post'], url_path='upload_banner')
    def upload_banner(self, request, pk=None):
        zone = self.get_object()
        banner = request.FILES.get('banner')
        err = validate_image(banner)
        if err:
            return Response({'error': err}, status=400)
        zone.banner = banner
        zone.save()
        return Response({'message': 'Banner uploaded successfully', 'banner': zone.banner.url})

    # ── aggregation helpers ──────────────────────────────────────
    def _member_clubs(self, zone):
        return Team.objects.filter(zone=zone).select_related('country')

    def _roster_ids(self, club_names):
        if not club_names:
            return Swimmer.objects.none().values_list('id', flat=True)
        return (Result.objects.filter(team__in=club_names, swimmer__is_relay_team=False)
                .values_list('swimmer_id', flat=True).distinct())

    @action(detail=True, methods=['get'])
    def profile(self, request, pk=None):
        zone = self.get_object()
        clubs = self._member_clubs(zone)
        club_names = list(clubs.values_list('name', flat=True))
        roster_ids = list(self._roster_ids(club_names))
        roster = (Swimmer.objects.filter(
                    Q(id__in=roster_ids) | Q(club__in=club_names), is_relay_team=False)
                  .select_related('nationality').distinct())
        meets = Championship.objects.filter(zone=zone, is_published=True).select_related('country')

        counts = {'gold': 0, 'silver': 0, 'bronze': 0, 'total': 0}
        if club_names:
            medal_qs = Medal.objects.filter(
                swimmer__is_relay_team=False, result__team__in=club_names
            ).filter(Q(swimmer_id__in=roster_ids) | Q(swimmer__club__in=club_names))
            for mt, key in (('GOLD', 'gold'), ('SILVER', 'silver'), ('BRONZE', 'bronze')):
                n = medal_qs.filter(medal_type=mt).count()
                counts[key] = n
                counts['total'] += n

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
        club_names = list(self._member_clubs(zone).values_list('name', flat=True))
        rows = []
        if club_names:
            roster_ids = list(self._roster_ids(club_names))
            qs = (Medal.objects.filter(swimmer__is_relay_team=False, result__team__in=club_names)
                  .filter(Q(swimmer_id__in=roster_ids) | Q(swimmer__club__in=club_names))
                  .select_related('swimmer', 'championship', 'championship__country', 'event', 'result')
                  .order_by('-championship__date'))
            for m in qs:
                rows.append({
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
                })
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
            qs = qs.filter(zone_id=zone)
        return qs
