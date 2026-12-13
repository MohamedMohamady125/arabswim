from rest_framework import viewsets, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

from .models import Album, MediaItem
from .serializers import AlbumListSerializer, AlbumDetailSerializer, MediaItemSerializer


class AlbumViewSet(viewsets.ModelViewSet):
    queryset = Album.objects.prefetch_related('items')
    pagination_class = None
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['title']
    ordering_fields = ['created_at', 'title']
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        # for_championship stays admin-only (global default)
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            from core.permissions import CanManageTeamPortal
            return [CanManageTeamPortal()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.action == 'list':
            return AlbumListSerializer
        return AlbumDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        team = self.request.query_params.get('team')
        if team:
            qs = qs.filter(team_id=team)
        # /media?championship=<id> (linked from meet pages) was ignored before
        championship = self.request.query_params.get('championship')
        if championship and str(championship).isdigit():
            qs = qs.filter(championship_id=championship)
        # Zone roll-up: all albums of the zone's member clubs.
        zone = self.request.query_params.get('zone')
        if zone:
            qs = qs.filter(team__zone_id=zone) if str(zone).isdigit() else qs.none()
        return qs

    @action(detail=False, methods=['post'], url_path='for-championship')
    def for_championship(self, request):
        """Get or create an album for a championship."""
        from championships.models import Championship
        champ_id = request.data.get('championship')
        if not champ_id:
            return Response({'error': 'championship is required'}, status=400)
        try:
            champ = Championship.objects.get(pk=champ_id)
        except Championship.DoesNotExist:
            return Response({'error': 'Championship not found'}, status=404)
        # A meet can end up with more than one album (one made on the Media
        # page, or two requests racing); the gallery always uses the oldest.
        album = Album.objects.filter(championship=champ).order_by('id').first()
        if album is None:
            album = Album.objects.create(championship=champ, title=champ.name)
        return Response(AlbumDetailSerializer(album).data)


class MediaItemViewSet(viewsets.ModelViewSet):
    queryset = MediaItem.objects.all()
    serializer_class = MediaItemSerializer
    pagination_class = None
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        if self.action in ('upload', 'update', 'partial_update', 'destroy'):
            from core.permissions import CanManageTeamPortal
            return [CanManageTeamPortal()]
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset()
        album = self.request.query_params.get('album')
        swimmer = self.request.query_params.get('swimmer')
        if album:
            qs = qs.filter(album_id=album)
        if swimmer:
            qs = qs.filter(swimmer_id=swimmer)
        # Unpaginated by design (the gallery maps the array), so cap the
        # list: an unfiltered call must not return the whole table. Detail
        # actions need an unsliced queryset for get_object().
        if getattr(self, 'action', None) == 'list':
            return qs[:1000]
        return qs

    @action(detail=False, methods=['post'], url_path='upload')
    def upload(self, request):
        album_id = request.data.get('album')
        if not album_id:
            return Response({'error': 'album is required'}, status=400)
        try:
            album = Album.objects.get(pk=album_id)
        except Album.DoesNotExist:
            return Response({'error': 'Album not found'}, status=404)
        from core.permissions import user_manages_team
        if not user_manages_team(request.user, album.team):
            return Response({'error': 'You do not manage this album'}, status=403)
        files = request.FILES.getlist('images') or request.FILES.getlist('image')
        if not files:
            return Response({'error': 'No image files provided'}, status=400)
        from core.uploads import validate_image
        from core.image_enhance import enhance_uploaded_image
        for f in files:
            err = validate_image(f)
            if err:
                return Response({'error': f'{f.name}: {err}'}, status=400)
        start = album.items.count()
        created = []
        for i, f in enumerate(files):
            item = MediaItem.objects.create(
                album=album, media_type='PHOTO',
                image=enhance_uploaded_image(f), sort_order=start + i)
            created.append(MediaItemSerializer(item).data)
        return Response({'items': created}, status=201)
