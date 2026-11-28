from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from core.permissions import IsAdminOrReadOnly
from core.uploads import validate_image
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
