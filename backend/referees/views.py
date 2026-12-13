from rest_framework import viewsets, filters
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from .models import Referee, RefereeExperience, RefereeEducation, RefereeCertification
from .serializers import (
    RefereeSerializer, RefereeExperienceSerializer,
    RefereeEducationSerializer, RefereeCertificationSerializer,
)


class RefereeViewSet(viewsets.ModelViewSet):
    """Mirrors CoachViewSet: public reads; writes for admins and the
    referee's own self-claimed account (CanManageReferee)."""
    queryset = (Referee.objects.select_related('nationality')
                .prefetch_related('experiences', 'education', 'certification_rows'))
    serializer_class = RefereeSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name', 'organization', 'specializations', 'city']
    ordering_fields = ['name', 'years_experience', 'created_at']
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        from core.permissions import CanManageReferee
        return [CanManageReferee()]

    def get_queryset(self):
        qs = super().get_queryset()
        from core.permissions import is_admin
        # A deactivated referee must not stay publicly listed.
        if not is_admin(self.request.user):
            qs = qs.filter(is_active=True)
        country = self.request.query_params.get('country')
        level = self.request.query_params.get('level')
        available = self.request.query_params.get('is_available')
        # Postel's Law: a malformed id matches nothing instead of a 500
        if country:
            qs = qs.filter(nationality_id=country) if country.isdigit() else qs.none()
        if level:
            qs = qs.filter(level=level)
        if available is not None:
            qs = qs.filter(is_available=available.lower() == 'true')
        return qs


class _RefereeChildViewSet(viewsets.ModelViewSet):
    """Shared base for the referee résumé child collections. Public read;
    writes gated by CanManageReferee (admin / owning referee).
    Filter a collection to one referee with ?referee=<id>."""
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        from core.permissions import CanManageReferee
        return [CanManageReferee()]

    def get_queryset(self):
        qs = super().get_queryset()
        referee = self.request.query_params.get('referee')
        if referee:
            qs = qs.filter(referee_id=referee) if referee.isdigit() else qs.none()
        return qs


class RefereeExperienceViewSet(_RefereeChildViewSet):
    queryset = RefereeExperience.objects.select_related('referee')
    serializer_class = RefereeExperienceSerializer


class RefereeEducationViewSet(_RefereeChildViewSet):
    queryset = RefereeEducation.objects.select_related('referee')
    serializer_class = RefereeEducationSerializer


class RefereeCertificationViewSet(_RefereeChildViewSet):
    queryset = RefereeCertification.objects.select_related('referee')
    serializer_class = RefereeCertificationSerializer
