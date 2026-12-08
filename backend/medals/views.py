from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from django.db.models import Count, Q, Exists, OuterRef
from .models import Medal
from .serializers import MedalSerializer, MedalCreateSerializer


class MedalPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = 'page_size'
    # Capped to blunt bulk scraping.
    max_page_size = 1000


class MedalViewSet(viewsets.ModelViewSet):
    queryset = Medal.objects.select_related(
        'swimmer', 'nationality', 'championship', 'championship__country', 'event', 'result'
    )
    pagination_class = MedalPagination

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return MedalCreateSerializer
        return MedalSerializer

    def perform_create(self, serializer):
        medal = serializer.save()
        # Ensure nationality is set from swimmer if not provided
        if not medal.nationality_id and medal.swimmer and medal.swimmer.nationality_id:
            medal.nationality_id = medal.swimmer.nationality_id
            medal.save(update_fields=['nationality'])

    def perform_update(self, serializer):
        medal = serializer.save()
        if not medal.nationality_id and medal.swimmer and medal.swimmer.nationality_id:
            medal.nationality_id = medal.swimmer.nationality_id
            medal.save(update_fields=['nationality'])

    def _apply_filters(self, qs):
        championship = self.request.query_params.get('championship')
        classification = self.request.query_params.get('classification')
        sub_classification = self.request.query_params.get('sub_classification')
        gender = self.request.query_params.get('gender')
        if championship:
            qs = qs.filter(championship_id=championship)
        if classification:
            qs = qs.filter(championship__classification_id=classification)
        if sub_classification:
            qs = qs.filter(championship__sub_classification_id=sub_classification)
        if gender:
            qs = qs.filter(swimmer__sex=gender)
        # country: medals won by that nation's swimmers (Arab/GCC tallies);
        # host_country: meets held in that country (National tallies mix
        # every federation's national championships, so this picks one)
        country = self.request.query_params.get('country')
        host_country = self.request.query_params.get('host_country')
        if country:
            qs = qs.filter(nationality_id=country)
        if host_country:
            qs = qs.filter(championship__country_id=host_country)
        # In-meet "Arab only" toggle (?arab=1): restrict a meet's medal tallies
        # to Arab/GCC nations (host meets can include foreign guests).
        if str(self.request.query_params.get('arab') or '').lower() in ('1', 'true', 'yes'):
            qs = qs.filter(nationality__region__in=['ARAB', 'GCC'])
        return qs

    @staticmethod
    def _relay_counts_once(qs):
        """A relay medal exists both on the relay-team placeholder and on
        each squad athlete. Clubs/countries get ONE medal per relay podium,
        so keep the placeholder row and drop the athlete rows here (each
        athlete still keeps their own medal in personal tallies)."""
        placeholder = Medal.objects.filter(
            result=OuterRef('result'), swimmer__is_relay_team=True)
        return qs.exclude(Q(swimmer__is_relay_team=False) & Q(Exists(placeholder)))

    def get_queryset(self):
        qs = super().get_queryset()
        qs = self._apply_filters(qs)
        swimmer = self.request.query_params.get('swimmer')
        country = self.request.query_params.get('country')
        if swimmer:
            qs = qs.filter(swimmer_id=swimmer)
        else:
            # meet header / medal lists: relay podium shows as one row
            qs = self._relay_counts_once(qs)
        # Only restrict to Arab countries on the global medals page, not per-championship
        if not self.request.query_params.get('championship') and not swimmer and not country:
            qs = qs.filter(nationality__region__in=['ARAB', 'GCC'])
        return qs

    @action(detail=False, methods=['get'])
    def summary(self, request):
        qs = self._apply_filters(Medal.objects.all())
        qs = self._relay_counts_once(qs)
        # Only restrict to Arab countries on the global medals page, not per-championship
        if not request.query_params.get('championship'):
            qs = qs.filter(nationality__region__in=['ARAB', 'GCC'])
        # Swimmers with no known nationality can't be attributed to a country
        qs = qs.filter(nationality__isnull=False)
        summary = qs.values(
            'nationality__name', 'nationality__code',
            'nationality__flag_url', 'nationality__region',
        ).annotate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        ).order_by('-gold', '-silver', '-bronze', 'nationality__name')
        # Attribution is per-medal (nationality at the time of the swim), but
        # keep the historical response keys every frontend already reads.
        data = list(summary)
        for row in data:
            for k in list(row):
                if k.startswith('nationality__'):
                    row['swimmer__' + k] = row.pop(k)
        return Response(data)

    @action(detail=False, methods=['get'], url_path='swimmer-summary')
    def swimmer_summary(self, request):
        """Swimmers by medal count (top 10 by default, ?limit=all for all)."""
        qs = self._apply_filters(Medal.objects.all())
        # Exclude relay teams — they are not individual swimmers
        qs = qs.filter(swimmer__is_relay_team=False)
        # Only restrict to Arab countries on the global medals page, not per-championship
        if not request.query_params.get('championship'):
            qs = qs.filter(nationality__region__in=['ARAB', 'GCC'])
        summary = qs.values(
            'swimmer__id', 'swimmer__name', 'swimmer__sex', 'swimmer__photo',
            'nationality__name', 'nationality__code',
            'nationality__flag_url',
        ).annotate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        ).order_by('-gold', '-silver', '-bronze', 'swimmer__name')
        limit = request.query_params.get('limit', '10')
        if limit != 'all':
            try:
                summary = summary[:max(int(limit), 1)]
            except (TypeError, ValueError):
                summary = summary[:10]
        from django.conf import settings
        data = list(summary)
        for row in data:
            p = row.get('swimmer__photo')
            row['swimmer__photo'] = (settings.MEDIA_URL + p) if p else None
            for k in list(row):
                if k.startswith('nationality__'):
                    row['swimmer__' + k] = row.pop(k)
        return Response(data)

    @action(detail=False, methods=['get'], url_path='club-summary')
    def club_summary(self, request):
        qs = self._apply_filters(Medal.objects.all())
        qs = self._relay_counts_once(qs)
        # Only include medals that have a team/club via result
        qs = qs.filter(
            result__isnull=False,
        ).exclude(result__team='').exclude(result__team__isnull=True)
        summary = qs.values('result__team').annotate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        ).order_by('-gold', '-silver', '-bronze', 'result__team')
        # Merge club-name variants ('MC ALGER' / 'Mc Alger' / 'MC ALGER 2')
        # into one row via the canonical team key
        from teams.utils import normalize_team_key, strip_squad_number
        merged = {}
        for row in summary:
            name = strip_squad_number((row['result__team'] or '').strip())
            key = normalize_team_key(name) or name.casefold()
            entry = merged.get(key)
            if entry:
                entry['gold'] += row['gold']
                entry['silver'] += row['silver']
                entry['bronze'] += row['bronze']
                entry['total'] += row['total']
                if name.isupper() and not entry['result__team'].isupper():
                    entry['result__team'] = name
            else:
                merged[key] = {
                    'result__team': name,
                    'team_key': key,
                    'gold': row['gold'], 'silver': row['silver'],
                    'bronze': row['bronze'], 'total': row['total'],
                }
        out = sorted(merged.values(),
                     key=lambda r: (-r['gold'], -r['silver'], -r['bronze'], (r['result__team'] or '').casefold()))
        # Attach club logos (matched via the same canonical team key)
        from teams.models import Team
        team_by_key = {}
        for t in Team.objects.only('id', 'name', 'logo'):
            team_by_key.setdefault(normalize_team_key(t.name), t)
        for row in out:
            t = team_by_key.get(normalize_team_key(row['result__team']))
            row['team_id'] = t.id if t else None
            row['team_logo'] = t.logo.url if t and t.logo else None
        return Response(out)
