from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import Swimmer
from .serializers import SwimmerListSerializer, SwimmerDetailSerializer, SwimmerCreateUpdateSerializer


def swimmer_name_search(qs, raw):
    """Forgiving name search (Postel's Law): case, extra spaces, accents typed
    by the visitor and word order never matter; nicknames match too; and
    "el kamash" finds "ELKAMASH" (and the reverse) by also comparing with the
    spaces squeezed out. Every word must match somewhere in the name."""
    import unicodedata
    from django.db.models import Q, Value, Exists, OuterRef
    from django.db.models.functions import Replace
    from .models import SwimmerNickname
    text = ' '.join(str(raw or '').replace('\x00', '').split())
    if not text:
        return qs
    plain = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    words = Q()
    for typed, bare in zip(text.split(), plain.split() if len(plain.split()) == len(text.split()) else text.split()):
        one = Q(name__icontains=typed) | Exists(
            SwimmerNickname.objects.filter(swimmer=OuterRef('pk'), nickname__icontains=typed))
        if bare != typed:
            one |= Q(name__icontains=bare)
        words &= one
    squeezed = plain.replace(' ', '')
    if len(squeezed) >= 3:
        qs = qs.annotate(_name_squeezed=Replace('name', Value(' '), Value('')))
        words |= Q(_name_squeezed__icontains=squeezed)
    return qs.filter(words)


class SwimmerSearchFilter(filters.SearchFilter):
    def filter_queryset(self, request, queryset, view):
        return swimmer_name_search(queryset, request.query_params.get(self.search_param, ''))


class SwimmerPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = 'page_size'
    # Capped to blunt bulk scraping. The frontend never requests more than ~15
    # swimmers at once; anything higher was only useful to a scraper.
    max_page_size = 200


