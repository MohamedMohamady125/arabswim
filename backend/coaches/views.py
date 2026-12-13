from rest_framework import viewsets, filters
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from .models import Coach, CoachExperience, CoachEducation, CoachCertification
from .serializers import (
    CoachSerializer, CoachExperienceSerializer,
    CoachEducationSerializer, CoachCertificationSerializer,
)


class CoachViewSet(viewsets.ModelViewSet):
    queryset = (Coach.objects.select_related('nationality')
                .prefetch_related('experiences', 'education', 'certification_rows'))
    serializer_class = CoachSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name', 'current_club', 'specializations', 'city']
    ordering_fields = ['name', 'years_experience', 'created_at']
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        from core.permissions import CanManageCoach
        return [CanManageCoach()]

    def get_queryset(self):
        qs = super().get_queryset()
        from core.permissions import is_admin
        # A deactivated coach must not stay publicly listed.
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
        team = self.request.query_params.get('team')
        if team:
            qs = qs.filter(team_id=team) if team.isdigit() else qs.none()
        return qs


class _CoachChildViewSet(viewsets.ModelViewSet):
    """Shared base for the coach résumé child collections. Public read;
    writes gated by CanManageCoach (admin / team manager / owning coach).
    Filter a collection to one coach with ?coach=<id>."""
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        from core.permissions import CanManageCoach
        return [CanManageCoach()]

    def get_queryset(self):
        qs = super().get_queryset()
        coach = self.request.query_params.get('coach')
        if coach:
            qs = qs.filter(coach_id=coach) if coach.isdigit() else qs.none()
        return qs


class CoachExperienceViewSet(_CoachChildViewSet):
    queryset = CoachExperience.objects.select_related('coach')
    serializer_class = CoachExperienceSerializer


class CoachEducationViewSet(_CoachChildViewSet):
    queryset = CoachEducation.objects.select_related('coach')
    serializer_class = CoachEducationSerializer


class CoachCertificationViewSet(_CoachChildViewSet):
    queryset = CoachCertification.objects.select_related('coach')
    serializer_class = CoachCertificationSerializer
