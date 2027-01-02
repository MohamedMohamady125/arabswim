from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import CalendarEvent
from .serializers import CalendarEventSerializer
from swimmers.models import Swimmer


class CalendarEventViewSet(viewsets.ModelViewSet):
    queryset = CalendarEvent.objects.select_related(
        "championship", "championship__classification", "championship__sub_classification",
        "team", "academy",
    ).prefetch_related("championship__participating_countries")
    serializer_class = CalendarEventSerializer
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        from core.permissions import is_admin
        from django.db.models import Q
        # A calendar event linked to an unpublished meet must not be public.
        # Pure calendar events (no championship) are always fine.
        if not is_admin(self.request.user):
            qs = qs.filter(Q(championship__isnull=True) | Q(championship__is_published=True))
        country = self.request.query_params.get('country')
        if country:
            # A federation's events: meets it hosts, meets it participates in,
            # and custom entries pinned to it. Everything else stays off its page.
            try:
                cid = int(country)
                qs = qs.filter(
                    Q(championship__country_id=cid)
                    | Q(championship__participating_countries=cid)
                    | Q(country_id=cid)
                ).distinct()
            except (TypeError, ValueError):
                pass  # ignore malformed params instead of 500ing
        team = self.request.query_params.get('team')
        if team:
            # A club's events: custom entries pinned to it.
            try:
                qs = qs.filter(team_id=int(team))
            except (TypeError, ValueError):
                pass  # ignore malformed params instead of 500ing
        academy = self.request.query_params.get('academy')
        if academy:
            # A standalone academy's events: custom entries pinned to it.
            try:
                qs = qs.filter(academy_id=int(academy))
            except (TypeError, ValueError):
                pass  # ignore malformed params instead of 500ing
        month = self.request.query_params.get('month')
        year = self.request.query_params.get('year')
        if month and year:
            try:
                qs = qs.filter(date__month=int(month), date__year=int(year))
            except (TypeError, ValueError):
                pass  # ignore malformed params instead of 500ing
        return qs

    @action(detail=False, methods=['get'], url_path='month-summary')
    def month_summary(self, request):
        month = request.query_params.get('month')
        year = request.query_params.get('year')
        try:
            month, year = int(month), int(year)
        except (TypeError, ValueError):
            return Response({'error': 'month and year required (integers)'}, status=400)
        events = CalendarEvent.objects.filter(date__month=month, date__year=year)
        swimmers = Swimmer.objects.filter(date_of_birth__isnull=False, date_of_birth__month=month).select_related('nationality')
        birthdays = []
        for s in swimmers:
            birthdays.append({
                'id': s.id,
                'name': s.name,
                'day': s.date_of_birth.day,
                'date_of_birth': s.date_of_birth,
                'age': s.age,
                'photo': s.photo.url if s.photo else None,
            })
        return Response({
            'total_events': events.count(),
            'birthdays_count': len(birthdays),
            'birthdays': birthdays,
            'events': CalendarEventSerializer(events, many=True).data,
        })