class SwimmerViewSet(viewsets.ModelViewSet):
    queryset = Swimmer.objects.select_related('nationality', 'account').prefetch_related('nicknames')
    pagination_class = SwimmerPagination
    filter_backends = [SwimmerSearchFilter, filters.OrderingFilter]
    search_fields = ['name']
    ordering_fields = ['name', 'date_of_birth', 'created_at']

    # Fields a verified athlete may edit on their own profile
    ATHLETE_EDITABLE = {'email', 'phone', 'instagram_url', 'facebook_url',
                        'youtube_url', 'tiktok_url', 'x_url'}

    def get_permissions(self):
        # delete_photo falls through to the admin-only default. upload_photo is
        # open to the swimmer's club / academy / federation (checked in the
        # action); a swimmer's own photo goes through the photo request queue.
        if self.action == 'upload_photo':
            from rest_framework.permissions import IsAuthenticated
            return [IsAuthenticated()]
        if self.action in ('partial_update', 'update'):
            from core.permissions import CanEditOwnSwimmer
            return [CanEditOwnSwimmer()]
        return super().get_permissions()

    def update(self, request, *args, **kwargs):
        # A full PUT used to skip the field whitelist below: a swimmer account
        # could rewrite its name, birth date or nationality. Same rule for both.
        from core.permissions import is_admin
        if not is_admin(request.user) and not kwargs.get('partial'):
            bad = set(request.data.keys()) - self.ATHLETE_EDITABLE
            if bad:
                return Response(
                    {'error': f'You may only edit: {", ".join(sorted(self.ATHLETE_EDITABLE))}'},
                    status=400,
                )
            kwargs['partial'] = True
        return super().update(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        from core.permissions import is_admin
        if not is_admin(request.user):
            bad = set(request.data.keys()) - self.ATHLETE_EDITABLE
            if bad:
                return Response(
                    {'error': f'You may only edit: {", ".join(sorted(self.ATHLETE_EDITABLE))}'},
                    status=400,
                )
        # Track old nationality (and full snapshot for undo) before saving
        from core.audit import snapshot, log_update
        swimmer = self.get_object()
        old_nationality_id = swimmer.nationality_id
        old_snapshot = snapshot(swimmer)
        response = super().partial_update(request, *args, **kwargs)
        # Lock this swimmer so re-imports never overwrite hand-edited fields
        # (e.g. current club) — manual admin edits always win. Only admin
        # edits lock it; limited athlete self-edits keep club auto-syncing.
        if is_admin(request.user):
            Swimmer.objects.filter(pk=swimmer.pk, manually_edited=False).update(manually_edited=True)
            swimmer.refresh_from_db()
            log_update(swimmer, old_snapshot, snapshot(swimmer), request.user)
        # If nationality changed, restamp all results + recompute medals
        swimmer.refresh_from_db()
        if swimmer.nationality_id != old_nationality_id:
            from championships.models import Result
            from championships.models import Championship
            from medals.utils import recompute_medals
            # Update all results that still have the old nationality. A result
            # whose nationality was set by hand (manually_edited) is the admin's
            # word and must never be overwritten (STRICT manual-wins rule).
            Result.objects.filter(
                swimmer=swimmer, nationality_id=old_nationality_id, manually_edited=False
            ).update(nationality_id=swimmer.nationality_id)
            # Also restamp if there are nationality change records
            if swimmer.nationality_changes.exists():
                from .models import restamp_result_nationalities
                restamp_result_nationalities(swimmer)
            # Update auto medals only. Hand-entered medals (result__isnull=True)
            # carry the admin's chosen nationality and must not be rewritten.
            from medals.models import Medal
            Medal.objects.filter(
                swimmer=swimmer, nationality_id=old_nationality_id, result__isnull=False
            ).update(nationality_id=swimmer.nationality_id)
            # Update AUTO records only. Hand-entered (MANUAL/IMPORT) records keep
            # the country the admin typed — never move their book automatically.
            from records.models import Record
            Record.objects.filter(
                swimmer=swimmer, country_id=old_nationality_id, source='AUTO'
            ).update(country_id=swimmer.nationality_id)
            # Recompute medals for affected championships
            champ_ids = set(Result.objects.filter(swimmer=swimmer).values_list('championship_id', flat=True))
            for cid in champ_ids:
                recompute_medals(Championship.objects.get(id=cid))
        return response

    def get_serializer_class(self):
        if self.action == 'list':
            return SwimmerListSerializer
        if self.action == 'retrieve':
            return SwimmerDetailSerializer
        return SwimmerCreateUpdateSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == 'list':
            # Non-Arab swimmers hold meet results but get no profile in
            # the Swimmers section; relay-team placeholders are not athletes
            qs = qs.exclude(nationality__region='OTHER').exclude(is_relay_team=True)
            # Swimmers still missing a nationality sink to the end of the list
            from django.db.models import Case, When, Value, IntegerField
            qs = qs.order_by(
                Case(When(nationality__isnull=True, then=Value(1)),
                     default=Value(0), output_field=IntegerField()),
                'name')
        nationality = self.request.query_params.get('nationality')
        sex = self.request.query_params.get('sex')
        if nationality and not str(nationality).isdigit():
            return qs.none()  # junk id matches nobody instead of raising a 500
        if nationality:
            qs = qs.filter(nationality_id=nationality)
        if sex:
            qs = qs.filter(sex=sex)
        # A–Z jump on the Swimmers list: first letter of the name as shown
        letter = (self.request.query_params.get('letter') or '').strip()[:1]
        if letter and self.action == 'list':
            qs = qs.filter(name__istartswith=letter)
        return qs

    @action(detail=False, methods=['get'])
    def search(self, request):
        q = request.query_params.get('q', '')
        qs = swimmer_name_search(Swimmer.objects.select_related('nationality', 'account'), q)
        # The merge picker needs to find EVERY duplicate — including swimmers
        # left with an unresolved (region OTHER) nationality or relay-team
        # placeholders created during import. Public search hides those.
        if request.query_params.get('include_all') not in ('1', 'true', 'True'):
            qs = qs.exclude(nationality__region='OTHER').exclude(is_relay_team=True)
        nationality = request.query_params.get('nationality')
        if nationality and not str(nationality).isdigit():
            return Response([])
        if nationality:
            qs = qs.filter(nationality_id=nationality)
        swimmers = qs[:20]
        serializer = SwimmerListSerializer(swimmers, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def birthdays(self, request):
        month = request.query_params.get('month')
        try:
            month = int(month)
        except (TypeError, ValueError):
            return Response({'error': 'month parameter required (1-12)'}, status=400)
        swimmers = Swimmer.objects.filter(
            date_of_birth__isnull=False,
            date_of_birth__month=month
        ).exclude(is_relay_team=True).select_related('nationality')
        data = []
        for s in swimmers:
            data.append({
                'id': s.id,
                'name': s.name,
                'date_of_birth': s.date_of_birth,
                'day': s.date_of_birth.day,
                'age': s.age,
                'nationality': s.nationality.name if s.nationality else '',
                'photo': s.photo.url if s.photo else None,
            })
        return Response(data)

    @action(detail=True, methods=['get'])
    def events(self, request, pk=None):
        """Get all events this swimmer has competed in, with result counts.
        Also includes relay events where this swimmer appears in relay_swimmers."""
        swimmer = self.get_object()
        from championships.models import Result
        from django.db.models import Count, Min, Q
        from importer.parsers.base import format_centiseconds

        # Individual events, split per pool (SCM and LCM times are not
        # comparable, so each gets its own entry and best time)
        # DNS/DQ/DNF rows are stored with time 0. They stay visible in the
        # meet's own results, but the profile only lists events with at
        # least one real time — an event where every swim was DQ'd must not
        # appear as a blank row, and times_count counts actual times only.
        events = Result.objects.filter(
            swimmer=swimmer, time_centiseconds__gt=0,
        ).values(
            'event__id', 'event__name', 'event__distance', 'event__stroke',
            'championship__pool',
        ).annotate(
            times_count=Count('id'),
            best_time=Min('time_centiseconds'),
        ).order_by('event__sort_order', 'event__distance', '-championship__pool')

        data = []
        seen_keys = set()
        # Open-water swims group under a virtual 'OW' course regardless of the
        # meet's pool (an OW event may appear in both LCM- and SCM-tagged
        # meets), so merge rows that collapse to the same (event, OW) key.
        merged = {}
        for e in events:
            pool = 'OW' if e['event__stroke'] == 'Open Water' else (e['championship__pool'] or '')
            key = (e['event__id'], pool)
            existing = merged.get(key)
            if existing is None:
                merged[key] = {
                    'event_id': e['event__id'],
                    'event_name': e['event__name'],
                    'distance': e['event__distance'],
                    'stroke': e['event__stroke'],
                    'pool': pool,
                    'times_count': e['times_count'],
                    'best_time_centiseconds': e['best_time'],
                    'is_relay': False,
                }
            else:
                existing['times_count'] += e['times_count']
                if e['best_time'] is not None and (
                        existing['best_time_centiseconds'] is None
                        or e['best_time'] < existing['best_time_centiseconds']):
                    existing['best_time_centiseconds'] = e['best_time']
        for key, row in merged.items():
            seen_keys.add(key)
            row['best_time'] = format_centiseconds(row['best_time_centiseconds']) if row['best_time_centiseconds'] else ''
            data.append(row)

        # Relay events where this swimmer appears in relay_swimmers JSON.
        # Prefilter in the DB with a text match on the JSON column, then
        # verify the exact name in Python (works on Postgres and sqlite).
        from django.db.models import TextField
        from django.db.models.functions import Cast
        from django.db.models import Q as _Q
        relay_results = Result.objects.filter(
            relay_swimmers__isnull=False,
            event__is_relay=True,
            time_centiseconds__gt=0,  # DQ'd relays stay on the meet page only
        ).annotate(
            relay_swimmers_text=Cast('relay_swimmers', TextField()),
        ).filter(
            # Special-upload legs carry the matched profile's id; the leg
            # NAME is the file's verbatim spelling, which can differ.
            _Q(relay_swimmers_text__icontains=swimmer.name)
            | _Q(relay_swimmers_text__icontains=f'"swimmer_id": {swimmer.id}'),
        ).select_related('event', 'championship')

        def _leg_is_swimmer(s):
            if not isinstance(s, dict):
                return isinstance(s, str) and s.upper() == swimmer.name.upper()
            if s.get('swimmer_id') == swimmer.id:
                return True
            return (s.get('name', '') or '').upper() == swimmer.name.upper()

        matched_relays = {}
        for r in relay_results:
            if not r.relay_swimmers:
                continue
            for s in r.relay_swimmers:
                if _leg_is_swimmer(s):
                    key = (r.event_id, r.championship.pool or '')
                    if key not in matched_relays:
                        matched_relays[key] = {'results': [], 'event': r.event}
                    matched_relays[key]['results'].append(r)
                    break

        for (eid, pool), info in matched_relays.items():
            if (eid, pool) in seen_keys:
                continue
            ev = info['event']
            best_cs = min(r.time_centiseconds for r in info['results'])
            # First-leg rule: a relay only surfaces under the swimmer's
            # individual times when they swam the FIRST leg (standing-start
            # split comparable to an individual time). Flying-start later legs
            # are saved with the relay but never shown as individual times.
            from championships.models import relay_first_leg_split_cs
            best_split = None
            best_split_cs = None
            for r in info['results']:
                st_cs = relay_first_leg_split_cs(r, swimmer.name, swimmer.id)
                if st_cs and (best_split is None or st_cs < best_split):
                    best_split = st_cs
                # Also find best leg split (any leg position)
                for leg in (r.relay_swimmers or []):
                    if isinstance(leg, dict) and _leg_is_swimmer(leg):
                        from importer.parsers.base import parse_time_to_centiseconds
                        leg_time = leg.get('split_time', '')
                        if leg_time:
                            cs = parse_time_to_centiseconds(leg_time)
                            if cs > 0 and (best_split_cs is None or cs < best_split_cs):
                                best_split_cs = cs
            # Show relay on profile if swimmer appears in ANY leg
            if best_split_cs is None and best_split is None:
                continue
            show_cs = best_split or best_split_cs
            data.append({
                'event_id': ev.id,
                'event_name': ev.name,
                'distance': ev.distance,
                'stroke': ev.stroke,
                'pool': pool,
                'times_count': len(info['results']),
                'best_time': format_centiseconds(show_cs),
                'best_time_centiseconds': show_cs,
                'relay_team_time': format_centiseconds(best_cs),
                'split_time': format_centiseconds(best_split_cs) if best_split_cs else None,
                'is_relay': True,
                'is_first_leg': best_split is not None,
            })

        return Response(data)

    @action(detail=True, methods=['get'], url_path='qualifying-gaps')
    def qualifying_gaps(self, request, pk=None):
        """Return the swimmer's qualifying gaps using current-year best times."""
        swimmer = self.get_object()
        from championships.models import Result
        from qualifying_times.models import QualifyingTime, QualifyingStandard
        from django.db.models import Min
        from django.utils import timezone
        from importer.parsers.base import format_centiseconds

        # Use the requested standard, or fall back to the latest one
        standard_id = request.query_params.get('standard')
        standard = None
        if standard_id and str(standard_id).isdigit():
            standard = QualifyingStandard.objects.filter(id=standard_id).first()
        if not standard:
            standard = QualifyingStandard.objects.first()
        if not standard:
            return Response([])

        current_year = timezone.now().year

        gaps = []
        # Check both LCM and SCM qualifying times
        for pool in ('LCM', 'SCM'):
            # Get swimmer's best times per event for this pool in the current year
            base_qs = Result.objects.filter(
                swimmer=swimmer,
                championship__pool=pool,
                time_centiseconds__gt=0,
                event__is_relay=False,
            )
            bests = (
                base_qs.filter(championship__date__year=current_year)
                .values('event__id', 'event__name')
                .annotate(best_cs=Min('time_centiseconds'))
            )
            best_by_event = {b['event__id']: b for b in bests}
            basis = 'current_year'
            if not best_by_event:
                # No current-season swims — fall back to all-time bests so the
                # tab still shows meaningful gaps for every swimmer.
                bests = (
                    base_qs.values('event__id', 'event__name')
                    .annotate(best_cs=Min('time_centiseconds'))
                )
                best_by_event = {b['event__id']: b for b in bests}
                basis = 'all_time'
            if not best_by_event:
                continue

            # Get qualifying times for swimmer's gender, this pool, and matching events
            qt_qs = QualifyingTime.objects.filter(
                standard=standard,
                gender=swimmer.sex,
                pool=pool,
                event_id__in=best_by_event.keys(),
            ).select_related('event')

            for qt in qt_qs:
                best = best_by_event.get(qt.event_id)
                if not best:
                    continue
                gap_cs = best['best_cs'] - qt.time_centiseconds
                pct = round((best['best_cs'] / qt.time_centiseconds - 1) * 100, 2) if qt.time_centiseconds else 0
                gaps.append({
                    'event_id': qt.event_id,
                    'event_name': best['event__name'],
                    'cut': qt.cut,
                    'pool': pool,
                    'standard_name': standard.name,
                    'swimmer_best_cs': best['best_cs'],
                    'swimmer_best': format_centiseconds(best['best_cs']),
                    'qualifying_cs': qt.time_centiseconds,
                    'qualifying_time': format_centiseconds(qt.time_centiseconds),
                    'gap_cs': gap_cs,
                    'gap_time': format_centiseconds(abs(gap_cs)),
                    'gap_pct': pct,
                    'qualified': gap_cs <= 0,
                    'basis': basis,
                })

        # Sort by gap (closest first)
        gaps.sort(key=lambda g: (g['pool'], g['cut'], g['gap_cs']))

        return Response(gaps)

    @action(detail=True, methods=['get'], url_path='events/(?P<event_id>[^/.]+)/history')
    def event_history(self, request, pk=None, event_id=None):
        """Get all times for a swimmer in a specific event.
        For relay events, finds results where swimmer appears in relay_swimmers."""
        swimmer = self.get_object()
        from championships.models import Result
        from core.models import Event
        from importer.parsers.base import format_centiseconds

        try:
            event = Event.objects.get(id=event_id)
        except Event.DoesNotExist:
            return Response({'error': 'Event not found'}, status=404)
        data = []
        pool = request.query_params.get('pool')

        # Swimmers with a recorded nationality change carry the era's flag on
        # EVERY swim (old country before the change, new country after it).
        # Swimmers who never changed keep clean rows — their single flag is
        # already in the profile header.
        has_nat_changes = swimmer.nationality_changes.exists()

        def represented(r):
            nat = r.nationality
            if nat and (has_nat_changes or nat.id != swimmer.nationality_id):
                return {'code': nat.code, 'name': nat.name, 'flag_url': nat.flag_url}
            return None

        if event.is_relay:
            # Search relay results for this swimmer's name
            relay_results = Result.objects.filter(
                event_id=event_id,
                relay_swimmers__isnull=False,
                time_centiseconds__gt=0,
            ).select_related('championship', 'championship__country', 'event', 'nationality').order_by('championship__date')
            # Open-water swims use the virtual 'OW' course; the event id is
            # already unique, so don't constrain by the meet's pool.
            if pool and event.stroke != 'Open Water':
                relay_results = relay_results.filter(championship__pool=pool)

            for r in relay_results:
                if not r.relay_swimmers:
                    continue
                # Find this swimmer in the relay — by the tagged profile id
                # (special uploads) or by exact name.
                swimmer_split = None
                leg_order = None
                found = False
                for idx, s in enumerate(r.relay_swimmers):
                    if isinstance(s, dict):
                        if (s.get('swimmer_id') == swimmer.id
                                or (s.get('name', '') or '').upper() == swimmer.name.upper()):
                            swimmer_split = s.get('split_time', '')
                            # True leg number when the file kept it; falls
                            # back to the stored position for full lineups.
                            leg_order = s.get('order') or (idx + 1)
                            found = True
                            break
                    elif isinstance(s, str) and s.upper() == swimmer.name.upper():
                        leg_order = idx + 1
                        found = True
                        break

                if not found:
                    continue

                # Exact swim date from program if available
                from championships.models import ProgramItem
                from datetime import timedelta
                swim_date = r.championship.date
                pi = ProgramItem.objects.filter(
                    championship=r.championship, event_id=event_id
                ).first()
                if pi and pi.day and r.championship.date:
                    swim_date = r.championship.date + timedelta(days=pi.day - 1)

                data.append({
                    'id': r.id,
                    'time': format_centiseconds(r.time_centiseconds),
                    'time_centiseconds': r.time_centiseconds,
                    'split_time': swimmer_split or '',
                    'leg_order': leg_order,
                    'round_type': r.round_type,
                    'fina_points': r.fina_points,
                    'team': r.swimmer.name,  # Team/club name
                    'is_relay': True,
                    'relay_swimmers': r.relay_swimmers,
                    'championship_id': r.championship.id,
                    'championship_name': r.championship.name,
                    'championship_date': swim_date,
                    'championship_location': r.championship.location,
                    'championship_country': r.championship.country.name if r.championship.country else '',
                    'pool': r.championship.pool,
                    'age_at_competition': r.age_at_competition,
                    'is_hc': r.is_hc,
                    'represented': represented(r),
                })
        else:
            # Individual event. DQ/DNS/DNF rows (time 0) stay on the meet
            # page but never in the profile's history/progression.
            results = Result.objects.filter(
                swimmer=swimmer, event_id=event_id, time_centiseconds__gt=0,
            ).select_related('championship', 'championship__country', 'event', 'nationality').order_by('championship__date')
            if pool and event.stroke != 'Open Water':
                results = results.filter(championship__pool=pool)

            # Build program day map: event_id+gender → day number → actual date
            from championships.models import ProgramItem
            from datetime import timedelta
            champ_ids = {r.championship_id for r in results}
            program_map = {}  # (champ_id, event_id, gender) → date
            for pi in ProgramItem.objects.filter(championship_id__in=champ_ids, event_id=event_id):
                champ = None
                for r in results:
                    if r.championship_id == pi.championship_id:
                        champ = r.championship
                        break
                if champ and champ.date and pi.day:
                    swim_date = champ.date + timedelta(days=pi.day - 1)
                    key = (pi.championship_id, pi.event_id, pi.gender)
                    program_map[key] = swim_date

            for r in results:
                # Try to get the exact swim date from the program
                swim_date = (program_map.get((r.championship_id, r.event_id, swimmer.sex))
                             or r.championship.date)
                data.append({
                    'id': r.id,
                    'time': format_centiseconds(r.time_centiseconds),
                    'time_centiseconds': r.time_centiseconds,
                    'round_type': r.round_type,
                    'fina_points': r.fina_points,
                    'team': r.team,
                    'is_relay': False,
                    'championship_id': r.championship.id,
                    'championship_name': r.championship.name,
                    'championship_date': swim_date,
                    'championship_location': r.championship.location,
                    'championship_country': r.championship.country.name if r.championship.country else '',
                    'pool': r.championship.pool,
                    'age_at_competition': r.age_at_competition,
                    'is_hc': r.is_hc,
                    'hc_type': r.hc_type,
                    'splits': r.splits or [],
                    'represented': represented(r),
                })
        return Response(data)

    @action(detail=True, methods=['get'], url_path='profile-stats')
    def profile_stats(self, request, pk=None):
        """Aggregated career stats for the swimmer profile page."""
        swimmer = self.get_object()
        from championships.models import Result, Championship
        from medals.models import Medal
        from records.models import Record
        from django.db.models import Count, Max, Q, Min
        from importer.parsers.base import format_centiseconds

        # Championships history
        champ_ids = Result.objects.filter(swimmer=swimmer).values_list(
            'championship_id', flat=True).distinct()
        championships = Championship.objects.filter(id__in=champ_ids).select_related(
            'country', 'classification_category', 'classification').order_by('-date')
        # Meets swum under a previous nationality (old-flag indicator)
        old_nat_by_champ = {}
        # Same rule as event_history: a swimmer with a recorded nationality
        # change shows the represented flag on every meet (old AND new era);
        # everyone else only ever gets the differs-from-current indicator.
        nat_rows = Result.objects.filter(swimmer=swimmer, nationality__isnull=False)
        if not swimmer.nationality_changes.exists():
            nat_rows = nat_rows.exclude(nationality_id=swimmer.nationality_id)
        for row in (nat_rows
                    .values('championship_id', 'nationality__code',
                            'nationality__name', 'nationality__flag_url')
                    .distinct()):
            old_nat_by_champ[row['championship_id']] = {
                'code': row['nationality__code'],
                'name': row['nationality__name'],
                'flag_url': row['nationality__flag_url'],
            }
        champs_data = [{
            'id': c.id, 'name': c.name, 'date': c.date,
            'pool': c.pool,
            'country': c.country.name if c.country else '',
            'country_code': c.country.code if c.country else '',
            'flag_url': c.country.flag_url if c.country else '',
            'category': c.classification_category.name if c.classification_category else '',
            'classification': c.classification.name if c.classification else '',
            'represented': old_nat_by_champ.get(c.id),
        } for c in championships]

        # Medal summary
        medals_qs = Medal.objects.filter(swimmer=swimmer)
        medal_counts = medals_qs.aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        )
        # International medals only (exclude National/Other classification categories)
        intl_medals_qs = medals_qs.exclude(
            championship__classification_category__name__in=['National', 'Other']
        )
        intl_medal_counts = intl_medals_qs.aggregate(
            gold=Count('id', filter=Q(medal_type='GOLD')),
            silver=Count('id', filter=Q(medal_type='SILVER')),
            bronze=Count('id', filter=Q(medal_type='BRONZE')),
            total=Count('id'),
        )

        # Medals by classification category (for the stacked bar chart)
        medals_by_level = list(
            medals_qs.values('championship__classification_category__name')
            .annotate(
                gold=Count('id', filter=Q(medal_type='GOLD')),
                silver=Count('id', filter=Q(medal_type='SILVER')),
                bronze=Count('id', filter=Q(medal_type='BRONZE')),
            )
            .order_by('championship__classification_category__name')
        )
        for m in medals_by_level:
            m['category'] = m.pop('championship__classification_category__name') or 'Uncategorized'

        # Medals grouped by classification hierarchy
        all_medals = list(
            medals_qs.select_related(
                'event', 'championship',
                'championship__classification_category',
                'championship__classification',
                'championship__sub_classification',
            ).order_by('-championship__date')
        )
        # Build tree: category → classification → sub_classification → medals
        from collections import OrderedDict
        medals_tree = OrderedDict()
        for m in all_medals:
            c = m.championship
            cat_name = c.classification_category.name if c.classification_category else 'Uncategorized'
            cls_name = c.classification.name if c.classification else 'General'
            sub_name = c.sub_classification.name if c.sub_classification else None

            if cat_name not in medals_tree:
                medals_tree[cat_name] = {'gold': 0, 'silver': 0, 'bronze': 0, 'classifications': OrderedDict()}
            cat = medals_tree[cat_name]
            cat[{'GOLD': 'gold', 'SILVER': 'silver', 'BRONZE': 'bronze'}[m.medal_type]] += 1

            if cls_name not in cat['classifications']:
                cat['classifications'][cls_name] = {'gold': 0, 'silver': 0, 'bronze': 0, 'sub_classifications': OrderedDict(), 'medals': []}
            cls = cat['classifications'][cls_name]
            cls[{'GOLD': 'gold', 'SILVER': 'silver', 'BRONZE': 'bronze'}[m.medal_type]] += 1

            medal_data = {
                'id': m.id, 'medal_type': m.medal_type,
                'event_name': m.event.name,
                'championship_name': c.name,
                'championship_id': c.id,
                'championship_date': c.date,
            }

            if sub_name:
                if sub_name not in cls['sub_classifications']:
                    cls['sub_classifications'][sub_name] = {'gold': 0, 'silver': 0, 'bronze': 0, 'medals': []}
                sub = cls['sub_classifications'][sub_name]
                sub[{'GOLD': 'gold', 'SILVER': 'silver', 'BRONZE': 'bronze'}[m.medal_type]] += 1
                sub['medals'].append(medal_data)
            else:
                cls['medals'].append(medal_data)

        # Serialize the tree
        medals_hierarchy = []
        for cat_name, cat_data in medals_tree.items():
            cat_entry = {
                'name': cat_name, 'gold': cat_data['gold'], 'silver': cat_data['silver'], 'bronze': cat_data['bronze'],
                'classifications': [],
            }
            for cls_name, cls_data in cat_data['classifications'].items():
                cls_entry = {
                    'name': cls_name, 'gold': cls_data['gold'], 'silver': cls_data['silver'], 'bronze': cls_data['bronze'],
                    'medals': cls_data['medals'],
                    'sub_classifications': [],
                }
                for sub_name, sub_data in cls_data['sub_classifications'].items():
                    cls_entry['sub_classifications'].append({
                        'name': sub_name, 'gold': sub_data['gold'], 'silver': sub_data['silver'], 'bronze': sub_data['bronze'],
                        'medals': sub_data['medals'],
                    })
                cat_entry['classifications'].append(cls_entry)
            medals_hierarchy.append(cat_entry)

        # Best FINA points
        best_fina_result = Result.objects.filter(
            swimmer=swimmer, fina_points__isnull=False
        ).select_related('event', 'championship').order_by('-fina_points').first()
        best_fina = None
        if best_fina_result:
            best_fina = {
                'points': best_fina_result.fina_points,
                'event_name': best_fina_result.event.name,
                'championship_name': best_fina_result.championship.name,
                'championship_id': best_fina_result.championship.id,
            }

        # Best FINA points this season — fall back to the swimmer's most
        # recent active season when they have no current-year results.
        from datetime import date as _date
        season_year = _date.today().year
        season_qs = Result.objects.filter(
            swimmer=swimmer, fina_points__isnull=False)
        if not season_qs.filter(championship__date__year=season_year).exists():
            latest_date = (season_qs.order_by('-championship__date')
                           .values_list('championship__date', flat=True).first())
            if latest_date:
                season_year = latest_date.year
        season_best_result = season_qs.filter(
            championship__date__year=season_year,
        ).select_related('event', 'championship').order_by('-fina_points').first()
        season_best_fina = None
        if season_best_result:
            season_best_fina = {
                'points': season_best_result.fina_points,
                'event_name': season_best_result.event.name,
                'championship_name': season_best_result.championship.name,
                'championship_id': season_best_result.championship.id,
                'year': season_year,
            }

        # Records held — for relay first-leg records, show the individual
        # event name and split time instead of the relay event/team time
        records = []
        for r in Record.objects.filter(swimmer=swimmer).select_related('event', 'result__championship'):
            event_name = r.event.name
            time_display = r.formatted_time
            # If this is a relay record but swimmer is individual, show individual event
            if r.event.is_relay and not swimmer.is_relay_team and r.result:
                from championships.models import relay_first_leg_split_cs
                if relay_first_leg_split_cs(r.result, swimmer.name, swimmer.id):
                    ind_dist = r.event.distance // 4 if r.event.distance else 0
                    if ind_dist:
                        event_name = f'{ind_dist} M {r.event.stroke}'
                    time_display = r.result.relay_swimmers[0]['split_time']
            records.append({
                'id': r.id,
                'record_type': r.record_type,
                'event_name': event_name,
                'time': time_display,
                'time_centiseconds': r.time_centiseconds,
                'location': r.location,
                'meet_name': r.result.championship.name if r.result_id and r.result and r.result.championship_id else r.meet_name,
                'pool': r.pool,
                'date': r.result_date,
            })

        # Best event (highest FINA across events)
        best_event_agg = (
            Result.objects.filter(swimmer=swimmer, fina_points__isnull=False)
            .values('event__name')
            .annotate(best_fina=Max('fina_points'))
            .order_by('-best_fina')
            .first()
        )

        # FINA points distribution — count of results in each tier range
        fina_results = list(
            Result.objects.filter(swimmer=swimmer, fina_points__isnull=False)
            .values_list('fina_points', flat=True)
        )
        tier_ranges = [
            (1000, 1200, 'World-Class'),
            (900, 999, 'International Elite'),
            (800, 899, 'Elite'),
            (700, 799, 'High Performance'),
            (600, 699, 'Advanced'),
            (500, 599, 'Competitive'),
            (400, 499, 'Developing'),
            (300, 399, 'Foundation'),
            (200, 299, 'Novice'),
            (100, 199, 'Entry Level'),
        ]
        fina_distribution = []
        for low, high, label in tier_ranges:
            count = sum(1 for p in fina_results if low <= p <= high)
            fina_distribution.append({'low': low, 'high': high, 'label': label, 'count': count})
        # Trim empty tiers from top and bottom
        while fina_distribution and fina_distribution[0]['count'] == 0:
            fina_distribution.pop(0)
        while fina_distribution and fina_distribution[-1]['count'] == 0:
            fina_distribution.pop()

        # Top 3 personal bests. A personal best is the FASTEST swim of an
        # event in one pool — the same best time the Times tab and the
        # rankings show — and the three shown are the ones worth the most
        # FINA points (one per event). Picking the swim with the most points
        # instead let a slower swim stand as the "best" whenever a faster
        # one carried fewer (or wrongly computed) points.
        pb_by_pool = {}
        for row in (Result.objects
                    .filter(swimmer=swimmer, time_centiseconds__gt=0)
                    .values('id', 'event_id', 'championship__pool',
                            'time_centiseconds', 'fina_points')):
            key = (row['event_id'], row['championship__pool'] or '')
            cur = pb_by_pool.get(key)
            rank = (row['time_centiseconds'], -(row['fina_points'] or 0))
            if cur is None or rank < (cur['time_centiseconds'], -(cur['fina_points'] or 0)):
                pb_by_pool[key] = row
        pb_by_event = {}
        for (event_id, _pool), row in pb_by_pool.items():
            if not row['fina_points'] or row['fina_points'] <= 0:
                continue
            cur = pb_by_event.get(event_id)
            if cur is None or row['fina_points'] > cur['fina_points']:
                pb_by_event[event_id] = row
        top_rows = sorted(pb_by_event.values(),
                          key=lambda x: (-x['fina_points'], x['time_centiseconds']))[:3]
        top_by_id = {r.id: r for r in Result.objects.filter(
            id__in=[x['id'] for x in top_rows]).select_related('event', 'championship')}
        top_pbs = []
        for te in top_rows:
            r = top_by_id.get(te['id'])
            if r:
                from championships.models import ProgramItem
                from datetime import timedelta
                swim_date = r.championship.date
                pi = ProgramItem.objects.filter(
                    championship=r.championship, event=r.event, gender=swimmer.sex
                ).first()
                if pi and pi.day and r.championship.date:
                    swim_date = r.championship.date + timedelta(days=pi.day - 1)
                top_pbs.append({
                    'event_name': r.event.name,
                    'time': format_centiseconds(r.time_centiseconds),
                    'fina_points': r.fina_points,
                    'meet_name': r.championship.name,
                    'meet_date': swim_date,
                    'pool': r.championship.pool,
                })

        # ---------- Career summary (Overall tab) — facts no other section
        # shows: debut + age, span/seasons, distance raced, specialty,
        # podium rate, most decorated meet, clubs/hosts, career time drop.
        from django.db.models import Sum
        career_summary = None
        res_all = Result.objects.filter(swimmer=swimmer)
        total_swims = res_all.count()
        span = res_all.aggregate(first=Min('championship__date'),
                                 last=Max('championship__date'))
        if span['first'] and total_swims:
            def _age_on(d):
                if swimmer.date_of_birth:
                    return (d.year - swimmer.date_of_birth.year
                            - ((d.month, d.day) < (swimmer.date_of_birth.month,
                                                   swimmer.date_of_birth.day)))
                if swimmer.birth_year:
                    return d.year - swimmer.birth_year
                return None

            seasons = {d.year for d in
                       res_all.values_list('championship__date', flat=True) if d}
            debut_c = (Championship.objects.filter(id__in=champ_ids)
                       .order_by('date').first())
            dist_m = (res_all.filter(event__is_relay=False)
                      .aggregate(m=Sum('event__distance'))['m'] or 0)

            ind = res_all.filter(event__is_relay=False)
            stroke_rows = list(ind.values('event__stroke')
                               .annotate(n=Count('id')).order_by('-n'))
            top_stroke = stroke_rows[0]['event__stroke'] if stroke_rows else None
            # the distance range is read from the swims of that stroke only,
            # so the pair names one specialty ("Distance · Freestyle") and
            # not a stroke from one event and a distance from another
            dist_rows = list((ind.filter(event__stroke=top_stroke) if top_stroke else ind)
                             .values('event__distance').annotate(n=Count('id')))
            sprint = sum(r['n'] for r in dist_rows if (r['event__distance'] or 0) <= 100)
            middle = sum(r['n'] for r in dist_rows if 100 < (r['event__distance'] or 0) <= 400)
            longd = sum(r['n'] for r in dist_rows if (r['event__distance'] or 0) > 400)
            bucket = None
            if sprint + middle + longd:
                bucket = max((('Sprint', sprint), ('Middle-distance', middle),
                              ('Distance', longd)), key=lambda x: x[1])[0]

            top_meet = (medals_qs.values('championship__name', 'championship_id')
                        .annotate(n=Count('id'))
                        .order_by('-n', '-championship__date').first())

            from teams.utils import normalize_team_key, strip_squad_number
            club_keys = set()
            for t in (res_all.exclude(team='').exclude(team__isnull=True)
                      .values_list('team', flat=True).distinct()):
                base = strip_squad_number((t or '').strip())
                if base:
                    club_keys.add(normalize_team_key(base) or base.casefold())
            host_countries = (Championship.objects
                              .filter(id__in=champ_ids, country__isnull=False)
                              .values('country_id').distinct().count())

            improvement = None
            if best_event_agg:
                ev_qs = ind.filter(event__name=best_event_agg['event__name'],
                                   time_centiseconds__gt=0)
                first_d = ev_qs.aggregate(d=Min('championship__date'))['d']
                if first_d:
                    first_best = (ev_qs.filter(championship__date__year=first_d.year)
                                  .aggregate(b=Min('time_centiseconds'))['b'])
                    all_best = ev_qs.aggregate(b=Min('time_centiseconds'))['b']
                    if first_best and all_best and first_best > all_best:
                        improvement = {
                            'event_name': best_event_agg['event__name'],
                            'seconds': round((first_best - all_best) / 100.0, 2),
                            'percent': round((first_best - all_best) * 100.0 / first_best, 1),
                            'from_time': format_centiseconds(first_best),
                            'to_time': format_centiseconds(all_best),
                            'from_year': first_d.year,
                        }

            career_summary = {
                'debut': {'meet': debut_c.name, 'meet_id': debut_c.id,
                          'date': debut_c.date, 'age': _age_on(debut_c.date)},
                'first_date': span['first'], 'last_date': span['last'],
                'years_active': span['last'].year - span['first'].year + 1,
                'seasons': len(seasons),
                'total_swims': total_swims,
                'distance_km': round(dist_m / 1000.0, 1),
                'specialty_stroke': top_stroke,
                'specialty_range': bucket,
                'podium_pct': min(100, round(100 * medal_counts['total'] / total_swims)),
                'top_meet': ({'name': top_meet['championship__name'],
                              'id': top_meet['championship_id'],
                              'medals': top_meet['n']} if top_meet else None),
                'clubs_count': len(club_keys),
                'host_countries': host_countries,
                'improvement': improvement,
                'pb_age': (_age_on(best_fina_result.championship.date)
                           if best_fina_result and best_fina_result.championship_id else None),
            }

        return Response({
            'total_championships': len(champs_data),
            'total_races': total_swims,
            'championships': champs_data,
            'medals': medal_counts,
            'intl_medals': intl_medal_counts,
            'medals_by_level': medals_by_level,
            'medals_hierarchy': medals_hierarchy,
            'best_fina': best_fina,
            'season_best_fina': season_best_fina,
            'best_event': best_event_agg['event__name'] if best_event_agg else None,
            'records': records,
            'total_records': len(records),
            'fina_distribution': fina_distribution,
            'top_personal_bests': top_pbs,
            'career_summary': career_summary,
        })

    @action(detail=False, methods=['get'])
    def compare(self, request):
        """Compare up to 5 swimmers side-by-side."""
        ids = request.query_params.get('ids', '')
        # digits only: a hand-edited ?ids=abc used to raise a 500
        id_list = [i.strip() for i in ids.split(',') if i.strip().isdigit()][:5]
        if len(id_list) < 2:
            return Response({'error': 'At least 2 swimmer IDs required'}, status=400)

        from championships.models import Result
        from medals.models import Medal
        from records.models import Record
        from django.db.models import Count, Max, Min, Q, Avg
        from importer.parsers.base import format_centiseconds

        swimmers = Swimmer.objects.filter(id__in=id_list).select_related('nationality')
        swimmer_map = {s.id: s for s in swimmers}

        # Collect all events across these swimmers
        all_events_raw = (
            Result.objects.filter(swimmer_id__in=id_list, swimmer__is_relay_team=False)
            .values('event__id', 'event__name', 'event__sort_order', 'event__distance', 'event__is_relay', 'championship__pool')
            .distinct()
        )
        # Build event keys that at least 2 swimmers share
        event_swimmers = {}
        for row in Result.objects.filter(swimmer_id__in=id_list, swimmer__is_relay_team=False).values('event_id', 'championship__pool', 'swimmer_id').distinct():
            key = (row['event_id'], row['championship__pool'] or '')
            event_swimmers.setdefault(key, set()).add(row['swimmer_id'])

        data = []
        for sid in id_list:
            s = swimmer_map.get(int(sid))
            if not s:
                continue

            results_qs = Result.objects.filter(swimmer=s, swimmer__is_relay_team=False)

            # Aggregates
            agg = results_qs.aggregate(
                total_swims=Count('id'),
                total_championships=Count('championship_id', distinct=True),
                best_fina=Max('fina_points'),
                avg_fina=Avg('fina_points'),
            )

            # Medal counts
            medal_agg = Medal.objects.filter(swimmer=s).aggregate(
                gold=Count('id', filter=Q(medal_type='GOLD')),
                silver=Count('id', filter=Q(medal_type='SILVER')),
                bronze=Count('id', filter=Q(medal_type='BRONZE')),
                total=Count('id'),
            )

            # Records count
            records_count = Record.objects.filter(swimmer=s).count()

            # Personal bests per event+pool
            pbs = {}
            for row in results_qs.values('event_id', 'event__name', 'championship__pool').annotate(
                best=Min('time_centiseconds'), count=Count('id')
            ).order_by('event__sort_order', 'event__distance'):
                pool = row['championship__pool'] or ''
                key = (row['event_id'], pool)
                pbs[key] = {
                    'event_name': row['event__name'],
                    'pool': pool,
                    'best_time': format_centiseconds(row['best']),
                    'best_cs': row['best'],
                    'swims': row['count'],
                }

            data.append({
                'id': s.id,
                'name': s.name,
                'photo': s.photo.url if s.photo else None,
                'nationality': s.nationality.name if s.nationality else '',
                'nationality_code': s.nationality.code if s.nationality else '',
                'flag_url': s.nationality.flag_url if s.nationality else '',
                'sex': s.sex,
                'age': s.age,
                'club': s.club,
                'total_swims': agg['total_swims'],
                'total_championships': agg['total_championships'],
                'best_fina': agg['best_fina'],
                'avg_fina': round(agg['avg_fina']) if agg['avg_fina'] else None,
                'medals': medal_agg,
                'records_count': records_count,
                'personal_bests': pbs,
            })

        # Find shared events (events where at least 2 of the compared swimmers have results)
        shared_events = []
        seen = set()
        for (eid, pool), sids in sorted(event_swimmers.items(), key=lambda x: len(x[1]), reverse=True):
            if len(sids) >= 2 and (eid, pool) not in seen:
                seen.add((eid, pool))
                # Get event name from any swimmer's pbs
                event_name = None
                for d in data:
                    pb = d['personal_bests'].get((eid, pool))
                    if pb:
                        event_name = pb['event_name']
                        break
                if event_name:
                    shared_events.append({'event_id': eid, 'pool': pool, 'event_name': event_name})

        # Serialize pbs as dict with string keys for JSON
        for d in data:
            d['personal_bests'] = {f"{k[0]}_{k[1]}": v for k, v in d['personal_bests'].items()}

        return Response({
            'swimmers': data,
            'shared_events': shared_events,
        })

    @action(detail=True, methods=['get'])
    def progression(self, request, pk=None):
        """Time progression for a swimmer's top 5 events (last 5 times each)."""
        swimmer = self.get_object()
        from championships.models import Result
        from django.db.models import Min, Count
        from importer.parsers.base import format_centiseconds

        pool = request.query_params.get('pool', 'LCM')

        # Find top 5 events by best FINA or most swims
        event_stats = (
            Result.objects.filter(
                swimmer=swimmer, swimmer__is_relay_team=False,
                championship__pool=pool, event__is_relay=False,
                time_centiseconds__gt=0,  # DQ/DNS rows never feed the profile
            )
            .values('event_id', 'event__name', 'event__stroke', 'event__sort_order')
            .annotate(count=Count('id'), best=Min('time_centiseconds'))
            .order_by('best')[:5]
        )

        lines = []
        for es in event_stats:
            # ONE point per meet — the fastest swim there (heats + finals of
            # the same meet otherwise plot as two noisy points).
            best_per_meet = list(
                Result.objects.filter(
                    swimmer=swimmer, event_id=es['event_id'],
                    championship__pool=pool, time_centiseconds__gt=0,
                )
                .values('championship_id', 'championship__name', 'championship__date')
                .annotate(best=Min('time_centiseconds'))
                .order_by('-championship__date')[:5]
            )
            # FINA points of each meet's fastest swim
            finas = {
                (f['championship_id'], f['time_centiseconds']): f['fina_points']
                for f in Result.objects.filter(
                    swimmer=swimmer, event_id=es['event_id'],
                    championship_id__in=[b['championship_id'] for b in best_per_meet],
                    time_centiseconds__gt=0,
                ).values('championship_id', 'time_centiseconds', 'fina_points')
            }
            points = []
            for r in reversed(best_per_meet):
                points.append({
                    'date': r['championship__date'].isoformat(),
                    'time': format_centiseconds(r['best']),
                    'time_cs': r['best'],
                    'meet': r['championship__name'],
                    'fina': finas.get((r['championship_id'], r['best'])),
                })
            lines.append({
                'event_id': es['event_id'],
                'event_name': es['event__name'],
                'stroke': es['event__stroke'],
                'points': points,
            })
        return Response(lines)

    @action(detail=True, methods=['post'], url_path='change-nationality')
    def change_nationality(self, request, pk=None):
        """Admin: manually change a swimmer's nationality, recording a
        NationalityChange entry so it shows in transfer history."""
        import datetime
        from core.permissions import is_admin
        from core.models import Country
        from .models import NationalityChange

        if not is_admin(request.user):
            return Response({'error': 'Admin only'}, status=403)

        swimmer = self.get_object()
        country_id = request.data.get('country')
        if not country_id:
            return Response({'error': 'country is required'}, status=400)
        try:
            country = Country.objects.get(pk=country_id)
        except Country.DoesNotExist:
            return Response({'error': 'Country not found'}, status=400)

        # Optional explicit previous nationality (defaults to the swimmer's
        # current one). Lets admins record historical changes accurately.
        from_country = swimmer.nationality
        raw_from = request.data.get('from_country')
        if raw_from:
            try:
                from_country = Country.objects.get(pk=raw_from)
            except Country.DoesNotExist:
                return Response({'error': 'Previous country not found'}, status=400)
        if from_country and from_country.id == country.id:
            return Response({'error': 'Old and new nationality are the same'}, status=400)

        raw_date = request.data.get('effective_date')
        if raw_date:
            try:
                effective_date = datetime.date.fromisoformat(raw_date)
            except ValueError:
                return Response({'error': 'effective_date must be YYYY-MM-DD'}, status=400)
        else:
            effective_date = datetime.date.today()

        # Never record the exact same change twice (double submits)
        if not NationalityChange.objects.filter(
            swimmer=swimmer, from_country=from_country, to_country=country,
            effective_date=effective_date,
        ).exists():
            NationalityChange.objects.create(
                swimmer=swimmer,
                from_country=from_country,
                to_country=country,
                effective_date=effective_date,
                notes=request.data.get('notes', '') or '',
            )
        # STRICT: the current nationality always follows the change timeline
        # — the latest change already in effect (effective_date <= today)
        # wins, so the profile header can never disagree with the recorded
        # history. A future-dated change applies once its date passes.
        from .models import sync_nationality_from_timeline
        sync_nationality_from_timeline(swimmer)

        # Re-stamp per-result nationality from the full change timeline: swims
        # at meets before the change keep the old country, later swims carry
        # the new one. Country attribution everywhere reads Result.nationality.
        from .models import restamp_result_nationalities
        restamp_result_nationalities(swimmer)
        # Recompute medals for all championships this swimmer participated in
        from championships.models import Result as _Result, Championship as _Champ
        from medals.utils import recompute_medals
        champ_ids = set(_Result.objects.filter(swimmer=swimmer).values_list('championship_id', flat=True))
        for cid in champ_ids:
            recompute_medals(_Champ.objects.get(id=cid))
        return Response(SwimmerDetailSerializer(swimmer).data)

    @action(detail=True, methods=['get'], url_path='transfer-history')
    def transfer_history(self, request, pk=None):
        """Club transfer history and nationality changes for a swimmer."""
        from django.db.models import Min, Max, Count, Q
        from championships.models import Result
        from .models import NationalityChange

        swimmer = self.get_object()

        # Club history derived from results
        all_results = Result.objects.filter(swimmer=swimmer, swimmer__is_relay_team=False)

        # Named clubs ("LP" = libre passage, i.e. no club — not a club name)
        club_history = (
            all_results.exclude(team='').exclude(team__isnull=True)
            .exclude(team__iexact='LP')
            .values('team')
            .annotate(
                first_meet_date=Min('championship__date'),
                last_meet_date=Max('championship__date'),
                meets=Count('championship', distinct=True),
                results=Count('id'),
            )
            .order_by('first_meet_date')
        )

        # Merge duplicate club names using the canonical team key
        # (case-, punctuation- and squad-suffix-insensitive), so
        # "MC ALGER" / "Mc Alger" / "MC ALGER 2" / "Al-Ahly" / "AL AHLY"
        # all collapse into one club entry.
        import re
        from teams.utils import normalize_team_key, strip_squad_number
        merged = {}
        for c in club_history:
            # Normalize: strip, collapse whitespace, drop squad numbers
            name = strip_squad_number(c['team'].strip())
            normalized = re.sub(r'\s+', ' ', name)
            # If name ends with " X" where X is a single stray char, strip it
            candidate = re.sub(r'\s+\S$', '', normalized)
            cand_key = normalize_team_key(candidate)
            norm_key = normalize_team_key(normalized) or normalized.casefold()
            key = cand_key if cand_key and cand_key in merged else norm_key
            if key in merged:
                entry = merged[key]
                entry['meets'] += c['meets']
                entry['results'] += c['results']
                if c['first_meet_date'] < entry['first_meet_date']:
                    entry['first_meet_date'] = c['first_meet_date']
                if c['last_meet_date'] > entry['last_meet_date']:
                    entry['last_meet_date'] = c['last_meet_date']
                # Prefer the uppercase/longer display form
                if normalized.isupper() and not entry['club'].isupper():
                    entry['club'] = normalized
            else:
                merged[norm_key] = {
                    'club': normalized,
                    'first_meet_date': c['first_meet_date'],
                    'last_meet_date': c['last_meet_date'],
                    'meets': c['meets'],
                    'results': c['results'],
                }

        clubs = sorted([
            {
                'club': v['club'],
                'first_meet': str(v['first_meet_date']),
                'last_meet': str(v['last_meet_date']),
                'last_meet_date': v['last_meet_date'],
                'meets': v['meets'],
                'results': v['results'],
            }
            for v in merged.values()
        ], key=lambda c: c['first_meet'])

        # Attach club country info from Team records (matched by normalized name)
        from teams.models import Team
        from teams.utils import normalize_team_key
        team_by_key = {}
        for t in Team.objects.select_related('country'):
            team_by_key.setdefault(normalize_team_key(t.name), t)
        latest_date = max((c['last_meet_date'] for c in clubs), default=None)
        from teams.utils import national_team_country
        for c in clubs:
            t = team_by_key.get(normalize_team_key(c['club']))
            country = t.country if t else None
            is_national = bool(t and t.is_national_team)
            if not t:
                # No Team record (bare "TUN", "Tunisia", "TUNISIE"…):
                # recognize national-team spellings in any language. A bare
                # IOC code only counts when it matches the swimmer's own
                # nationality (club abbreviations collide with codes).
                nt = national_team_country(c['club'], swimmer.nationality)
                if nt:
                    country = nt
                    is_national = True
            c['country'] = country.name if country else None
            c['country_code'] = country.code if country else None
            c['country_flag'] = country.flag_url if country else None
            c['is_national'] = is_national

        # One row per national team: every spelling the files used ("TUN",
        # "Tunisia", "TUNISIE", "Federation Tunisienne de Natation") folds
        # into a single entry carrying the country's own name.
        folded = []
        nat_by_code = {}
        for c in clubs:
            if not (c['is_national'] and c['country_code']):
                folded.append(c)
                continue
            agg = nat_by_code.get(c['country_code'])
            if not agg:
                agg = dict(c, club=c['country'])
                nat_by_code[c['country_code']] = agg
                folded.append(agg)
            else:
                agg['meets'] += c['meets']
                agg['results'] += c['results']
                agg['first_meet'] = min(agg['first_meet'], c['first_meet'])
                agg['last_meet'] = max(agg['last_meet'], c['last_meet'])
                agg['last_meet_date'] = max(agg['last_meet_date'], c['last_meet_date'])
        clubs = folded
        # A club stops being "current" the moment the swimmer competes for a
        # different club — only the most recent club is current. National
        # teams run in parallel with clubs, so they stay "current" while the
        # swimmer competed for them within a year of their latest meet.
        latest_club_date = max(
            (c['last_meet_date'] for c in clubs if not c['is_national']),
            default=None)
        for c in clubs:
            if c['is_national']:
                c['is_current'] = bool(
                    latest_date and (latest_date - c['last_meet_date']).days <= 365)
            else:
                c['is_current'] = c['last_meet_date'] == latest_club_date
            del c['last_meet_date']

        # Nationality changes — stable order, exact duplicates collapsed
        # (double submissions used to create identical rows)
        changes = NationalityChange.objects.filter(swimmer=swimmer).select_related(
            'from_country', 'to_country').order_by('effective_date', 'id')
        nationality_history = []
        seen_changes = set()
        for ch in changes:
            dedupe_key = (ch.from_country_id, ch.to_country_id,
                          ch.effective_date, (ch.notes or '').strip())
            if dedupe_key in seen_changes:
                continue
            seen_changes.add(dedupe_key)
            nationality_history.append({
                'id': ch.id,
                'from_country': ch.from_country.name if ch.from_country else None,
                'from_country_code': ch.from_country.code if ch.from_country else None,
                'from_country_flag': ch.from_country.flag_url if ch.from_country else None,
                'to_country': ch.to_country.name,
                'to_country_code': ch.to_country.code,
                'to_country_flag': ch.to_country.flag_url,
                'effective_date': str(ch.effective_date),
                'notes': ch.notes,
            })

        # Single nationality entry — just current nationality with total meets
        total_meets = Result.objects.filter(
            swimmer=swimmer
        ).values('championship').distinct().count()
        nationality_meet_counts = [{
            'country': swimmer.nationality.name if swimmer.nationality else 'Unknown',
            'country_code': swimmer.nationality.code if swimmer.nationality else '',
            'country_flag': swimmer.nationality.flag_url if swimmer.nationality else '',
            'meets': total_meets,
        }]

        return Response({
            'clubs': clubs,
            'nationality_changes': nationality_history,
            'nationality_meet_counts': nationality_meet_counts,
        })

    @action(detail=True, methods=['post'], url_path='rename-club')
    def rename_club(self, request, pk=None):
        """Admin: rename a club entry in THIS swimmer's representation
        history. Updates every result of this swimmer filed under the old
        club (matched by the same normalized key the Representations tab
        merges with, so squad variants like "MC ALGER 2" follow along, each
        keeping its squad number). Renamed results are marked manually
        edited so re-imports never restore the old name.
        """
        from core.permissions import is_admin
        if not is_admin(request.user):
            return Response({'error': 'Admin only'}, status=403)
        old_club = (request.data.get('old_club') or '').strip()
        new_club = (request.data.get('new_club') or '').strip()
        if not old_club or not new_club:
            return Response({'error': 'old_club and new_club are required'}, status=400)
        if old_club == new_club:
            return Response({'error': 'The new club name is the same'}, status=400)

        from championships.models import Result
        from teams.utils import normalize_team_key, strip_squad_number
        swimmer = self.get_object()
        old_key = normalize_team_key(strip_squad_number(old_club)) or old_club.casefold()

        updated = 0
        for r in Result.objects.filter(swimmer=swimmer).exclude(team=''):
            team = (r.team or '').strip()
            base = strip_squad_number(team)
            key = normalize_team_key(base) or base.casefold()
            if key != old_key:
                continue
            suffix = team[len(base):]
            r.team = (new_club + suffix).strip()
            r.manually_edited = True
            r.save(update_fields=['team', 'manually_edited'])
            updated += 1

        # The profile's current-club field follows when it named the old club
        swimmer_base = strip_squad_number((swimmer.club or '').strip())
        if swimmer_base and (normalize_team_key(swimmer_base) or swimmer_base.casefold()) == old_key:
            swimmer.club = new_club
            swimmer.manually_edited = True
            swimmer.save(update_fields=['club', 'manually_edited'])

        return Response({'updated_results': updated, 'new_club': new_club})

    @action(detail=True, methods=['post'], url_path='set-club-country')
    def set_club_country(self, request, pk=None):
        """Admin: correct the country of a club shown in the Representations
        tab. Club countries are auto-voted from the host country of National
        meets, so a foreign guest club (e.g. a French club swimming at a
        Tunisian national meet) gets filed under the host's country. The
        club's Team record is global, so the correction applies everywhere
        the club appears; auto team creation never overwrites an existing
        team, so the manual country sticks across re-imports.
        """
        from core.permissions import is_admin
        if not is_admin(request.user):
            return Response({'error': 'Admin only'}, status=403)
        club = (request.data.get('club') or '').strip()
        code = (request.data.get('country_code') or '').strip().upper()
        if not club or not code:
            return Response({'error': 'club and country_code are required'},
                            status=400)
        from core.models import Country
        country = Country.objects.filter(code=code).first()
        if not country:
            return Response({'error': f'Unknown country code {code}'}, status=400)

        from teams.models import Team
        from teams.utils import normalize_team_key, strip_squad_number
        base = strip_squad_number(club)
        key = normalize_team_key(base) or base.casefold()
        team = None
        for t in Team.objects.all():
            if (normalize_team_key(t.name) or t.name.casefold()) == key:
                team = t
                break
        created = False
        if team:
            team.country = country
            team.country_manually_set = True
            team.save(update_fields=['country', 'country_manually_set'])
        else:
            team = Team.objects.create(name=base, country=country,
                                       country_manually_set=True)
            created = True
        return Response({
            'team_id': team.id, 'club': team.name, 'created': created,
            'country': country.name, 'country_code': country.code,
            'country_flag': country.flag_url,
        })

    @action(detail=True, methods=['delete'],
            url_path='nationality-changes/(?P<change_id>[0-9]+)')
    def delete_nationality_change(self, request, pk=None, change_id=None):
        """Admin: remove a wrong/duplicate nationality-change history entry."""
        from core.permissions import is_admin
        from .models import NationalityChange
        if not is_admin(request.user):
            return Response({'error': 'Admin only'}, status=403)
        try:
            ch = NationalityChange.objects.get(pk=change_id, swimmer_id=pk)
        except NationalityChange.DoesNotExist:
            return Response({'error': 'Not found'}, status=404)
        swimmer = ch.swimmer
        ch.delete()
        # Current nationality + attribution may depend on the deleted entry
        # — re-derive both from the remaining timeline. When the deleted
        # change was the only one and it set the current nationality, undo
        # it (back to the change's from-country).
        from .models import restamp_result_nationalities, sync_nationality_from_timeline
        if not sync_nationality_from_timeline(swimmer):
            if (not swimmer.nationality_changes.exists()
                    and ch.from_country_id
                    and swimmer.nationality_id == ch.to_country_id):
                swimmer.nationality_id = ch.from_country_id
                swimmer.save(update_fields=['nationality'])
        restamp_result_nationalities(swimmer)
        # Recompute medals for affected championships
        from championships.models import Result as _R, Championship as _C
        from medals.utils import recompute_medals
        for cid in set(_R.objects.filter(swimmer=swimmer).values_list('championship_id', flat=True)):
            recompute_medals(_C.objects.get(id=cid))
        return Response(status=204)

    @action(detail=True, methods=['get'])
    def rankings(self, request, pk=None):
        """Return the swimmer's ranking per event across national/GCC/Arab scopes.

        Each scope carries an OPEN rank plus an age-group rank (e.g. U17,
        derived from the swimmer's birth year: peers born the same year or
        later).
        """
        from datetime import date
        from django.db.models import Min, Q
        from championships.models import Result
        from importer.parsers.base import format_centiseconds

        swimmer = self.get_object()
        if not swimmer.nationality_id:
            return Response([])

        birth_year = (swimmer.date_of_birth.year if swimmer.date_of_birth
                      else swimmer.birth_year)
        age_label = None
        age_q = None
        if birth_year:
            # Calendar-year age (this year minus birth year), the site-wide
            # age basis — matches the rankings page, which filters
            # age_at_competition <= the U-number, and _age_on above.
            age_num = date.today().year - birth_year
            # Age-group rankings are a youth feature: swimmers up to U18 get
            # their age-band rank next to Open in every scope; older swimmers
            # rank in Open only (no meaningless "U22" cards).
            if age_num <= 18:
                age_label = f'U{age_num}'
                age_q = (Q(swimmer__date_of_birth__year__gte=birth_year) |
                         Q(swimmer__date_of_birth__isnull=True, swimmer__birth_year__gte=birth_year))

        nat = swimmer.nationality
        # Determine which scopes apply
        scopes = {'national': {'swimmer__nationality_id': nat.id}}
        if nat.region in ('GCC', 'ARAB'):
            scopes['arab'] = {'swimmer__nationality__region__in': ['ARAB', 'GCC']}
        if nat.region == 'GCC':
            scopes['gcc'] = {'swimmer__nationality__region': 'GCC'}

        # Best time per event+pool for this swimmer (individual, non-HC)
        swimmer_bests = (
            Result.objects.filter(
                swimmer=swimmer,
                swimmer__is_relay_team=False,
                is_hc=False,
                time_centiseconds__gt=0,
            )
            .values('event_id', 'championship__pool')
            .annotate(best=Min('time_centiseconds'))
        )

        gender = swimmer.sex  # rank within same gender
        swimmer_bests = list(swimmer_bests)

        # Records typed in or imported on the New Records page are swims too
        # (same rule as the rankings page: records.handswims).
        from records.handswims import hand_entered_swims
        own_idx = {(r['event_id'], r['championship__pool'] or ''): r for r in swimmer_bests}
        for h in hand_entered_swims(swimmer_id=swimmer.id):
            if h.record.event.is_relay:
                continue
            row = own_idx.get((h.event_id, h.pool))
            if row is None:
                row = {'event_id': h.event_id, 'championship__pool': h.pool, 'best': h.time_cs}
                swimmer_bests.append(row)
                own_idx[(h.event_id, h.pool)] = row
            elif h.time_cs < row['best']:
                row['best'] = h.time_cs

        # One query for the whole field instead of four per event per scope
        # (a 13-event swimmer used to cost ~150 queries / 2s): every rival's
        # best per event+pool in the widest scope, ranked in memory.
        if 'arab' in scopes:
            field_filter = {'swimmer__nationality__region__in': ['ARAB', 'GCC']}
        else:
            field_filter = {'swimmer__nationality_id': nat.id}
        field = (
            Result.objects.filter(
                event_id__in={r['event_id'] for r in swimmer_bests},
                is_hc=False,
                time_centiseconds__gt=0,
                swimmer__is_relay_team=False,
                swimmer__sex=gender,
                **field_filter,
            )
            .values('event_id', 'championship__pool', 'swimmer_id',
                    'swimmer__nationality_id', 'swimmer__nationality__region',
                    'swimmer__date_of_birth', 'swimmer__birth_year')
            .annotate(pb=Min('time_centiseconds'))
        )
        by_event = {}
        for f in field:
            by_event.setdefault((f['event_id'], f['championship__pool'] or ''), []).append(f)
        # rivals' hand-entered records: each swimmer keeps one entry, their fastest
        for h in hand_entered_swims(event_ids={r['event_id'] for r in swimmer_bests}, gender=gender):
            rs = h.swimmer
            rn = rs.nationality
            if rs.is_relay_team or rn is None:
                continue
            if ('arab' in scopes and rn.region not in ('ARAB', 'GCC')) or \
                    ('arab' not in scopes and rn.id != nat.id):
                continue
            rows = by_event.setdefault((h.event_id, h.pool), [])
            cur = next((f for f in rows if f['swimmer_id'] == rs.id), None)
            if cur is None:
                rows.append({'event_id': h.event_id, 'championship__pool': h.pool,
                             'swimmer_id': rs.id, 'swimmer__nationality_id': rn.id,
                             'swimmer__nationality__region': rn.region,
                             'swimmer__date_of_birth': rs.date_of_birth,
                             'swimmer__birth_year': rs.birth_year, 'pb': h.time_cs})
            elif h.time_cs < cur['pb']:
                cur['pb'] = h.time_cs

        def _in_scope(f, scope_name):
            if scope_name == 'national':
                return f['swimmer__nationality_id'] == nat.id
            if scope_name == 'gcc':
                return f['swimmer__nationality__region'] == 'GCC'
            return True  # arab: the whole field

        def _in_age(f):
            dob = f['swimmer__date_of_birth']
            if dob:
                return dob.year >= birth_year
            return f['swimmer__birth_year'] is not None and f['swimmer__birth_year'] >= birth_year

        def _rank(rows, best):
            return {'rank': sum(1 for f in rows if f['pb'] < best) + 1, 'total': len(rows)}

        data = []
        for row in swimmer_bests:
            eid = row['event_id']
            pool = row['championship__pool'] or ''
            best = row['best']
            rivals = by_event.get((eid, pool), [])

            ranks = {}
            for scope_name in scopes:
                scoped = [f for f in rivals if _in_scope(f, scope_name)]
                ranks[scope_name] = _rank(scoped, best)
                if age_q is not None:
                    age_rank = _rank([f for f in scoped if _in_age(f)], best)
                    age_rank['label'] = age_label
                    ranks[scope_name]['age'] = age_rank

            data.append({
                'event_id': eid,
                'pool': pool,
                'best_time': format_centiseconds(best),
                'best_time_centiseconds': best,
                'rankings': ranks,
            })

        return Response(data)

    @action(detail=True, methods=['get'], url_path='ranking-history')
    def ranking_history(self, request, pk=None):
        """Season-by-season rank in one event: for each year the swimmer
        raced it, their season best and where that season best ranked among
        all same-gender swimmers' season bests (national + arab scopes)."""
        from django.db.models import Min, Count
        from championships.models import Result
        from importer.parsers.base import format_centiseconds

        swimmer = self.get_object()
        if not swimmer.nationality_id:
            return Response({'seasons': []})

        event_id = request.query_params.get('event')
        if event_id and not str(event_id).isdigit():
            event_id = None  # junk falls back to the default event, not a 500
        pool = request.query_params.get('pool') or 'LCM'
        own = Result.objects.filter(
            swimmer=swimmer, swimmer__is_relay_team=False,
            is_hc=False, time_centiseconds__gt=0)
        if not event_id:
            # default: the event they swim most in that pool
            top = (own.filter(championship__pool=pool)
                   .values('event_id').annotate(n=Count('id'))
                   .order_by('-n').first())
            if not top:
                return Response({'seasons': []})
            event_id = top['event_id']

        nat = swimmer.nationality
        scopes = {'national': {'swimmer__nationality_id': nat.id}}
        if nat.region in ('GCC', 'ARAB'):
            scopes['arab'] = {'swimmer__nationality__region__in': ['ARAB', 'GCC']}

        own_by_year = {row['championship__date__year']: row['best'] for row in
                       (own.filter(event_id=event_id, championship__pool=pool)
                        .values('championship__date__year')
                        .annotate(best=Min('time_centiseconds')))}
        # Records typed in or imported on the New Records page are swims too
        # (same rule as the rankings page: records.handswims).
        from records.handswims import hand_entered_swims
        hand = [h for h in hand_entered_swims(event_ids=[int(event_id)], pool=pool, gender=swimmer.sex)
                if not h.swimmer.is_relay_team and h.swimmer.nationality is not None]
        for h in hand:
            if h.swimmer_id == swimmer.id:
                y = h.date.year
                if y not in own_by_year or h.time_cs < own_by_year[y]:
                    own_by_year[y] = h.time_cs

        def _hand_in_scope(h, scope_name):
            n = h.swimmer.nationality
            return n.id == nat.id if scope_name == 'national' else n.region in ('ARAB', 'GCC')

        seasons = []
        for year in sorted(y for y in own_by_year if y):
            best = own_by_year[year]
            entry = {'year': year, 'time': format_centiseconds(best),
                     'time_centiseconds': best}
            for scope_name, scope_filter in scopes.items():
                field = dict(Result.objects.filter(
                    event_id=event_id, championship__pool=pool,
                    championship__date__year=year,
                    is_hc=False, time_centiseconds__gt=0,
                    swimmer__is_relay_team=False, swimmer__sex=swimmer.sex,
                    **scope_filter)
                    .values('swimmer_id').annotate(sb=Min('time_centiseconds'))
                    .values_list('swimmer_id', 'sb'))
                for h in hand:
                    if h.date.year == year and _hand_in_scope(h, scope_name):
                        if h.swimmer_id not in field or h.time_cs < field[h.swimmer_id]:
                            field[h.swimmer_id] = h.time_cs
                better = sum(1 for sb in field.values() if sb < best)
                entry[scope_name] = {'rank': better + 1, 'total': len(field)}
            seasons.append(entry)

        return Response({'event_id': int(event_id), 'pool': pool,
                         'seasons': seasons})

    @action(detail=True, methods=['post'])
    def upload_photo(self, request, pk=None):
        swimmer = self.get_object()
        from core.permissions import user_can_set_swimmer_photo
        if not user_can_set_swimmer_photo(request.user, swimmer):
            return Response({'error': 'You can only add photos for your own swimmers.'}, status=403)
        photo = request.FILES.get('photo')
        from core.uploads import validate_image
        err = validate_image(photo)
        if err:
            return Response({'error': err}, status=400)
        swimmer.photo = photo
        swimmer.save()
        return Response({'photo': swimmer.photo.url})

    @action(detail=True, methods=['delete'], url_path='delete-photo')
    def delete_photo(self, request, pk=None):
        swimmer = self.get_object()
        if swimmer.photo:
            swimmer.photo.delete(save=False)
            swimmer.photo = None
            swimmer.save(update_fields=['photo'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class NameMatchCountriesView(APIView):
    """GET /api/v1/swimmers/name-match/countries/
    Countries that have at least one Arabic-named swimmer to reconcile,
    with that pending count."""
    def get_permissions(self):
        from core.permissions import IsAdmin
        return [IsAdmin()]

    def get(self, request):
        from .name_match import is_arabic
        from core.models import Country
        counts = {}
        rows = (Swimmer.objects
                .filter(is_relay_team=False, nationality__isnull=False)
                .values_list('nationality_id', 'name'))
        for cid, name in rows:
            if is_arabic(name):
                counts[cid] = counts.get(cid, 0) + 1
        if not counts:
            return Response([])
        countries = {c.id: c for c in Country.objects.filter(id__in=counts)}
        data = [{
            'id': cid,
            'name': countries[cid].name if cid in countries else str(cid),
            'code': getattr(countries.get(cid), 'code', '') or '',
            'arabic_count': n,
        } for cid, n in counts.items() if cid in countries]
        data.sort(key=lambda d: -d['arabic_count'])
        return Response(data)


class NameMatchListView(APIView):
    """GET /api/v1/swimmers/name-match/?country=<id>&page=<n>&q=<text>
    Arabic-named swimmers for a country, each with ranked English candidates."""
    PAGE_SIZE = 25

    def get_permissions(self):
        from core.permissions import IsAdmin
        return [IsAdmin()]

    def get(self, request):
        from .name_match import is_arabic, candidates_for
        country_id = request.query_params.get('country')
        if not country_id:
            return Response({'error': 'country required'}, status=400)
        q = (request.query_params.get('q') or '').strip()
        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (TypeError, ValueError):
            page = 1

        qs = (Swimmer.objects
              .filter(nationality_id=country_id, is_relay_team=False)
              .order_by('name'))
        if q:
            qs = qs.filter(name__icontains=q)
        arabic = [s for s in qs.only('id', 'name', 'sex', 'club',
                                     'birth_year', 'date_of_birth')
                  if is_arabic(s.name)]
        total = len(arabic)
        start = (page - 1) * self.PAGE_SIZE
        chunk = arabic[start:start + self.PAGE_SIZE]

        items = []
        for s in chunk:
            items.append({
                'id': s.id,
                'name': s.name,
                'sex': s.sex,
                'club': s.club,
                'birth_year': s.birth_year,
                'date_of_birth': s.date_of_birth.isoformat() if s.date_of_birth else None,
                'result_count': s.results.count(),
                'candidates': candidates_for(s, int(country_id)),
            })
        return Response({
            'results': items,
            'page': page,
            'page_size': self.PAGE_SIZE,
            'total': total,
            'has_next': start + self.PAGE_SIZE < total,
        })


class NameMatchApplyView(APIView):
    """POST /api/v1/swimmers/name-match/apply/
    Body either:
      { arabic_id, english_id }  -> merge Arabic profile into the English one
      { arabic_id, new_name }    -> rename the Arabic profile to a new English name
    """
    def get_permissions(self):
        from core.permissions import IsAdmin
        return [IsAdmin()]

    def post(self, request):
        from django.db import transaction
        arabic_id = request.data.get('arabic_id')
        english_id = request.data.get('english_id')
        new_name = (request.data.get('new_name') or '').strip()
        if not arabic_id:
            return Response({'error': 'arabic_id required'}, status=400)
        try:
            arabic = Swimmer.objects.get(id=arabic_id)
        except Swimmer.DoesNotExist:
            return Response({'error': 'Arabic swimmer not found'}, status=404)

        if english_id:
            try:
                english = Swimmer.objects.get(id=english_id)
            except Swimmer.DoesNotExist:
                return Response({'error': 'English swimmer not found'}, status=404)
            if english.id == arabic.id:
                return Response({'error': 'Cannot merge a swimmer into themselves'}, status=400)
            from importer.matcher import merge_swimmers
            try:
                with transaction.atomic():
                    # Keep the English profile (its name is the display name).
                    merge_swimmers(english, arabic)
                    # A reconciliation is a manual act — flag the survivor so a
                    # re-import never resurrects the Arabic/English split.
                    if not english.manually_edited:
                        english.manually_edited = True
                        english.save(update_fields=['manually_edited'])
                    # merge_swimmers re-points results/medals onto the keeper
                    # but leaves the denormalised medal tallies untouched (dups
                    # dropped, holders can shift). Rebuild medals for every meet
                    # the kept profile now appears in so standings stay correct.
                    from championships.models import Result, Championship
                    from medals.utils import recompute_medals
                    for cid in set(Result.objects.filter(swimmer=english)
                                   .values_list('championship_id', flat=True)):
                        recompute_medals(Championship.objects.get(id=cid))
            except Exception as e:  # noqa: BLE001
                return Response({'error': f'Merge failed: {e}'}, status=400)
            return Response({'message': f'Merged into "{english.name}"',
                             'swimmer_id': english.id, 'action': 'merged'})

        if new_name:
            from .name_match import is_arabic as _is_ar
            if _is_ar(new_name):
                return Response({'error': 'New name must be in English (no Arabic letters)'}, status=400)
            # Build the English profile IN PLACE on the Arabic record so all of
            # its results/medals/records stay attached. Fill in whatever extra
            # info the admin provided.
            old_nationality_id = arabic.nationality_id
            arabic.name = new_name

            sex = request.data.get('sex')
            if sex in ('M', 'F'):
                arabic.sex = sex

            dob = (request.data.get('date_of_birth') or '').strip()
            if dob:
                from datetime import date as _date
                try:
                    arabic.date_of_birth = _date.fromisoformat(dob)
                    arabic.birth_year = arabic.date_of_birth.year
                except ValueError:
                    return Response({'error': 'date_of_birth must be YYYY-MM-DD'}, status=400)

            # A full date of birth is authoritative for the year — only accept a
            # standalone birth_year when no DOB was supplied, so the two never
            # silently disagree.
            by = (str(request.data.get('birth_year') or '')).strip()
            if by and not dob:
                try:
                    arabic.birth_year = int(by)
                except ValueError:
                    return Response({'error': 'birth_year must be a number'}, status=400)

            nat = request.data.get('nationality')
            if nat:
                arabic.nationality_id = int(nat)

            if 'club' in request.data:
                arabic.club = (request.data.get('club') or '').strip()

            photo = request.FILES.get('photo')
            if photo:
                from core.uploads import validate_image
                err = validate_image(photo)
                if err:
                    return Response({'error': err}, status=400)
                arabic.photo = photo

            arabic.manually_edited = True
            arabic.save()

            # If the nationality changed, restamp this swimmer's results/medals/
            # records and recompute the affected meets' medals.
            if arabic.nationality_id != old_nationality_id:
                from championships.models import Result, Championship
                from medals.models import Medal
                from records.models import Record
                from medals.utils import recompute_medals
                # STRICT manual-wins: skip manually edited results, hand-entered
                # medals (result__isnull) and hand-entered (MANUAL/IMPORT) records.
                Result.objects.filter(swimmer=arabic, nationality_id=old_nationality_id,
                                      manually_edited=False) \
                    .update(nationality_id=arabic.nationality_id)
                Medal.objects.filter(swimmer=arabic, nationality_id=old_nationality_id,
                                     result__isnull=False) \
                    .update(nationality_id=arabic.nationality_id)
                Record.objects.filter(swimmer=arabic, country_id=old_nationality_id,
                                      source='AUTO') \
                    .update(country_id=arabic.nationality_id)
                for cid in set(Result.objects.filter(swimmer=arabic)
                               .values_list('championship_id', flat=True)):
                    recompute_medals(Championship.objects.get(id=cid))

            return Response({'message': f'Created profile "{new_name}"',
                             'swimmer_id': arabic.id,
                             'photo': arabic.photo.url if arabic.photo else None,
                             'action': 'created'})

        return Response({'error': 'Provide english_id or new_name'}, status=400)
