from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.pagination import PageNumberPagination
from .models import ClassificationCategory, Classification, SubClassification, Championship, ProgramItem, Result, LiveSession
from .serializers import (
    ClassificationCategorySerializer, ClassificationSerializer, SubClassificationSerializer,
    ChampionshipListSerializer, ChampionshipDetailSerializer,
    ProgramItemSerializer, ResultSerializer, ResultCreateSerializer, LiveSessionSerializer
)


_ARAB_REGIONS = ('ARAB', 'GCC')


def _wants_arab(request):
    """The in-meet 'Arab only' toggle: ?arab=1 restricts every meet surface to
    swimmers of an Arab/GCC nationality (host meets often include foreign guests)."""
    return str(request.query_params.get('arab') or '').lower() in ('1', 'true', 'yes')


def _arab_result_q():
    """Result rows whose effective nationality (the per-result override if set,
    otherwise the swimmer's) is Arab/GCC."""
    from django.db.models import Q
    return (
        Q(nationality__region__in=_ARAB_REGIONS)
        | (Q(nationality__isnull=True) & Q(swimmer__nationality__region__in=_ARAB_REGIONS))
    )


def _site_today():
    """Today on the site clock — the earliest timezone on Earth (UTC+14) — so
    'today' / live is the same for every visitor and a meet day turns current
    as soon as it is that date anywhere on Earth."""
    from datetime import datetime, timezone as _tz, timedelta as _td
    return (datetime.now(_tz.utc) + _td(hours=14)).date()


class ClassificationCategoryViewSet(viewsets.ModelViewSet):
    queryset = ClassificationCategory.objects.all()
    serializer_class = ClassificationCategorySerializer
    pagination_class = None


class ClassificationViewSet(viewsets.ModelViewSet):
    queryset = Classification.objects.all()
    serializer_class = ClassificationSerializer
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        category = self.request.query_params.get('category')
        if category:
            qs = qs.filter(category_id=category)
        return qs


class SubClassificationViewSet(viewsets.ModelViewSet):
    queryset = SubClassification.objects.all()
    serializer_class = SubClassificationSerializer
    pagination_class = None

    def get_queryset(self):
        qs = super().get_queryset()
        classification = self.request.query_params.get('classification')
        if classification:
            qs = qs.filter(classification_id=classification)
        return qs


class ChampionshipPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = 'page_size'
    # Capped to blunt bulk scraping. Frontend's largest legit request is 1000
    # (meet pickers / medal tables); 10000 only served scrapers.
    max_page_size = 1000


class ChampionshipViewSet(viewsets.ModelViewSet):
    queryset = Championship.objects.select_related('country', 'classification', 'sub_classification', 'zone')
    pagination_class = ChampionshipPagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name']
    ordering_fields = ['date', 'name']
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_serializer_class(self):
        if self.action == 'list':
            return ChampionshipListSerializer
        return ChampionshipDetailSerializer

    @action(detail=True, methods=['get', 'put'])
    def program(self, request, pk=None):
        """Day-by-day meet program.

        GET (public): {'days': [{day, date, items: [...]}]} — one entry per
        meet day (Day 1 = start date), even when a day has no events yet.
        PUT (admin): replaces the whole program with
        {'items': [{day, event, gender, order}]}."""
        from datetime import timedelta
        champ = self.get_object()
        if request.method == 'PUT':
            ser = ProgramItemSerializer(data=request.data.get('items', []), many=True)
            ser.is_valid(raise_exception=True)
            ProgramItem.objects.filter(championship=champ).delete()
            seen = set()
            rows = []
            for row in ser.validated_data:
                key = (row['day'], row['event'].id, row.get('gender', 'X'),
                       row.get('session', ''), row.get('time_of_day', ''),
                       row.get('age_category', ''))
                if key in seen:
                    continue
                seen.add(key)
                rows.append(ProgramItem(championship=champ, **row))
            ProgramItem.objects.bulk_create(rows)
        by_day = {}
        for item in ProgramItem.objects.filter(championship=champ).select_related('event'):
            by_day.setdefault(item.day, []).append(item)
        n_days = 1
        if champ.end_date and champ.end_date >= champ.date:
            n_days = min((champ.end_date - champ.date).days + 1, 30)
        n_days = max(n_days, max(by_day, default=1))
        # Only include days from the first day with events to the last —
        # skip leading/trailing empty days (e.g. meet date set too early).
        first_day = min(by_day, default=1)
        last_day = max(by_day, default=n_days)
        days = [{
            'day': d,
            'date': str(champ.date + timedelta(days=d - 1)),
            'items': ProgramItemSerializer(by_day.get(d, []), many=True).data,
        } for d in range(first_day, max(last_day, n_days) + 1)]
        return Response({'days': days})

    @action(detail=True, methods=['post'], url_path='upload-bulletin')
    def upload_bulletin(self, request, pk=None):
        """Upload a meet bulletin/program PDF — auto-extract event schedule."""
        import tempfile, os
        from importer.bulletin import parse_bulletin
        from core.models import Event
        from .models import ProgramItem
        from importer.parsers.base import normalize_event_name, normalize_stroke, extract_distance

        champ = self.get_object()
        f = request.FILES.get('file')
        if not f:
            return Response({'error': 'No file provided'}, status=400)

        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tmp:
            for chunk in f.chunks():
                tmp.write(chunk)
            tmp_path = tmp.name

        try:
            items = parse_bulletin(tmp_path, champ.date)
        finally:
            os.unlink(tmp_path)

        created = 0
        matched = 0
        days_used = set()
        try:
            target_day = int(request.data.get('day') or 0)
        except (TypeError, ValueError):
            target_day = 0
        for item in items:
            dist_text = item['distance'].replace(' ', '')
            is_relay = 'x' in dist_text.lower()
            try:
                if is_relay:
                    parts = dist_text.lower().split('x')
                    distance = int(parts[0]) * int(parts[1])
                else:
                    distance = int(dist_text)
            except (ValueError, IndexError):
                continue

            stroke = normalize_stroke(item['stroke'])
            event_name = normalize_event_name(distance, stroke, is_relay)
            event = Event.objects.filter(name__iexact=event_name).first()
            if not event:
                continue

            gender = item['gender'] or 'M'
            session = item['session'] or ''
            time_of_day = item.get('time_of_day') or ''
            day = item['day']
            # a file that does not say which day its events are on goes onto
            # the day the admin had open in the editor
            if item.get('day_unknown') and target_day:
                day = target_day
            if day < 1 or day > 30:
                continue
            days_used.add(day)

            _, was_created = ProgramItem.objects.get_or_create(
                championship=champ, day=day, event=event,
                gender=gender, session=session, time_of_day=time_of_day,
                # HY-TEK programs state the age category of every event
                age_category=(item.get('age_category') or '')[:40],
                defaults={'order': item.get('order') or 0},
            )
            if was_created:
                created += 1
            matched += 1

        return Response({
            'status': 'ok',
            'items_detected': len(items),
            # lines whose event is one the site knows (the rest are skipped)
            'items_matched': matched,
            'program_items_created': created,
            'days': sorted(days_used),
        })

    @action(detail=True, methods=['get'], url_path='live')
    def live(self, request, pk=None):
        """Live panel data: one tile per meet day with its uploaded sessions."""
        from datetime import date as _date, timedelta
        champ = self.get_object()
        n_days = 1
        if champ.end_date and champ.end_date >= champ.date:
            n_days = min((champ.end_date - champ.date).days + 1, 30)
        sessions = LiveSession.objects.filter(championship=champ)
        by_day = {}
        for s in sessions:
            by_day.setdefault(s.day, []).append(s)
        n_days = max(n_days, max(by_day, default=1))
        today = _site_today()
        days = [{
            'day': d,
            'date': str(champ.date + timedelta(days=d - 1)),
            'is_today': champ.date + timedelta(days=d - 1) == today,
            'sessions': LiveSessionSerializer(by_day.get(d, []), many=True).data,
        } for d in range(1, n_days + 1)]
        return Response({
            'is_live': champ.is_live,
            'days': days,
            'total_results': champ.results.count(),
            **self._live_board(champ),
        })

    @staticmethod
    def _live_board(champ):
        """What the Live page needs to mark each program line and show the
        podiums, in one light query each (the page polls this every minute):

        status  — one row per event / gender / age category / round that
                  has results: {event, gender, category, round, count, last}
                  (round is HEATS, SEMIS or FINALS; `last` is the newest
                  result id, so the page can tell what came in most recently)
        podiums — the medals of every decided race, same key, each with its
                  medallists in podium order
        totals  — podiums decided and nations on the medal table
        """
        from django.db.models import Count, Max
        from medals.models import Medal

        def round_key(rt):
            if rt in ('Prelims', 'Heats'):
                return 'HEATS'
            if rt in ('Semifinals', 'Semis', 'Swim-off'):
                return 'SEMIS'
            return 'FINALS'

        def gender_key(event_name, sex):
            # mixed relays carry one placeholder swimmer of either sex
            return 'X' if 'mixed' in (event_name or '').lower() else sex

        merged = {}
        rows = (champ.results
                .values('event_id', 'event__name', 'swimmer__sex', 'category', 'round_type')
                .annotate(n=Count('id'), last=Max('id')))
        for r in rows:
            key = (r['event_id'], gender_key(r['event__name'], r['swimmer__sex']),
                   r['category'] or '', round_key(r['round_type']))
            cur = merged.get(key)
            if cur:
                cur['count'] += r['n']
                cur['last'] = max(cur['last'], r['last'])
            else:
                merged[key] = {'event': key[0], 'gender': key[1], 'category': key[2],
                               'round': key[3], 'count': r['n'], 'last': r['last']}

        groups = {}
        club_meet = bool(champ.classification_id) and champ.classification.name in ('National', 'Other', 'University', 'School')
        medals = (Medal.objects
                  .filter(championship=champ, result__isnull=False, scope='CATEGORY')
                  .select_related('result', 'result__swimmer', 'swimmer', 'event', 'nationality'))
        order = {'GOLD': 0, 'SILVER': 1, 'BRONZE': 2}
        for m in medals:
            res = m.result
            # a relay podium is one row (the team), not one per athlete
            if res.swimmer.is_relay_team and not m.swimmer.is_relay_team:
                continue
            key = (m.event_id, gender_key(m.event.name, res.swimmer.sex),
                   res.category or '', res.round_type or '')
            g = groups.get(key)
            if not g:
                g = groups[key] = {
                    'event': m.event_id, 'event_name': m.event.name, 'gender': key[1],
                    'category': key[2], 'round_type': key[3], 'round': round_key(key[3]),
                    'is_relay': bool(m.event.is_relay), 'last': 0, 'medals': []}
            g['last'] = max(g['last'], res.id)
            nat = m.nationality
            g['medals'].append({
                'type': m.medal_type,
                'swimmer_id': None if m.swimmer.is_relay_team else m.swimmer_id,
                # a relay team is a nation at a meet between nations, a club at
                # a national or club meet (its own name, never the country's)
                'name': (nat.name if nat and m.swimmer.is_relay_team and not club_meet else m.swimmer.name),
                'code': nat.code if nat else None,
                'time': res.formatted_time,
                'cs': res.time_centiseconds or 0,
            })
        podiums = list(groups.values())
        for g in podiums:
            g['medals'].sort(key=lambda x: (order.get(x['type'], 3), x['cs'], x['name']))
        podiums.sort(key=lambda g: -g['last'])
        nations = {x['code'] for g in podiums for x in g['medals'] if x['code']}
        return {
            'status': list(merged.values()),
            'podiums': podiums,
            'podiums_decided': len(podiums),
            'medal_nations': len(nations),
        }

    @action(detail=True, methods=['post'], url_path='finish-live')
    def finish_live(self, request, pk=None):
        """Admin button: the meet is over — finalize it as a normal
        championship (medals recomputed, LIVE badge dropped)."""
        champ = self.get_object()
        champ.is_live = False
        champ.live_closed = True
        if champ.is_calendar_only:
            champ.is_calendar_only = False
            champ.is_published = True
        champ.save(update_fields=['is_live', 'live_closed', 'is_calendar_only', 'is_published'])
        from medals.utils import recompute_medals
        medal_count = recompute_medals(champ)
        # Check records for all results in this meet
        from records.auto import check_and_update_records
        for r in champ.results.select_related('swimmer', 'swimmer__nationality', 'nationality', 'event', 'championship'):
            check_and_update_records(r)
        return Response({'status': 'finished', 'results': champ.results.count(), 'medals': medal_count})

    @action(detail=True, methods=['post'], url_path='apply-tc')
    def apply_tc(self, request, pk=None):
        """Admin button for Tunisian National meets: enable TC (toutes
        catégories) rules — no B-final medals, open podium across all
        age categories (fastest 3 overall per event). Relays unaffected."""
        champ = self.get_object()
        changed = []
        if not champ.has_open_podium:
            champ.has_open_podium = True
            changed.append('has_open_podium')
        if not champ.b_final_no_medals:
            champ.b_final_no_medals = True
            changed.append('b_final_no_medals')
        if changed:
            champ.save(update_fields=changed)
        from championships.categories import infer_blank_categories
        inferred = infer_blank_categories(champ)
        from medals.utils import recompute_medals
        medal_count = recompute_medals(champ)
        return Response({
            'status': 'applied',
            'categories_inferred': inferred,
            'medals_awarded': medal_count,
        })

    @action(detail=False, methods=['get'], url_path='live-now')
    def live_now(self, request):
        """Public: meets currently happening (by date range or is_live flag)."""
        from django.db.models import Count, Q, F
        from datetime import date as _date
        today = _site_today()
        qs = self.get_queryset().filter(
            Q(is_live=True) | Q(live_closed=False) & (Q(date__lte=today, end_date__gte=today) | Q(date=today, end_date__isnull=True)),
        ).filter(
            # Calendar-only meets are inherently public (they appear on the
            # calendar with live-results links), so they count as "live now"
            # even before they carry the published flag. Genuinely unpublished
            # manual-entry meets (swimmer-data-only) stay hidden.
            Q(is_published=True) | Q(is_calendar_only=True),
        ).annotate(
            results_count_annotated=Count('results'),
            swimmers_count_annotated=Count(
                'results__swimmer',
                filter=Q(results__swimmer__is_relay_team=False),
                distinct=True))
        return Response(ChampionshipListSerializer(qs, many=True).data)

    def perform_update(self, serializer):
        from core.audit import snapshot, log_update
        old_snapshot = None
        old_flags = None
        if serializer.instance is not None:
            from .models import Championship as _Champ
            old_snapshot = snapshot(_Champ.objects.get(pk=serializer.instance.pk))
            old_flags = (serializer.instance.has_double_podium,
                         serializer.instance.has_open_podium,
                         serializer.instance.b_final_no_medals,
                         serializer.instance.heats_category_medals)
        # category_gender_map arrives as a JSON string from FormData
        import json
        cgm = self.request.data.get('category_gender_map')
        if isinstance(cgm, str):
            try:
                serializer.validated_data['category_gender_map'] = json.loads(cgm)
            except (json.JSONDecodeError, ValueError):
                pass
        championship = serializer.save()
        from teams.utils import apply_subclassification_country
        apply_subclassification_country(championship)
        # Podium rules changed → medals must be re-awarded
        new_flags = (championship.has_double_podium, championship.has_open_podium,
                     championship.b_final_no_medals, championship.heats_category_medals)
        if old_flags is not None and old_flags != new_flags:
            from medals.utils import recompute_medals
            recompute_medals(championship)
        if old_snapshot is not None:
            championship.refresh_from_db()
            log_update(championship, old_snapshot, snapshot(championship), self.request.user)

    def get_queryset(self):
        qs = super().get_queryset()
        from core.permissions import is_admin
        admin = is_admin(self.request.user)
        # Hidden (unpublished) meets must never reach non-admins on ANY action.
        # Detail routes (results / all-results / stats / live / compare) used to
        # bypass the list-only filter below and leaked hidden meets by guessing
        # the integer id.
        if not admin:
            qs = qs.filter(is_published=True)
        # List-only filters. They must NOT apply to detail actions: e.g.
        # country-swimmers is called with ?country=<nationality>, and
        # filtering the base queryset by host country would 404 get_object.
        if self.action != 'list':
            return qs
        from django.db.models import Count, Q
        # Calendar-only meets (added from the calendar, no results yet)
        # stay out of the meets list unless explicitly requested.
        if not self.request.query_params.get('include_calendar_only'):
            qs = qs.filter(is_calendar_only=False)
        # The Calendar page is independent of the imported-meets pool: with
        # ?calendar_linked=1 only meets manually added on the calendar (those
        # with a linked calendar event) are returned. Subquery, not a reverse
        # join, so the Count annotations below aren't inflated.
        if self.request.query_params.get('calendar_linked'):
            from calendar_app.models import CalendarEvent
            qs = qs.filter(pk__in=CalendarEvent.objects.exclude(championship=None).values('championship'))
        # Unpublished meets stay off the championships list and calendar;
        # admin tools (manual entry search) pass include_unpublished=1. The flag
        # is honoured for admins only — a non-admin is already published-filtered
        # above, so they can never use it to reveal hidden meets.
        if not (admin and self.request.query_params.get('include_unpublished')):
            qs = qs.filter(is_published=True)
        qs = qs.annotate(
            results_count_annotated=Count('results'),
            swimmers_count_annotated=Count(
                'results__swimmer',
                filter=Q(results__swimmer__is_relay_team=False),
                distinct=True,
            ),
        )
        def _int(name):
            raw = self.request.query_params.get(name)
            try:
                return int(raw) if raw else None
            except (TypeError, ValueError):
                return None  # ignore malformed numeric params instead of 500ing

        pool = self.request.query_params.get('pool')
        country = _int('country')
        year = _int('year')
        classification = _int('classification')
        sub_classification = _int('sub_classification')
        if pool:
            qs = qs.filter(pool=pool)
        if country:
            qs = qs.filter(country_id=country)
        if year:
            qs = qs.filter(date__year=year)
        if classification:
            qs = qs.filter(classification_id=classification)
        if sub_classification:
            qs = qs.filter(sub_classification_id=sub_classification)
        if self.request.query_params.get('upcoming'):
            from datetime import date as _date
            qs = qs.filter(date__gte=_site_today())
        # annotate() adds GROUP BY, which makes Django drop Meta.ordering —
        # restore newest-first explicitly so unpaginated/default calls stay stable
        return qs.order_by('-date')

    def destroy(self, request, *args, **kwargs):
        championship = self.get_object()
        # Get swimmers who have results ONLY in this championship
        from swimmers.models import Swimmer
        from django.db.models import Count, Q
        swimmer_ids = list(
            championship.results.values_list('swimmer_id', flat=True).distinct()
        )
        # Delete the championship (cascades to results, medals, calendar_events, imports)
        response = super().destroy(request, *args, **kwargs)
        # Clean up orphan swimmers — but only truly orphaned rows: no
        # results in any other championship AND no medals, records or
        # hall-of-fame entries pointing at them.
        if swimmer_ids:
            orphans = Swimmer.objects.filter(
                id__in=swimmer_ids,
                results__isnull=True,
                medals__isnull=True,
                records__isnull=True,
                hall_of_fame_entries__isnull=True,
            )
            orphans.delete()
        from teams.utils import cleanup_orphan_teams
        cleanup_orphan_teams()
        return response

    @action(detail=True, methods=['get', 'post'], url_path='documents')
    def documents(self, request, pk=None):
        """Start lists and reports for the live hub. GET is public;
        POST (admin) uploads a new document (file, kind, title, day?)."""
        from .models import MeetDocument
        from .serializers import MeetDocumentSerializer
        championship = self.get_object()
        if request.method == 'GET':
            docs = championship.documents.all()
            kind = request.query_params.get('kind')
            if kind:
                docs = docs.filter(kind=kind.upper())
            return Response(MeetDocumentSerializer(docs, many=True, context={'request': request}).data)
        f = request.FILES.get('file')
        from core.uploads import validate_pdf
        err = validate_pdf(f)
        if err:
            return Response({'error': err}, status=400)
        kind = (request.data.get('kind') or '').upper()
        if kind not in ('STARTLIST', 'REPORT'):
            return Response({'error': 'kind must be STARTLIST or REPORT'}, status=400)
        title = (request.data.get('title') or '').strip() or f.name
        day = request.data.get('day') or None
        doc = MeetDocument.objects.create(
            championship=championship, kind=kind, title=title, file=f,
            day=int(day) if day else None,
        )
        return Response(MeetDocumentSerializer(doc, context={'request': request}).data, status=201)

    @action(detail=True, methods=['delete'], url_path='documents/(?P<doc_id>[0-9]+)')
    def delete_document(self, request, pk=None, doc_id=None):
        from .models import MeetDocument
        championship = self.get_object()
        deleted, _ = MeetDocument.objects.filter(championship=championship, id=doc_id).delete()
        if not deleted:
            return Response({'error': 'Document not found'}, status=404)
        return Response(status=204)

    @action(detail=True, methods=['post'], url_path='upload-pdf')
    def upload_pdf(self, request, pk=None):
        championship = self.get_object()
        pdf_file = request.FILES.get('pdf_file')
        from core.uploads import validate_pdf
        err = validate_pdf(pdf_file)
        if err:
            return Response({'error': err}, status=400)
        championship.pdf_file = pdf_file
        championship.save()
        return Response({'message': 'PDF uploaded successfully'})

    @action(detail=True, methods=['get', 'post'])
    def results(self, request, pk=None):
        championship = self.get_object()
        if request.method == 'GET':
            from django.db.models import Q
            event_id = request.query_params.get('event')
            gender = request.query_params.get('gender')
            show_all_rounds = request.query_params.get('all_rounds')
            round_type_filter = request.query_params.get('round_type')
            results = championship.results.select_related('swimmer', 'swimmer__nationality', 'nationality', 'event')
            # NB: do NOT drop non-Arab rows for the "Arab only" toggle here —
            # the results table computes each swimmer's competition place from
            # the full field, so the frontend hides foreign rows client-side to
            # keep Arab swimmers' real placings (4th stays 4th, not renumbered).
            if event_id:
                results = results.filter(event_id=event_id)
            if gender:
                # Mixed relays have both M and F placeholder swimmers;
                # don't filter by sex when the caller requests 'X' (Mixed).
                if gender != 'X':
                    results = results.filter(swimmer__sex=gender)
            # Explicit round_type filter (e.g. "Prelims" for heats view)
            if round_type_filter:
                if round_type_filter.lower() in ('heats', 'prelims'):
                    results = results.filter(round_type__in=['Heats', 'Prelims'])
                else:
                    results = results.filter(round_type=round_type_filter)
            # By default, show only the best round per swimmer per event.
            # This is decided PER AGE CATEGORY: different categories in the same
            # event can have different round structures (e.g. older groups swim
            # prelims+finals while younger groups swim timed finals only), so a
            # blanket event-wide filter would wipe out whole categories.
            elif not show_all_rounds and event_id:
                rounds = set(results.values_list('round_type', flat=True))
                if 'Finals' in rounds and len(rounds) > 1:
                    # Keep each category's Finals; categories that have no
                    # Finals round keep all their rows (so they don't vanish).
                    cats_with_finals = set(
                        results.filter(round_type='Finals')
                        .values_list('category', flat=True).distinct())
                    results = results.filter(
                        Q(round_type='Finals') | ~Q(category__in=cats_with_finals))
                elif 'Prelims' in rounds and '' in rounds and len(rounds) > 1:
                    # Drop prelims only for categories that also have an
                    # unlabeled (timed-final) row; prelims-only categories stay.
                    cats_blank = set(
                        results.filter(round_type='')
                        .values_list('category', flat=True).distinct())
                    results = results.exclude(
                        Q(round_type='Prelims') & Q(category__in=cats_blank))
            # Order by id so the frontend receives rows in import/file order;
            # category tab ordering derives from first-seen id per category.
            serializer = ResultSerializer(results.order_by('id'), many=True)
            return Response(serializer.data)
        else:
            data = request.data.copy()
            data['championship'] = championship.id
            serializer = ResultCreateSerializer(data=data)
            serializer.is_valid(raise_exception=True)
            # Manual single-result entries never receive automatic medals —
            # only the medal explicitly assigned in the form (if any).
            result = serializer.save(championship=championship, is_manual=True, manually_edited=True)
            if championship.is_calendar_only:
                championship.is_calendar_only = False
                championship.is_published = True
                championship.save(update_fields=['is_calendar_only', 'is_published'])
            # Auto-compute age at competition from the swimmer's stored
            # birth data when the caller didn't supply it
            sw = result.swimmer
            if (result.age_at_competition is None and championship.date
                    and not sw.is_relay_team):
                d = championship.date
                # Calendar-year age (competition year minus birth year), the
                # site-wide basis for age groups — never the birthday-based age.
                if sw.date_of_birth:
                    result.age_at_competition = d.year - sw.date_of_birth.year
                elif sw.birth_year:
                    result.age_at_competition = d.year - sw.birth_year
                if result.age_at_competition is not None:
                    result.save(update_fields=['age_at_competition'])
            # Optional medals for this result. Stored with result=None so
            # they count as manually entered and survive medal recomputes.
            # `medal` is the age-category podium; `open_medal` is the extra
            # open/TC podium — double-podium meets can award both.
            from medals.models import Medal
            for field, scope in (('medal', 'CATEGORY'), ('open_medal', 'OPEN')):
                medal_type = str(request.data.get(field) or '').upper()
                if medal_type in ('GOLD', 'SILVER', 'BRONZE'):
                    Medal.objects.update_or_create(
                        swimmer=result.swimmer,
                        championship=championship,
                        event=result.event,
                        result=None,
                        scope=scope,
                        defaults={'medal_type': medal_type},
                    )
            # Restamp nationality if the swimmer has nationality changes
            if result.swimmer.nationality_changes.exists():
                from swimmers.models import restamp_result_nationalities
                restamp_result_nationalities(result.swimmer)
            # Recompute medals so this result reflects in all tallies
            from medals.utils import recompute_medals
            recompute_medals(championship)
            # Auto-detect records
            from records.auto import check_and_update_records
            check_and_update_records(result)
            return Response(ResultCreateSerializer(result).data, status=201)

    @action(detail=True, methods=['post'], url_path='add-results')
    def add_results(self, request, pk=None):
        """Bulk-add results for one event/round (manual data entry).

        Payload: {event, gender, round_type, category, rows: [
            {name, birth_year, country, team, time}, ...]}
        Age at competition is computed from the swimmer's stored birth data.
        Swimmers are matched with the same rules as the PDF importer
        (exact name + birth year / age band), created when new.
        """
        from datetime import date as _date
        from core.models import Event
        from swimmers.models import Swimmer
        from importer.parsers.base import parse_time_to_centiseconds, ParsedResult
        from importer.matcher import find_matching_swimmer, resolve_country, category_band
        from importer.points import calculate_points

        championship = self.get_object()
        data = request.data
        try:
            event = Event.objects.get(id=int(data.get('event')))
        except (Event.DoesNotExist, TypeError, ValueError):
            return Response({'error': 'Valid event id required'}, status=400)
        gender = data.get('gender', 'M')
        if gender not in ('M', 'F'):
            gender = 'M'
        round_type = data.get('round_type', '') or ''
        category = (data.get('category', '') or '').strip()
        rows = data.get('rows') or []
        if not rows:
            return Response({'error': 'rows required'}, status=400)

        band = category_band(category)
        created = updated = 0
        created_swimmers = matched_swimmers = 0
        errors = []

        for i, row in enumerate(rows):
            from teams.utils import strip_squad_number
            name = (row.get('name') or '').strip()
            if event.is_relay:
                name = strip_squad_number(name)
            time_text = (row.get('time') or '').strip()
            if not name or not time_text:
                errors.append({'row': i + 1, 'reason': 'Name and time are required'})
                continue
            time_cs = parse_time_to_centiseconds(time_text)
            if not time_cs or time_cs <= 0:
                errors.append({'row': i + 1, 'reason': f'Invalid time "{time_text}"'})
                continue
            try:
                birth_year = int(row.get('birth_year') or 0)
            except (TypeError, ValueError):
                birth_year = 0
            team = strip_squad_number(row.get('team') or '')

            if event.is_relay:
                swimmer = Swimmer.objects.filter(
                    name__iexact=name, sex=gender, is_relay_team=True).first()
            else:
                pr = ParsedResult(
                    swimmer_name=name, time_text='', birth_year=birth_year,
                    nationality_code=(row.get('country') or '').strip(),
                )
                swimmer, _conf, _mtype = find_matching_swimmer(
                    pr, category=band, meet_date=championship.date)
            if swimmer:
                matched_swimmers += 1
            else:
                nationality = resolve_country((row.get('country') or '').strip()) \
                    or championship.country
                swimmer = Swimmer.objects.create(
                    name=name,
                    birth_year=birth_year or None,
                    nationality=nationality,
                    sex=gender,
                    club=name if event.is_relay else team,
                    is_relay_team=event.is_relay,
                )
                created_swimmers += 1

            fina = calculate_points(time_cs, event.name, gender, championship.pool)
            # Age at competition, computed automatically from the swimmer's
            # stored birth data (exact DOB when known, else birth year)
            age = None
            if championship.date and not event.is_relay:
                # Calendar-year age (site-wide standard): competition_year minus
                # birth year. Was exact-birthday here but calendar-year in the
                # importer/records, so the same swim landed in different age
                # categories depending on how it was entered.
                dob = getattr(swimmer, 'date_of_birth', None)
                by = (birth_year or getattr(swimmer, 'birth_year', None)
                      or (dob.year if dob else 0))
                if by:
                    age = championship.date.year - by

            existing = Result.objects.filter(
                swimmer=swimmer, championship=championship, event=event,
                round_type=round_type, category=category,
            ).first()
            if existing:
                if time_cs < existing.time_centiseconds:
                    existing.time_centiseconds = time_cs
                    existing.fina_points = fina or existing.fina_points
                    if team:
                        existing.team = team
                    # Admin manual entry: lock it so a later re-import of the
                    # same meet can't overwrite this hand-entered time.
                    existing.manually_edited = True
                    existing.save()
                    updated += 1
                else:
                    errors.append({'row': i + 1,
                                   'reason': f'{name}: already has an equal or better time in this event/round'})
                continue

            rank = None
            try:
                rank = int(row.get('rank') or 0) or None
            except (TypeError, ValueError):
                pass
            new_result = Result.objects.create(
                swimmer=swimmer, championship=championship, event=event,
                round_type=round_type, category=category,
                team=name if event.is_relay else team,
                time_centiseconds=time_cs,
                fina_points=fina or None,
                age_at_competition=age,
                original_rank=rank,
                is_manual=True,
                manually_edited=True,
            )
            created += 1
            # Auto-detect records
            from records.auto import check_and_update_records
            check_and_update_records(new_result)

        if created or updated:
            if championship.is_calendar_only:
                championship.is_calendar_only = False
                championship.is_published = True
                championship.save(update_fields=['is_calendar_only', 'is_published'])
            # Recompute medals so manual entries reflect in medal tallies
            from medals.utils import recompute_medals
            recompute_medals(championship)

        return Response({
            'created': created,
            'updated': updated,
            'created_swimmers': created_swimmers,
            'matched_swimmers': matched_swimmers,
            'errors': errors,
        })

    @action(detail=True, methods=['get'], url_path='club-swimmers')
    def club_swimmers(self, request, pk=None):
        """Swimmers from one club/team at this championship, with their best swim."""
        from django.db.models import Count, Max
        from importer.parsers.base import format_centiseconds
        championship = self.get_object()
        club = request.query_params.get('club')
        if not club:
            return Response({'error': 'club query param required'}, status=400)
        results = championship.results.filter(
            team__iexact=club,
            swimmer__is_relay_team=False,
        ).select_related('swimmer', 'swimmer__nationality', 'nationality', 'event')

        swimmers = {}
        for r in results:
            s = swimmers.setdefault(r.swimmer_id, {
                'swimmer_id': r.swimmer_id,
                'name': r.swimmer.name,
                'sex': r.swimmer.sex,
                'birth_year': r.swimmer.birth_year,
                'photo': r.swimmer.photo.url if r.swimmer.photo else None,
                'nationality_code': (r.nationality or r.swimmer.nationality).code if (r.nationality or r.swimmer.nationality) else '',
                'nationality_flag': (r.nationality or r.swimmer.nationality).flag_url if (r.nationality or r.swimmer.nationality) else '',
                'nationality_name': (r.nationality or r.swimmer.nationality).name if (r.nationality or r.swimmer.nationality) else '',
                'events': set(),
                'results_count': 0,
                'best_fina': 0,
                'best_event': '',
                'best_time': '',
            })
            s['events'].add(r.event_id)
            s['results_count'] += 1
            if (r.fina_points or 0) > s['best_fina']:
                s['best_fina'] = r.fina_points or 0
                s['best_event'] = r.event.name
                s['best_time'] = format_centiseconds(r.time_centiseconds)

        data = sorted(swimmers.values(), key=lambda s: (-s['best_fina'], s['name']))
        for s in data:
            s['events_count'] = len(s.pop('events'))
        return Response(data)

    @action(detail=True, methods=['get'], url_path='country-swimmers')
    def country_swimmers(self, request, pk=None):
        """Swimmers from one country at this championship, with their best swim."""
        from django.db.models import Count, Max
        from importer.parsers.base import format_centiseconds
        championship = self.get_object()
        country_id = request.query_params.get('country')
        if not country_id:
            return Response({'error': 'country query param required'}, status=400)
        results = championship.results.filter(
            nationality_id=country_id,
            event__is_relay=False,  # relay rows use team pseudo-swimmers
        ).select_related('swimmer', 'event')

        swimmers = {}
        for r in results:
            s = swimmers.setdefault(r.swimmer_id, {
                'swimmer_id': r.swimmer_id,
                'name': r.swimmer.name,
                'sex': r.swimmer.sex,
                'birth_year': r.swimmer.birth_year,
                'photo': r.swimmer.photo.url if r.swimmer.photo else None,
                'events': set(),
                'results_count': 0,
                'best_fina': 0,
                'best_event': '',
                'best_time': '',
            })
            s['events'].add(r.event_id)
            s['results_count'] += 1
            if (r.fina_points or 0) > s['best_fina']:
                s['best_fina'] = r.fina_points or 0
                s['best_event'] = r.event.name
                s['best_time'] = format_centiseconds(r.time_centiseconds)

        data = sorted(swimmers.values(), key=lambda s: (-s['best_fina'], s['name']))
        for s in data:
            s['events_count'] = len(s.pop('events'))
        return Response(data)

    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        """Get comprehensive stats for a championship."""
        from django.db.models import Count, Min, Q
        championship = self.get_object()
        results = championship.results.select_related('swimmer', 'swimmer__nationality', 'nationality', 'event')
        if _wants_arab(request):
            results = results.filter(_arab_result_q())

        # Basic counts
        total_results = results.count()
        # Relay-team placeholders are not athletes — count real swimmers only
        athletes = results.filter(swimmer__is_relay_team=False)
        total_swimmers = athletes.values('swimmer').distinct().count()
        total_events = results.values('event').distinct().count()
        male_count = athletes.filter(swimmer__sex='M').values('swimmer').distinct().count()
        female_count = athletes.filter(swimmer__sex='F').values('swimmer').distinct().count()

        # Events split by gender.
        # Mixed relays contain both male and female placeholder swimmers;
        # group them under gender 'X' so they appear once, not twice.
        from django.db.models import Case, When, Value, CharField
        events = results.annotate(
            effective_gender=Case(
                When(event__name__icontains='mixed', then=Value('X')),
                default='swimmer__sex',
                output_field=CharField(),
            ),
        ).values(
            'event__id', 'event__name', 'event__distance', 'event__stroke',
            'event__sort_order', 'effective_gender'
        ).annotate(
            results_count=Count('id'),
            # DQ/DNS/DNF rows are stored with a zero time — they must not win
            # "best time" (it used to come back as "0.00" for such events).
            best_time=Min('time_centiseconds', filter=Q(time_centiseconds__gt=0)),
            # How many of this event/gender's results carry an age category —
            # drives the "Boys/Girls" age-category filter on the frontend.
            categorized_count=Count(
                'id', filter=~Q(category='') & Q(category__isnull=False)),
        ).order_by('effective_gender', 'event__sort_order', 'event__distance')

        events_list = []
        for e in events:
            cs = e['best_time'] or 0
            hrs = cs // 360000
            mins = (cs % 360000) // 6000
            secs = (cs % 6000) // 100
            cent = cs % 100
            if not cs:
                best = ''
            elif hrs:
                best = f'{hrs}:{mins:02d}:{secs:02d}.{cent:02d}'
            elif mins:
                best = f'{mins}:{secs:02d}.{cent:02d}'
            else:
                best = f'{secs}.{cent:02d}'
            gender = e['effective_gender']
            gender_label = {'M': 'Men', 'F': 'Women', 'X': 'Mixed'}.get(gender, 'Men')
            events_list.append({
                'event_id': e['event__id'],
                'event_name': e['event__name'],
                'stroke': e['event__stroke'],
                'gender': gender,
                'gender_label': gender_label,
                'display_name': f"{e['event__name']} - {gender_label}",
                'results_count': e['results_count'],
                'has_categories': e['categorized_count'] > 0,
                'best_time': best,
            })

        # Country breakdown (swimmers without a nationality would otherwise
        # form a blank bucket that outranks every real country)
        countries = athletes.exclude(nationality__isnull=True).values(
            'nationality__id',
            'nationality__name', 'nationality__code', 'nationality__flag_url'
        ).annotate(
            swimmers_count=Count('swimmer', distinct=True),
            results_count=Count('id'),
        ).order_by('-swimmers_count')

        # Determine if this is a national/local meet (show clubs)
        is_club_meet = True  # show clubs for all meets
        cat_name = ''
        if championship.classification_category:
            cat_name = championship.classification_category.name.lower()

        # Club breakdown
        clubs = list(
            athletes.filter(swimmer__is_relay_team=False)
            .exclude(team='').exclude(team__isnull=True)
            .values('team')
            .annotate(
                swimmers_count=Count('swimmer', distinct=True),
                results_count=Count('id'),
            )
            .order_by('-swimmers_count')
        )
        # Attach club logos (same canonical team-key match as the medal tally)
        from teams.models import Team
        from teams.utils import normalize_team_key
        team_by_key = {}
        for t in Team.objects.only('id', 'name', 'logo'):
            team_by_key.setdefault(normalize_team_key(t.name), t)
        for row in clubs:
            t = team_by_key.get(normalize_team_key(row['team']))
            row['team_id'] = t.id if t else None
            row['team_logo'] = t.logo.url if t and t.logo else None

        # Top performers (best FINA points, deduplicated per swimmer+event)
        from django.db.models import Max, Subquery, OuterRef
        best_per_swimmer_event = (
            athletes.filter(fina_points__isnull=False, fina_points__gt=0)
            .values('swimmer_id', 'event_id')
            .annotate(max_fina=Max('fina_points'))
        )
        # Build lookup of best fina per (swimmer, event)
        best_lookup = {(r['swimmer_id'], r['event_id']): r['max_fina'] for r in best_per_swimmer_event}
        # Get all results, filter to only the best per swimmer+event
        top_candidates = athletes.filter(
            fina_points__isnull=False, fina_points__gt=0
        ).order_by('-fina_points').select_related('swimmer', 'swimmer__nationality', 'nationality', 'event')
        top_list = []
        seen = set()
        # Cap per gender AND per region (Arab / other), not overall. The page
        # filters this one list by gender and by "Arab": at an international
        # meet the 30 best women were all non-Arab, so Arab + Women's showed
        # nobody. Every combination of the two filters now has its own 30.
        bucket_counts = {}
        for r in top_candidates:
            key = (r.swimmer_id, r.event_id)
            if key in seen:
                continue
            _nat = r.nationality or r.swimmer.nationality
            bucket = (r.swimmer.sex, bool(_nat and _nat.region in ('ARAB', 'GCC')))
            if bucket_counts.get(bucket, 0) >= 30:
                continue
            if r.fina_points == best_lookup.get(key):
                seen.add(key)
                bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
                top_list.append({
                    'swimmer_id': r.swimmer.id,
                    'swimmer_name': r.swimmer.name,
                    'gender': r.swimmer.sex,
                    'nationality': (r.nationality or r.swimmer.nationality).name if (r.nationality or r.swimmer.nationality) else '',
                    'nationality_code': (r.nationality or r.swimmer.nationality).code if (r.nationality or r.swimmer.nationality) else '',
                    'flag_url': (r.nationality or r.swimmer.nationality).flag_url if (r.nationality or r.swimmer.nationality) else '',
                    'is_arab': ((r.nationality or r.swimmer.nationality).region in ('ARAB', 'GCC')) if (r.nationality or r.swimmer.nationality) else False,
                    'photo': r.swimmer.photo.url if r.swimmer.photo else None,
                    'event_name': r.event.name,
                    'time': r.formatted_time,
                    'fina_points': r.fina_points,
                })

        # Personal bests achieved at this meet
        # Use a subquery approach: get each swimmer+event best at this meet,
        # then compare with their all-time best in one aggregated query.
        personal_bests = []
        pb_candidates = list(athletes.filter(
            swimmer__is_relay_team=False, time_centiseconds__gt=0
        ).values('swimmer_id', 'event_id').annotate(
            meet_best=Min('time_centiseconds')
        ))
        if pb_candidates:
            # Get all-time bests in a single query for all swimmers at this meet
            swimmer_ids = list({pb['swimmer_id'] for pb in pb_candidates})
            all_time_rows = Result.objects.filter(
                swimmer_id__in=swimmer_ids,
                championship__pool=championship.pool,
                swimmer__is_relay_team=False,
                time_centiseconds__gt=0,
            ).values('swimmer_id', 'event_id').annotate(
                best=Min('time_centiseconds')
            )
            all_time_lookup = {
                (row['swimmer_id'], row['event_id']): row['best']
                for row in all_time_rows
            }
            # Previous PB: best time set before this meet (same pool), so the
            # stats page can show what each swimmer improved on.
            prev_rows = Result.objects.filter(
                swimmer_id__in=swimmer_ids,
                championship__pool=championship.pool,
                championship__date__lt=championship.date,
                swimmer__is_relay_team=False,
                time_centiseconds__gt=0,
            ).values('swimmer_id', 'event_id').annotate(
                best=Min('time_centiseconds')
            )
            prev_lookup = {
                (row['swimmer_id'], row['event_id']): row['best']
                for row in prev_rows
            }
            # Find which meet bests are also all-time bests
            pb_keys = set()
            for pb in pb_candidates:
                key = (pb['swimmer_id'], pb['event_id'])
                if all_time_lookup.get(key) != pb['meet_best']:
                    continue
                # equalling a previous time is not a NEW personal best
                # …and a first-ever swim has nothing to beat. Same rule as
                # quick-stats' personal_bests count, so the Overview tile and
                # this list agree (and the top-50 cut is not spent on
                # first-ever swims).
                prev = prev_lookup.get(key)
                if prev is None or prev <= pb['meet_best']:
                    continue
                pb_keys.add(key)
            if pb_keys:
                # Fetch the actual result rows for PBs
                pb_results = athletes.filter(
                    swimmer__is_relay_team=False, time_centiseconds__gt=0
                ).select_related(
                    'swimmer', 'nationality', 'event'
                ).order_by('swimmer_id', 'event_id', 'time_centiseconds')
                from importer.parsers.base import format_centiseconds
                seen = set()
                for result in pb_results:
                    key = (result.swimmer_id, result.event_id)
                    if key not in pb_keys or key in seen:
                        continue
                    seen.add(key)
                    prev = prev_lookup.get(key)
                    personal_bests.append({
                        'swimmer_id': result.swimmer.id,
                        'swimmer_name': result.swimmer.name,
                        'gender': result.swimmer.sex,
                        'nationality': (result.nationality or result.swimmer.nationality).name if (result.nationality or result.swimmer.nationality) else '',
                        'nationality_code': (result.nationality or result.swimmer.nationality).code if (result.nationality or result.swimmer.nationality) else '',
                        'flag_url': (result.nationality or result.swimmer.nationality).flag_url if (result.nationality or result.swimmer.nationality) else '',
                        'photo': result.swimmer.photo.url if result.swimmer.photo else None,
                        'event_name': result.event.name,
                        'time': result.formatted_time,
                        'fina_points': result.fina_points,
                        'previous_best': format_centiseconds(prev) if prev else None,
                        'improvement_cs': (prev - result.time_centiseconds) if prev else None,
                    })
        personal_bests.sort(key=lambda x: (-(x['fina_points'] or 0), x['swimmer_name'] or ''))

        # Records broken at this meet
        from records.models import Record
        records_broken = []
        meet_records = Record.objects.filter(
            result__championship=championship
        ).select_related('swimmer', 'swimmer__nationality', 'event', 'result__nationality')
        for rec in meet_records:
            rec_nat = (rec.result.nationality if rec.result_id else None) or rec.swimmer.nationality
            records_broken.append({
                'id': rec.id,
                'record_type': rec.record_type,
                'swimmer_id': rec.swimmer.id,
                'swimmer_name': rec.swimmer.name,
                'gender': rec.swimmer.sex,
                'nationality': rec_nat.name if rec_nat else '',
                'nationality_code': rec_nat.code if rec_nat else '',
                'flag_url': rec_nat.flag_url if rec_nat else '',
                'event_name': rec.event.name,
                'time': self._format_time(rec.time_centiseconds),
                'is_new': rec.is_new,
            })

        # Age profile: distribution + youngest/oldest (individual swimmers with a known age)
        from django.db.models import Avg, Max
        age_rows = list(
            athletes.exclude(age_at_competition__isnull=True)
            .values('swimmer_id', 'swimmer__name', 'nationality__code', 'nationality__name')
            .annotate(age=Min('age_at_competition'))
        )
        age_profile = None
        if age_rows:
            counts = {}
            for row in age_rows:
                counts[row['age']] = counts.get(row['age'], 0) + 1

            def _fmt_age(r):
                return {
                    'swimmer_id': r['swimmer_id'], 'swimmer_name': r['swimmer__name'],
                    'nationality_code': r['nationality__code'],
                    'nationality': r['nationality__name'], 'age': r['age'],
                }
            by_age = sorted(age_rows, key=lambda r: (r['age'], r['swimmer__name']))
            age_profile = {
                'average': round(sum(r['age'] for r in age_rows) / len(age_rows), 1),
                'known_count': len(age_rows),
                'distribution': [{'age': a, 'count': c} for a, c in sorted(counts.items())],
                'youngest': [_fmt_age(r) for r in by_age[:3]],
                'oldest': [_fmt_age(r) for r in by_age[::-1][:3]],
            }

        # Busiest swimmers: most races swum at this meet
        busiest = list(
            athletes.values(
                'swimmer_id', 'swimmer__name', 'swimmer__sex',
                'nationality__code', 'nationality__name',
            ).annotate(
                swims=Count('id'),
                events_count=Count('event', distinct=True),
                avg_fina=Avg('fina_points'),
                best_fina=Max('fina_points'),
            ).order_by('-swims', '-avg_fina')[:10]
        )
        busiest_swimmers = [{
            'swimmer_id': b['swimmer_id'],
            'swimmer_name': b['swimmer__name'],
            'gender': b['swimmer__sex'],
            'nationality_code': b['nationality__code'],
            'nationality': b['nationality__name'],
            'swims': b['swims'],
            'events_count': b['events_count'],
            'avg_fina': round(b['avg_fina']) if b['avg_fina'] else None,
            'best_fina': b['best_fina'],
        } for b in busiest]

        # Stars of the meet: the swimmers who took the most home. Ranked the
        # way a medal table is (gold, silver, bronze), then by their best
        # swim in points; a meet with no medals yet ranks on points alone.
        # Individual medals only — a relay medal belongs to the team.
        from medals.models import Medal
        from swimmers.models import Swimmer
        tally = {}
        for m in (Medal.objects.filter(championship=championship, swimmer__is_relay_team=False)
                  .values('swimmer_id', 'medal_type').annotate(n=Count('id'))):
            row = tally.setdefault(m['swimmer_id'], {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0})
            row[m['medal_type']] = m['n']
        rec_count = {}
        breaks, _prev = self._record_breaks(championship)
        for (_key, (r, _old)) in breaks.items():
            if not r.swimmer.is_relay_team:
                rec_count[r.swimmer_id] = rec_count.get(r.swimmer_id, 0) + 1
        best_swim = {}
        for r in (athletes.filter(fina_points__gt=0)
                  .values('swimmer_id', 'fina_points', 'event__name').order_by('-fina_points')):
            best_swim.setdefault(r['swimmer_id'], (r['fina_points'], r['event__name']))
        events_n = dict(athletes.values('swimmer_id').annotate(n=Count('event', distinct=True))
                        .values_list('swimmer_id', 'n'))
        pool_ids = set(tally) or set(best_swim)
        ranked = sorted(pool_ids, key=lambda sid: (
            -tally.get(sid, {}).get('GOLD', 0), -tally.get(sid, {}).get('SILVER', 0),
            -tally.get(sid, {}).get('BRONZE', 0), -(best_swim.get(sid, (0, ''))[0] or 0), sid))[:8]
        nat_at_meet = {r['swimmer_id']: (r['nationality__code'], r['nationality__name'])
                       for r in athletes.filter(swimmer_id__in=ranked)
                       .values('swimmer_id', 'nationality__code', 'nationality__name')}
        profiles = Swimmer.objects.select_related('nationality').in_bulk(ranked)
        stars = []
        for sid in ranked:
            sw = profiles.get(sid)
            if not sw:
                continue
            code, cname = nat_at_meet.get(sid) or (None, None)
            if not code and sw.nationality:
                code, cname = sw.nationality.code, sw.nationality.name
            medals_row = tally.get(sid, {'GOLD': 0, 'SILVER': 0, 'BRONZE': 0})
            pts, ev = best_swim.get(sid, (None, ''))
            stars.append({
                'swimmer_id': sid, 'name': sw.name, 'gender': sw.sex,
                'photo': request.build_absolute_uri(sw.photo.url) if sw.photo else None,
                'nationality_code': code, 'nationality': cname,
                'gold': medals_row['GOLD'], 'silver': medals_row['SILVER'], 'bronze': medals_row['BRONZE'],
                'records': rec_count.get(sid, 0),
                'best_points': pts, 'best_event': ev,
                'events_count': events_n.get(sid, 0),
            })

        return Response({
            'stars': stars,
            'total_results': total_results,
            'total_swimmers': total_swimmers,
            'total_events': total_events,
            'male_count': male_count,
            'female_count': female_count,
            'events': events_list,
            'countries': list(countries),
            'top_performers': top_list,
            'personal_bests': personal_bests[:50],
            'records_broken': records_broken,
            'clubs': clubs,
            'age_profile': age_profile,
            'busiest_swimmers': busiest_swimmers,
            'categories': sorted(set(
                results.exclude(category='').values_list('category', flat=True)
            )),
        })

    @action(detail=False, methods=['get'], url_path='quick-stats')
    def quick_stats(self, request):
        """Aggregate "Quick Statistics" payload for the home page.

        Defaults to the latest Arab- or GCC-classified meet that has
        results; ?championship=<id> overrides the selection."""
        from django.db.models import Count, Min, Avg, Q
        from medals.models import Medal
        from medals.views import MedalViewSet
        from records.models import Record
        from swimmers.models import Swimmer
        from core.models import Event

        champ_id = request.query_params.get('championship')
        # Public home-page endpoint: only ever expose published, non-calendar meets.
        base = Championship.objects.select_related('country', 'classification').filter(
            is_published=True, is_calendar_only=False)
        if champ_id:
            try:
                champ = base.filter(pk=int(champ_id)).first()
            except (TypeError, ValueError):
                champ = None  # non-numeric id → no override instead of a 500
        else:
            published = base.filter(results__isnull=False)
            # Prefer a headline Arab/GCC meet; if none exist yet, fall back to
            # the most recent published meet of any classification so the home
            # page is never empty.
            champ = (published.filter(classification__name__in=['Arab', 'GCC'])
                     .order_by('-date').first()
                     or published.order_by('-date').first())
        if not champ:
            return Response({'championship': None})

        results = Result.objects.filter(championship=champ)
        if _wants_arab(request):
            results = results.filter(_arab_result_q())
        athletes = results.filter(swimmer__is_relay_team=False)
        scored = athletes.filter(fina_points__gt=0)

        n_days = 1
        if champ.end_date and champ.end_date >= champ.date:
            n_days = min((champ.end_date - champ.date).days + 1, 30)

        # ---------- medals (relay podium counted once per entity) ----------
        # National/Other meets: a one-nation podium table says nothing — rank
        # medals by CLUB instead; international meets keep the country table.
        cls_name = champ.classification.name if champ.classification else ''
        medals_by_club = cls_name in ('National', 'Other')
        if medals_by_club:
            from teams.utils import normalize_team_key, strip_squad_number
            club_qs = MedalViewSet._relay_counts_once(
                Medal.objects.filter(championship=champ, result__isnull=False)
                .exclude(result__team='').exclude(result__team__isnull=True))
            club_rows = club_qs.values('result__team').annotate(
                gold=Count('id', filter=Q(medal_type='GOLD')),
                silver=Count('id', filter=Q(medal_type='SILVER')),
                bronze=Count('id', filter=Q(medal_type='BRONZE')),
                total=Count('id'),
            ).order_by('-gold', '-silver', '-bronze', 'result__team')
            # Merge club-name variants (same canonical key as medals club-summary)
            merged = {}
            for row in club_rows:
                cname = strip_squad_number((row['result__team'] or '').strip())
                key = normalize_team_key(cname) or cname.casefold()
                entry = merged.get(key)
                if entry:
                    for k in ('gold', 'silver', 'bronze', 'total'):
                        entry[k] += row[k]
                else:
                    merged[key] = {'name': cname, 'gold': row['gold'],
                                   'silver': row['silver'], 'bronze': row['bronze'],
                                   'total': row['total']}
            medal_table = [{
                'name': e['name'], 'code': '', 'flag_url': '',
                'gold': e['gold'], 'silver': e['silver'],
                'bronze': e['bronze'], 'total': e['total'],
            } for e in sorted(merged.values(),
                              key=lambda r: (-r['gold'], -r['silver'], -r['bronze'], r['name'].casefold()))]
        else:
            medal_qs = MedalViewSet._relay_counts_once(
                Medal.objects.filter(championship=champ, nationality__isnull=False))
            medal_rows = list(medal_qs.values(
                'nationality__name', 'nationality__code', 'nationality__flag_url',
            ).annotate(
                gold=Count('id', filter=Q(medal_type='GOLD')),
                silver=Count('id', filter=Q(medal_type='SILVER')),
                bronze=Count('id', filter=Q(medal_type='BRONZE')),
                total=Count('id'),
            ).order_by('-gold', '-silver', '-bronze', 'nationality__name'))
            medal_table = [{
                'name': r['nationality__name'], 'code': r['nationality__code'],
                'flag_url': r['nationality__flag_url'],
                'gold': r['gold'], 'silver': r['silver'], 'bronze': r['bronze'], 'total': r['total'],
            } for r in medal_rows]
        medals_total = sum(r['total'] for r in medal_table)

        # ---------- records ----------
        # Same definition as the meet's Records tab (records-broken): a swim
        # that beat an existing pre-meet best, one per scope/event/gender.
        # Counting Record rows instead also counted first-ever times and
        # every age-category record, so the tile said 215 where the tab
        # listed 22.
        breaks, _prev = self._record_breaks(champ)
        records_total = len(breaks)
        scope_labels = {'arab': ('ARAB', 'Arab'), 'gcc': ('GCC', 'GCC'),
                        'national': ('NATIONAL', 'National')}
        # The meet's own level leads: Arab records first at an Arab
        # championship, GCC first at a GCC one, national first at a national
        # meet — then the wider levels before the narrower ones.
        cls_low = cls_name.lower()
        lead = 'gcc' if 'gcc' in cls_low or 'gulf' in cls_low else (
            'national' if medals_by_club else 'arab')
        scope_order = [lead] + [sc for sc in ('arab', 'gcc', 'national') if sc != lead]
        # Who broke them, and WHICH records: one row per country — per club
        # at a one-nation meet, where a country row would be a single bar —
        # split by level, so a bar is never just "records".
        scope_counts, holder_counts = {}, {}
        for (scope, *_k), (r, _old) in breaks.items():
            scope_counts[scope] = scope_counts.get(scope, 0) + 1
            nat = r.nationality or r.swimmer.nationality
            if medals_by_club:
                club = (r.team or r.swimmer.club or '').strip()
                hk = (club or 'Unattached', '', '')
            else:
                hk = (nat.name, nat.code, nat.flag_url)
            row = holder_counts.setdefault(hk, {'arab': 0, 'gcc': 0, 'national': 0})
            row[scope] += 1
        records_by_type = [{
            'type': scope_labels[sc][0], 'label': scope_labels[sc][1], 'count': scope_counts[sc],
        } for sc in scope_order if scope_counts.get(sc)]
        records_by_country = [{
            'name': name, 'code': code, 'flag_url': flag, 'count': sum(row.values()),
            'arab': row['arab'], 'gcc': row['gcc'], 'national': row['national'],
        } for (name, code, flag), row in sorted(
            holder_counts.items(),
            key=lambda kv: (-sum(kv[1].values()), *(-kv[1][sc] for sc in scope_order), kv[0][0]))[:8]]
        # Day of each record via the meet program (event -> day)
        prog = list(ProgramItem.objects.filter(championship=champ).values('event_id', 'day', 'session'))
        day_of_event = {}
        for it in prog:
            if it['event_id'] not in day_of_event or it['session'] == 'FINALS':
                day_of_event[it['event_id']] = it['day']
        records_by_day = None
        if n_days > 1:
            day_counts = {}
            for (_scope, event_id, *_k) in breaks:
                d = day_of_event.get(event_id)
                if d and 1 <= d <= n_days:
                    day_counts[d] = day_counts.get(d, 0) + 1
            if len(day_counts) > 1:
                cum, records_by_day = 0, []
                for d in range(1, n_days + 1):
                    cum += day_counts.get(d, 0)
                    # `count` is that day alone; `cumulative` stays for older clients
                    records_by_day.append({'day': d, 'count': day_counts.get(d, 0), 'cumulative': cum})

        # ---------- participation ----------
        by_country = [{
            'name': r['nationality__name'], 'code': r['nationality__code'],
            'flag_url': r['nationality__flag_url'], 'count': r['count'],
        } for r in athletes.exclude(nationality__isnull=True).values(
            'nationality__name', 'nationality__code', 'nationality__flag_url',
        ).annotate(count=Count('swimmer', distinct=True)).order_by('-count')[:8]]
        # National/Other meets: everyone shares one flag, so the useful
        # breakdown is swimmers per CLUB (Result.team), not per country.
        by_club = None
        if cls_name in ('National', 'Other'):
            by_club = [{
                'name': r['team'], 'count': r['count'],
            } for r in athletes.exclude(team__isnull=True).exclude(team='')
                .values('team').annotate(count=Count('swimmer', distinct=True))
                .order_by('-count')[:10]]
        male = athletes.filter(swimmer__sex='M').values('swimmer').distinct().count()
        female = athletes.filter(swimmer__sex='F').values('swimmer').distinct().count()
        age_rows = list(athletes.exclude(age_at_competition__isnull=True)
                        .values('swimmer_id').annotate(age=Min('age_at_competition')))
        age_groups = None
        if age_rows:
            buckets = [('10 & Under', 0, 10), ('11 – 12', 11, 12), ('13 – 14', 13, 14),
                       ('15 – 16', 15, 16), ('17 & Over', 17, 200)]
            age_groups = [{'label': lbl, 'count': sum(1 for r in age_rows if lo <= r['age'] <= hi)}
                          for lbl, lo, hi in buckets]

        # ---------- performance ----------
        def _perf(qs):
            r = qs.select_related('swimmer', 'swimmer__nationality', 'nationality', 'event').order_by('-fina_points').first()
            if not r:
                return None
            nat = r.nationality or r.swimmer.nationality
            return {
                'swimmer_id': r.swimmer_id, 'name': r.swimmer.name,
                'code': nat.code if nat else '', 'flag_url': nat.flag_url if nat else '',
                'photo': r.swimmer.photo.url if r.swimmer.photo else None,
                'event': r.event.name, 'gender': r.swimmer.sex,
                'points': r.fina_points, 'time': r.formatted_time,
            }
        best_overall = _perf(scored)
        best_male = _perf(scored.filter(swimmer__sex='M'))
        best_female = _perf(scored.filter(swimmer__sex='F'))

        top5, seen = [], set()
        for r in scored.select_related('swimmer', 'swimmer__nationality', 'nationality', 'event').order_by('-fina_points')[:300]:
            key = (r.swimmer_id, r.event_id)
            if key in seen:
                continue
            seen.add(key)
            nat = r.nationality or r.swimmer.nationality
            top5.append({
                'swimmer_id': r.swimmer_id, 'name': r.swimmer.name,
                'code': nat.code if nat else '', 'flag_url': nat.flag_url if nat else '',
                'event': r.event.name, 'gender': r.swimmer.sex, 'points': r.fina_points,
            })
            if len(top5) == 5:
                break

        mg = (Medal.objects.filter(championship=champ, medal_type='GOLD', swimmer__is_relay_team=False)
              .values('swimmer_id', 'swimmer__name', 'nationality__code',
                      'nationality__flag_url')
              .annotate(count=Count('id')).order_by('-count').first())
        most_golds = None
        if mg:
            most_golds = {
                'swimmer_id': mg['swimmer_id'], 'name': mg['swimmer__name'],
                'code': mg['nationality__code'] or '',
                'flag_url': mg['nationality__flag_url'] or '', 'count': mg['count'],
            }

        # Personal bests: the meet best is the swimmer's all-time best (same
        # pool) AND beats a time they had before this meet. A first-ever swim
        # in an event is not a personal best "achieved" — the same rule the
        # Personal bests tab applies (`previous_best` present), so the tile
        # and the list always agree.
        pb_total, pb_by_swimmer, best_improvement = 0, {}, None
        pb_candidates = list(athletes.filter(time_centiseconds__gt=0)
                             .values('swimmer_id', 'event_id').annotate(meet_best=Min('time_centiseconds')))
        if pb_candidates:
            swimmer_ids = list({p['swimmer_id'] for p in pb_candidates})
            common = dict(swimmer_id__in=swimmer_ids, championship__pool=champ.pool,
                          swimmer__is_relay_team=False, time_centiseconds__gt=0)
            all_time = {(r['swimmer_id'], r['event_id']): r['best'] for r in Result.objects.filter(
                **common).values('swimmer_id', 'event_id').annotate(best=Min('time_centiseconds'))}
            prev = {(r['swimmer_id'], r['event_id']): r['best'] for r in Result.objects.filter(
                championship__date__lt=champ.date, **common
            ).values('swimmer_id', 'event_id').annotate(best=Min('time_centiseconds'))}
            for p in pb_candidates:
                key = (p['swimmer_id'], p['event_id'])
                if all_time.get(key) == p['meet_best']:
                    # equalling a previous time is not a NEW personal best
                    pv0 = prev.get(key)
                    if pv0 is None or pv0 <= p['meet_best']:
                        continue
                    pb_total += 1
                    pb_by_swimmer[p['swimmer_id']] = pb_by_swimmer.get(p['swimmer_id'], 0) + 1
                    pv = prev.get(key)
                    if pv and pv > p['meet_best']:
                        imp = pv - p['meet_best']
                        if best_improvement is None or imp > best_improvement[0]:
                            best_improvement = (imp, key)

        most_pbs = None
        if pb_by_swimmer:
            top_count = max(pb_by_swimmer.values())
            leaders = [sid for sid, c in pb_by_swimmer.items() if c == top_count]
            if len(leaders) == 1:
                sw = Swimmer.objects.select_related('nationality').filter(pk=leaders[0]).first()
                most_pbs = {'count': top_count, 'name': sw.name if sw else '',
                            'code': sw.nationality.code if sw and sw.nationality else '',
                            'swimmer_id': leaders[0]}
            else:
                most_pbs = {'count': top_count, 'name': 'Multiple Swimmers', 'code': '', 'swimmer_id': None}

        biggest_improvement = None
        if best_improvement:
            imp, (sid, eid) = best_improvement
            sw = Swimmer.objects.select_related('nationality').filter(pk=sid).first()
            ev = Event.objects.filter(pk=eid).first()
            biggest_improvement = {
                'swimmer_id': sid, 'name': sw.name if sw else '',
                'code': sw.nationality.code if sw and sw.nationality else '',
                'gender': sw.sex if sw else '', 'event': ev.name if ev else '',
                'seconds': round(imp / 100.0, 2),
            }

        # Average points per day via the meet program (event -> day)
        points_by_day = None
        if prog and n_days > 1:
            sums, cnts = {}, {}
            for r in scored.values('event_id').annotate(avg=Avg('fina_points'), n=Count('id')):
                d = day_of_event.get(r['event_id'])
                if d:
                    sums[d] = sums.get(d, 0) + r['avg'] * r['n']
                    cnts[d] = cnts.get(d, 0) + r['n']
            if len(cnts) > 1:
                points_by_day = [{'day': d, 'avg': round(sums[d] / cnts[d])} for d in sorted(cnts)]

        # Strongest nations (clubs at a one-nation meet): how many swims each
        # brought at a high points level. The bar starts at 600 and steps
        # down for a younger field, so the chart is never empty.
        strongest = None
        hold = 'team' if medals_by_club else 'nationality__code'
        for floor in (600, 500, 400):
            rows = list(scored.filter(fina_points__gte=floor)
                        .exclude(**({'team': ''} if medals_by_club else {'nationality__isnull': True}))
                        .values(hold).annotate(n=Count('id')).order_by('-n', hold)[:8])
            if len(rows) >= 3 or floor == 400:
                if rows:
                    strongest = {'floor': floor,
                                 'scope': 'club' if medals_by_club else 'country',
                                 'rows': [{'label': r[hold], 'count': r['n']} for r in rows]}
                break

        # ---------- progress ----------
        events_done = results.values('event').distinct().count()
        prog_events = len({it['event_id'] for it in prog}) if prog else 0
        events_total = max(events_done, prog_events)
        finals_done = results.filter(round_type__in=['Finals', 'Consolation', '']).values('event').distinct().count()
        heats_done = results.filter(round_type__in=['Heats', 'Prelims']).values('event').distinct().count()

        country = champ.country
        return Response({
            'championship': {
                'id': champ.id, 'name': champ.name,
                'date': str(champ.date), 'end_date': str(champ.end_date) if champ.end_date else None,
                'location': champ.location,
                'country_name': country.name if country else '',
                'country_code': country.code if country else '',
                'flag_url': country.flag_url if country else '',
                'pool': champ.pool,
                'classification': champ.classification.name if champ.classification else '',
                'gender_display': champ.gender_display or '',
                'category_gender_map': champ.category_gender_map,
            },
            'counts': {
                'countries': athletes.exclude(nationality__isnull=True)
                                     .values('nationality').distinct().count(),
                'swimmers': male + female,
                # National-team meets (e.g. GCC Games) carry no club names —
                # each delegation is a team, so fall back to the country count.
                'clubs': athletes.exclude(team='').values('team').distinct().count()
                         or athletes.exclude(nationality__isnull=True)
                                    .values('nationality').distinct().count(),
                'events': events_done,
                'results': results.count(),
                'medals': medals_total,
                'records': records_total,
                'personal_bests': pb_total,
            },
            'categories': sorted(
                results.exclude(category='').values_list('category', flat=True).distinct()
            ),
            'participation': {
                'by_country': by_country, 'by_club': by_club,
                'male': male, 'female': female, 'age_groups': age_groups,
            },
            'medals': {'table': medal_table, 'total': medals_total,
                       'scope': 'club' if medals_by_club else 'country'},
            'performance': {
                'best_overall': best_overall, 'best_male': best_male, 'best_female': best_female,
                'most_golds': most_golds, 'most_pbs': most_pbs,
                'biggest_improvement': biggest_improvement,
                'top5': top5, 'points_by_day': points_by_day,
                'strongest': strongest,
            },
            'records': {
                'total': records_total, 'by_type': records_by_type,
                'by_day': records_by_day, 'by_country': records_by_country,
                'holder_scope': 'club' if medals_by_club else 'country',
            },
            'progress': {
                'percent': round(100 * events_done / events_total) if events_total else 0,
                'events_completed': events_done, 'events_total': events_total,
                'finals_completed': finals_done, 'heats_completed': heats_done,
                'records_broken': records_total, 'medals_awarded': medals_total,
            },
        })

    @action(detail=True, methods=['get'], url_path='most-improved')
    def most_improved(self, request, pk=None):
        """Swimmers who improved the most vs their previous personal best."""
        from django.db.models import Min
        championship = self.get_object()

        # Get best time per swimmer+event at this championship (individuals only)
        current = (
            championship.results
            .filter(swimmer__is_relay_team=False, is_hc=False)
        )
        if _wants_arab(request):
            current = current.filter(_arab_result_q())
        current = (
            current
            .values('swimmer_id', 'event_id')
            .annotate(best_time=Min('time_centiseconds'))
        )

        improvements = []
        # Batch-fetch swimmer and event info
        swimmer_ids = set()
        event_ids = set()
        for row in current:
            swimmer_ids.add(row['swimmer_id'])
            event_ids.add(row['event_id'])

        from swimmers.models import Swimmer
        from core.models import Event
        swimmers = {s.id: s for s in Swimmer.objects.filter(id__in=swimmer_ids).select_related('nationality')}
        events = {e.id: e for e in Event.objects.filter(id__in=event_ids)}

        for row in current:
            sid, eid, current_time = row['swimmer_id'], row['event_id'], row['best_time']
            # Previous best: same swimmer, same event, same pool, earlier date
            prev_result = (
                Result.objects.filter(
                    swimmer_id=sid, event_id=eid,
                    championship__pool=championship.pool,
                    championship__date__lt=championship.date,
                    swimmer__is_relay_team=False,
                    is_hc=False,
                )
                .select_related('championship')
                .order_by('time_centiseconds')
                .first()
            )
            swimmer = swimmers.get(sid)
            event = events.get(eid)
            if not swimmer or not event:
                continue

            if prev_result is None:
                # First time in this event — include as new entry
                improvements.append({
                    'swimmer_id': sid,
                    'swimmer_name': swimmer.name,
                    'gender': swimmer.sex,
                    'nationality': swimmer.nationality.name if swimmer.nationality else '',
                    'nationality_code': swimmer.nationality.code if swimmer.nationality else '',
                    'flag_url': swimmer.nationality.flag_url if swimmer.nationality else '',
                    'is_arab': swimmer.nationality.region in ('ARAB', 'GCC') if swimmer.nationality else False,
                    'photo': swimmer.photo.url if swimmer.photo else None,
                    'event_name': event.name,
                    'current_time': self._format_time(current_time),
                    'previous_best': None,
                    'previous_best_meet': None,
                    'previous_best_meet_id': None,
                    'previous_best_date': None,
                    'improvement_cs': 0,
                    'improvement': None,
                    'is_new_entry': True,
                })
                continue
            if prev_result.time_centiseconds <= current_time:
                continue  # no improvement
            prev = prev_result.time_centiseconds
            improvement_cs = prev - current_time
            improvements.append({
                'swimmer_id': sid,
                'swimmer_name': swimmer.name,
                'gender': swimmer.sex,
                'nationality': swimmer.nationality.name if swimmer.nationality else '',
                'nationality_code': swimmer.nationality.code if swimmer.nationality else '',
                'flag_url': swimmer.nationality.flag_url if swimmer.nationality else '',
                'is_arab': swimmer.nationality.region in ('ARAB', 'GCC') if swimmer.nationality else False,
                'photo': swimmer.photo.url if swimmer.photo else None,
                'event_name': event.name,
                'current_time': self._format_time(current_time),
                'previous_best': self._format_time(prev),
                'previous_best_meet': prev_result.championship.name,
                'previous_best_meet_id': prev_result.championship.id,
                'previous_best_date': prev_result.championship.date,
                'improvement_cs': improvement_cs,
                'improvement': self._format_time(improvement_cs),
                'is_new_entry': False,
            })

        # Improved swimmers first (sorted by biggest improvement), then new entries
        improved = [x for x in improvements if not x.get('is_new_entry')]
        new_entries = [x for x in improvements if x.get('is_new_entry')]
        improved.sort(key=lambda x: (-x['improvement_cs'], x.get('swimmer_name') or ''))
        return Response(improved[:30] + new_entries[:20])

    @action(detail=True, methods=['get'], url_path='compare')
    def compare(self, request, pk=None):
        """Compare this championship with previous editions (same classification)."""
        from django.db.models import Count, Min
        championship = self.get_object()

        # Find related championships: same classification + same pool
        filters = {'pool': championship.pool}
        if championship.sub_classification_id:
            filters['sub_classification_id'] = championship.sub_classification_id
        elif championship.classification_id:
            filters['classification_id'] = championship.classification_id
        else:
            # No classification — can't compare
            return Response([])
        # National/Other meets only compare within the same host country
        # (international meets rotate hosts, so those stay country-agnostic)
        cls_name = championship.classification.name if championship.classification_id else ''
        if cls_name in ('National', 'Other') and championship.country_id:
            filters['country_id'] = championship.country_id

        related = (
            Championship.objects
            .filter(**filters)
            .exclude(id=championship.id)
            .order_by('-date')[:10]
        )

        comparisons = []
        for champ in related:
            athletes = champ.results.filter(swimmer__is_relay_team=False)
            total_results = champ.results.count()
            total_swimmers = athletes.values('swimmer').distinct().count()
            countries_count = athletes.exclude(nationality__isnull=True).values('nationality').distinct().count()
            total_events = champ.results.values('event').distinct().count()

            # Best FINA points at this championship
            best_fina = athletes.filter(
                fina_points__isnull=False, fina_points__gt=0
            ).order_by('-fina_points').values_list('fina_points', flat=True).first()

            comparisons.append({
                'id': champ.id,
                'name': champ.name,
                'date': champ.date.strftime('%d/%m/%Y'),
                'year': champ.date.year,
                'pool': champ.pool,
                'country': champ.country.name if champ.country else '',
                'country_code': champ.country.code if champ.country else '',
                'flag_url': champ.country.flag_url if champ.country else '',
                'total_results': total_results,
                'total_swimmers': total_swimmers,
                'countries_count': countries_count,
                'total_events': total_events,
                'best_fina': best_fina,
            })

        # Add current championship for comparison
        athletes = championship.results.filter(swimmer__is_relay_team=False)
        best_fina = athletes.filter(
            fina_points__isnull=False, fina_points__gt=0
        ).order_by('-fina_points').values_list('fina_points', flat=True).first()

        current = {
            'id': championship.id,
            'name': championship.name,
            'date': championship.date.strftime('%d/%m/%Y'),
            'year': championship.date.year,
            'pool': championship.pool,
            'country': championship.country.name if championship.country else '',
            'country_code': championship.country.code if championship.country else '',
            'flag_url': championship.country.flag_url if championship.country else '',
            'total_results': championship.results.count(),
            'total_swimmers': athletes.values('swimmer').distinct().count(),
            'countries_count': athletes.exclude(nationality__isnull=True).values('nationality').distinct().count(),
            'total_events': championship.results.values('event').distinct().count(),
            'best_fina': best_fina,
            'is_current': True,
        }

        # Sort all by date descending, current first
        all_champs = [current] + comparisons
        all_champs.sort(key=lambda x: x['date'], reverse=True)

        return Response(all_champs)

    @action(detail=True, methods=['get'], url_path='head-to-head')
    def head_to_head(self, request, pk=None):
        """Side-by-side comparison of two meets. Only meets sharing the same
        pool type are comparable (times mean different things in LCM vs SCM)."""
        from django.db.models import Min, Avg
        from medals.models import Medal
        from records.models import Record

        championship = self.get_object()
        other_id = request.query_params.get('other')
        other = (Championship.objects.select_related('country', 'classification')
                 .filter(pk=other_id).first()) if other_id else None
        if not other:
            return Response({'detail': 'Pick a meet to compare with.'}, status=400)
        if other.pool != championship.pool:
            return Response(
                {'detail': 'Both meets must use the same pool type (LCM with LCM, SCM with SCM).'},
                status=400)

        def summary(champ):
            results = Result.objects.filter(championship=champ, time_centiseconds__gt=0)
            athletes = results.filter(swimmer__is_relay_team=False)
            male = athletes.filter(swimmer__sex='M').values('swimmer').distinct().count()
            female = athletes.filter(swimmer__sex='F').values('swimmer').distinct().count()
            best = (athletes.filter(fina_points__gt=0)
                    .select_related('swimmer', 'event').order_by('-fina_points').first())
            avg_age = athletes.exclude(age_at_competition__isnull=True).aggregate(
                a=Avg('age_at_competition'))['a']
            return {
                'id': champ.id, 'name': champ.name,
                'date': str(champ.date),
                'end_date': str(champ.end_date) if champ.end_date else None,
                'year': champ.date.year, 'pool': champ.pool,
                'classification': champ.classification.name if champ.classification else '',
                'country': champ.country.name if champ.country else '',
                'country_code': champ.country.code if champ.country else '',
                'flag_url': champ.country.flag_url if champ.country else '',
                'swimmers': male + female, 'male': male, 'female': female,
                'countries': athletes.exclude(nationality__isnull=True)
                                     .values('nationality').distinct().count(),
                'clubs': athletes.exclude(team='').values('team').distinct().count(),
                'events': results.values('event').distinct().count(),
                'results': results.count(),
                'medals': Medal.objects.filter(championship=champ).count(),
                # same definition as the Records tab and the Overview tile
                'records_broken': len(self._record_breaks(champ)[0]),
                'avg_age': round(avg_age, 1) if avg_age else None,
                'best_fina': best.fina_points if best else None,
                'best_fina_swimmer': best.swimmer.name if best else None,
                'best_fina_event': best.event.name if best else None,
            }

        def winners(champ):
            rows = (Result.objects
                    .filter(championship=champ, time_centiseconds__gt=0, is_hc=False)
                    .values('event_id', 'event__name', 'event__sort_order', 'swimmer__sex')
                    .annotate(best=Min('time_centiseconds')))
            return {(r['event_id'], r['swimmer__sex']): r for r in rows}

        wa, wb = winners(championship), winners(other)
        events = []
        for key in wa.keys() & wb.keys():
            ra, rb = wa[key], wb[key]
            na = (Result.objects.filter(championship=championship, event_id=key[0],
                                        swimmer__sex=key[1], time_centiseconds=ra['best'])
                  .select_related('swimmer').first())
            nb = (Result.objects.filter(championship=other, event_id=key[0],
                                        swimmer__sex=key[1], time_centiseconds=rb['best'])
                  .select_related('swimmer').first())
            events.append({
                'event_id': key[0], 'event': ra['event__name'], 'gender': key[1],
                'sort': ra.get('event__sort_order') or 0,
                'a_time': self._format_time(ra['best']), 'a_cs': ra['best'],
                'a_swimmer': na.swimmer.name if na else '',
                'a_swimmer_id': na.swimmer_id if na else None,
                'a_is_relay': bool(na and na.swimmer.is_relay_team),
                'b_time': self._format_time(rb['best']), 'b_cs': rb['best'],
                'b_swimmer': nb.swimmer.name if nb else '',
                'b_swimmer_id': nb.swimmer_id if nb else None,
                'b_is_relay': bool(nb and nb.swimmer.is_relay_team),
                'diff_seconds': round((ra['best'] - rb['best']) / 100, 2),
            })
        events.sort(key=lambda e: (e['gender'], e['sort'], e['event']))

        return Response({'a': summary(championship), 'b': summary(other), 'events': events})

    @staticmethod
    def _format_time(cs):
        if not cs:
            return ''
        minutes = cs // 6000
        seconds = (cs % 6000) // 100
        centis = cs % 100
        if minutes:
            return f'{minutes}:{seconds:02d}.{centis:02d}'
        return f'{seconds}.{centis:02d}'

    @action(detail=True, methods=['get'], url_path='results-by-swimmer')
    def results_by_swimmer(self, request, pk=None):
        """List swimmers in this championship with result counts and nationality."""
        from django.db.models import Count
        championship = self.get_object()
        rows = (
            championship.results
            .filter(swimmer__is_relay_team=False)
            .values(
                'swimmer_id', 'swimmer__name', 'swimmer__sex',
                'nationality__code', 'nationality__name',
                'nationality__region',
            )
            .annotate(results_count=Count('id'))
            .order_by('nationality__region', 'swimmer__name')
        )
        data = []
        for r in rows:
            data.append({
                'swimmer_id': r['swimmer_id'],
                'name': r['swimmer__name'],
                'sex': r['swimmer__sex'],
                'nationality_code': r['nationality__code'],
                'nationality': r['nationality__name'],
                'region': r['nationality__region'],
                'results_count': r['results_count'],
                'is_arab': r['nationality__region'] in ('ARAB', 'GCC'),
            })
        return Response(data)

    @staticmethod
    def _record_breaks(championship):
        """The one definition of "records broken at this meet", shared by
        the Records tab (records-broken) and the Overview/Home counters
        (quick-stats) so the two can never disagree.

        Returns ({(scope, event_id, gender, *national_id): (result, old_cs)},
        pre-meet results queryset)."""
        from django.db.models import Min
        pool = championship.pool

        meet_rows = list(
            championship.results
            .filter(is_hc=False, time_centiseconds__gt=0,
                    nationality__isnull=False)
            .select_related('swimmer', 'swimmer__nationality', 'nationality', 'event')
        )
        if not meet_rows:
            return {}, Result.objects.none()

        def gender_key(r):
            # Mixed relays carry one placeholder swimmer whose sex is
            # arbitrary — group them under 'X' via the event name.
            if r.event.is_relay and 'mixed' in r.event.name.lower():
                return 'X'
            return r.swimmer.sex

        # Best swim of the meet per (scope-eligible group, event, gender)
        event_ids = {r.event_id for r in meet_rows}

        prev = Result.objects.filter(
            championship__pool=pool, is_hc=False, time_centiseconds__gt=0,
            championship__date__lt=championship.date,
            event_id__in=event_ids,
            nationality__region__in=['ARAB', 'GCC'],
        ).exclude(championship=championship)

        # Pre-meet bests per scope
        def best_map(qs, extra=()):
            rows = qs.values('event_id', 'swimmer__sex', *extra).annotate(
                best=Min('time_centiseconds'))
            return {tuple(r[k] for k in ('event_id', 'swimmer__sex', *extra)): r['best']
                    for r in rows}

        arab_best = best_map(prev)
        gcc_best = best_map(prev.filter(nationality__region='GCC'))
        national_best = best_map(prev, extra=('nationality_id',))

        # Meet's best breaking swim per (scope, event, gender)
        best_break = {}
        for r in meet_rows:
            region = (r.nationality or r.swimmer.nationality).region
            g = gender_key(r)
            sexes = ('M', 'F') if g == 'X' else (g,)

            def check(scope, table, key_extra=()):
                # A mixed relay competes against pre-meet bests of either
                # sex grouping (older data may store either placeholder sex)
                prevs = [table.get((r.event_id, s, *key_extra)) for s in sexes]
                prevs = [p for p in prevs if p is not None]
                if not prevs:
                    return
                old = min(prevs)
                if r.time_centiseconds >= old:
                    return
                k = (scope, r.event_id, g, *key_extra)
                cur = best_break.get(k)
                if cur is None or r.time_centiseconds < cur[0].time_centiseconds:
                    best_break[k] = (r, old)

            if region in ('ARAB', 'GCC'):
                check('arab', arab_best)
                if region == 'GCC':
                    check('gcc', gcc_best)
            check('national', national_best,
                  key_extra=(r.nationality_id or r.swimmer.nationality_id,))

        return best_break, prev

    @action(detail=True, methods=['get'], url_path='records-broken')
    def records_broken(self, request, pk=None):
        """Records broken during this meet, computed from existing data.

        For every scope (arab / gcc / national per country), compare the
        fastest swim of the meet per event+gender against the best time
        recorded before the meet (same pool, OPEN age). A record is
        "broken" only when a strictly faster swim beats an existing
        pre-meet best — first-ever times are not listed. When several
        swimmers beat the old record, the fastest (the record at meet
        end) is shown.
        """
        championship = self.get_object()
        best_break, prev = self._record_breaks(championship)
        if not best_break:
            return Response([])

        # Resolve previous holders and build the payload
        def fmt(cs):
            m, s, c = cs // 6000, (cs % 6000) // 100, cs % 100
            return f'{m}:{s:02d}.{c:02d}' if m else f'{s}.{c:02d}'

        out = []
        for (scope, event_id, g, *extra), (r, old) in best_break.items():
            holder_qs = prev.filter(event_id=event_id, time_centiseconds=old)
            if g != 'X':
                holder_qs = holder_qs.filter(swimmer__sex=g)
            if scope == 'gcc':
                holder_qs = holder_qs.filter(nationality__region='GCC')
            elif scope == 'national':
                holder_qs = holder_qs.filter(nationality_id=extra[0])
            holder = (holder_qs.select_related('swimmer', 'swimmer__nationality', 'nationality', 'championship')
                      .order_by('championship__date').first())
            nat = r.nationality or r.swimmer.nationality
            # Arab-only toggle: drop breaks set by a non-Arab/GCC nation
            # (e.g. a foreign guest breaking their own national record).
            if _wants_arab(request) and not (nat and nat.region in _ARAB_REGIONS):
                continue
            out.append({
                'scope': scope,
                'country': nat.name if scope == 'national' else '',
                'country_code': nat.code if scope == 'national' else '',
                'event_id': event_id,
                'event_name': r.event.name,
                'event_sort_order': r.event.sort_order,
                'event_distance': r.event.distance,
                'is_relay': r.event.is_relay,
                'gender': g,
                'swimmer_id': r.swimmer_id,
                'swimmer_name': r.swimmer.name,
                'is_relay_team': r.swimmer.is_relay_team,
                'nationality_code': nat.code,
                'nationality_flag': nat.flag_url,
                'time': fmt(r.time_centiseconds),
                'time_centiseconds': r.time_centiseconds,
                'previous_time': fmt(old),
                'previous_time_centiseconds': old,
                'previous_holder': holder.swimmer.name if holder else '',
                'previous_holder_id': holder.swimmer_id if holder else None,
                'previous_meet': holder.championship.name if holder else '',
                'previous_date': holder.championship.date.isoformat() if holder else '',
                'improvement_centiseconds': old - r.time_centiseconds,
            })

        scope_order = {'arab': 0, 'gcc': 1, 'national': 2}
        out.sort(key=lambda x: (scope_order[x['scope']], x['country'],
                                x['gender'], x['event_sort_order'], x['event_distance']))
        return Response(out)

    @action(detail=True, methods=['post'], url_path='recompute-medals')
    def recompute_medals_action(self, request, pk=None):
        """Re-run country fixes and medal awarding for this championship.
        Lets admins apply importer post-processing fixes to meets that were
        imported before the fix existed."""
        championship = self.get_object()
        from teams.utils import apply_subclassification_country
        from medals.utils import recompute_medals
        from .categories import infer_blank_categories
        teams_updated = apply_subclassification_country(championship)
        categories_inferred = infer_blank_categories(championship)
        medal_count = recompute_medals(championship)
        return Response({'medals': medal_count, 'teams_updated': teams_updated,
                         'categories_inferred': categories_inferred})

    @action(detail=True, methods=['post'], url_path='bulk-delete-results')
    def bulk_delete_results(self, request, pk=None):
        """Delete all results for given swimmer_ids in this championship."""
        championship = self.get_object()
        swimmer_ids = request.data.get('swimmer_ids', [])
        if not swimmer_ids:
            return Response({'error': 'swimmer_ids required'}, status=400)
        from django.db import transaction
        qs = championship.results.filter(swimmer_id__in=swimmer_ids)
        count = qs.count()
        with transaction.atomic():
            # Medal.result is SET_NULL: deleting results would orphan their
            # medals into "manual" ones that recompute can never remove (and
            # that block re-awarding to the same swimmer/event).
            from medals.models import Medal
            Medal.objects.filter(result__in=qs).delete()
            qs.delete()
            # Recompute medals after cleanup
            from medals.utils import recompute_medals
            recompute_medals(championship)
            # Clean up orphan swimmers
            from swimmers.models import Swimmer
            orphans = Swimmer.objects.filter(
                id__in=swimmer_ids,
                results__isnull=True,
                medals__isnull=True,
                records__isnull=True,
                hall_of_fame_entries__isnull=True,
            )
            orphans_deleted = orphans.count()
            orphans.delete()
            # Clubs whose swimmers were all removed must not linger as teams
            from teams.utils import cleanup_orphan_teams
            teams_deleted = cleanup_orphan_teams()
        return Response({
            'deleted_results': count,
            'deleted_orphan_swimmers': orphans_deleted,
            'deleted_orphan_teams': teams_deleted,
        })

    @action(detail=True, methods=['post'], url_path='bulk-delete-result-ids')
    def bulk_delete_result_ids(self, request, pk=None):
        """Delete specific results by their IDs."""
        championship = self.get_object()
        result_ids = request.data.get('result_ids', [])
        if not result_ids:
            return Response({'error': 'result_ids required'}, status=400)
        from django.db import transaction
        qs = championship.results.filter(id__in=result_ids)
        # Gather swimmer ids before deleting so we can check for orphans
        swimmer_ids = list(qs.values_list('swimmer_id', flat=True).distinct())
        count = qs.count()
        with transaction.atomic():
            # See bulk_delete_results: never orphan medals into manual ones.
            from medals.models import Medal
            Medal.objects.filter(result__in=qs).delete()
            qs.delete()
            from medals.utils import recompute_medals
            recompute_medals(championship)
            from swimmers.models import Swimmer
            orphans = Swimmer.objects.filter(
                id__in=swimmer_ids,
                results__isnull=True,
                medals__isnull=True,
                records__isnull=True,
                hall_of_fame_entries__isnull=True,
            )
            orphans_deleted = orphans.count()
            orphans.delete()
            from teams.utils import cleanup_orphan_teams
            teams_deleted = cleanup_orphan_teams()
        return Response({
            'deleted_results': count,
            'deleted_orphan_swimmers': orphans_deleted,
            'deleted_orphan_teams': teams_deleted,
        })

    @action(detail=True, methods=['get'], url_path='all-results')
    def all_results(self, request, pk=None):
        """All results for this championship, grouped by event+gender+round."""
        from importer.parsers.base import format_centiseconds
        championship = self.get_object()
        from django.db.models import Case, When, Value, IntegerField
        # DNS/DQ/DNF rows are stored with time 0 — push them after real swims
        results = championship.results.select_related(
            'swimmer', 'nationality', 'event'
        ).annotate(
            status_last=Case(When(time_centiseconds__lte=0, then=Value(1)),
                             default=Value(0), output_field=IntegerField())
        ).order_by('event__sort_order', 'event__distance', 'swimmer__sex', 'round_type',
                   'status_last', 'time_centiseconds')
        groups = {}
        for r in results:
            gender = r.swimmer.sex if r.swimmer else 'M'
            gender_label = {'M': 'Men', 'F': 'Women', 'X': 'Mixed'}.get(gender, gender)
            key = (r.event_id, gender, r.round_type or '')
            if key not in groups:
                round_label = r.round_type or 'Timed Finals'
                groups[key] = {
                    'event_id': r.event_id,
                    'event_name': r.event.name,
                    'gender': gender,
                    'gender_label': gender_label,
                    'round_type': r.round_type or '',
                    'round_label': round_label,
                    'label': f"{r.event.name} — {gender_label}" + (f" ({round_label})" if r.round_type else ''),
                    'results': [],
                }
            groups[key]['results'].append({
                'id': r.id,
                'swimmer_id': r.swimmer_id,
                'swimmer_name': r.swimmer.name if r.swimmer else '',
                'nationality_code': (r.nationality or r.swimmer.nationality).code if r.swimmer and (r.nationality or r.swimmer.nationality) else '',
                'nationality_name': (r.nationality or r.swimmer.nationality).name if r.swimmer and (r.nationality or r.swimmer.nationality) else '',
                'flag_url': (r.nationality or r.swimmer.nationality).flag_url if r.swimmer and (r.nationality or r.swimmer.nationality) else '',
                'team': r.team or '',
                'time': format_centiseconds(r.time_centiseconds),
                'time_centiseconds': r.time_centiseconds,
                'fina_points': r.fina_points,
                'category': r.category or '',
                'is_relay': r.swimmer.is_relay_team if r.swimmer else False,
                'splits': r.splits or [],
            })
        return Response(list(groups.values()))

    @action(detail=True, methods=['post'], url_path='swap-names')
    def swap_names(self, request, pk=None):
        """Swap first/last name order for every swimmer in this meet.

        This is the manual override for a meet the auto name-order detector
        (importer.services.detect_and_fix_name_order) got wrong or couldn't
        decide. It moves each swimmer's leading (family) token to the end and
        normalises to the site's "Given SURNAME" convention — regardless of
        the source casing, so all-caps meets ("EL KHOURY MARIE") are handled
        just like mixed-case ones. Clicking twice on a two-token name returns
        it to the original order (predictable toggle)."""
        from importer.services import normalize_swimmer_name
        championship = self.get_object()
        from swimmers.models import Swimmer
        qs = (Swimmer.objects
              .filter(is_relay_team=False,
                      results__championship_id=championship.id)
              .distinct())

        from importer.services import _is_surname_token

        def _surname_position(name):
            """Return 'leading', 'trailing', or None for the uppercase surname block."""
            tokens = (name or '').strip().split()
            if len(tokens) < 2:
                return None
            leading = 0
            for w in tokens:
                if _is_surname_token(w):
                    leading += 1
                else:
                    break
            trailing = 0
            for w in reversed(tokens):
                if _is_surname_token(w):
                    trailing += 1
                else:
                    break
            total = sum(1 for w in tokens if w.isupper() and len(w) > 1)
            if total == 0:
                return None
            if leading >= total and leading < len(tokens):
                return 'leading'
            if trailing >= total and trailing < len(tokens):
                return 'trailing'
            return None

        def do_swap(name):
            """Swap surname ↔ given name blocks."""
            tokens = (name or '').strip().split()
            if len(tokens) < 2:
                return None
            pos = _surname_position(name)
            if pos == 'trailing':
                trailing = 0
                for w in reversed(tokens):
                    if _is_surname_token(w):
                        trailing += 1
                    else:
                        break
                surname = tokens[-trailing:]
                given = tokens[:-trailing]
                return ' '.join([w.title() for w in surname] + [w.upper() for w in given])
            elif pos == 'leading':
                leading = 0
                for w in tokens:
                    if _is_surname_token(w):
                        leading += 1
                    else:
                        break
                surname = tokens[:leading]
                given = tokens[leading:]
                return ' '.join([w.title() for w in given] + [w.upper() for w in surname])
            return normalize_swimmer_name(' '.join(tokens[1:] + tokens[:1]))

        # Smart swap: only swap swimmers who are NEW to this meet (no
        # results in other championships). Pre-existing athletes were
        # matched by name and already have the correct name order —
        # swapping them would break them.
        from django.db.models import Count, Q
        all_swimmers = list(qs.annotate(
            meet_count=Count('results__championship', distinct=True)
        ))

        renamed = 0
        skipped_correct = 0
        dupes = []
        for swimmer in all_swimmers:
            name = (swimmer.name or '').strip()
            # Skip swimmers who exist in OTHER meets — they were
            # pre-existing with correct names
            if swimmer.meet_count > 1:
                skipped_correct += 1
                continue
            new_name = do_swap(name)
            if not new_name or new_name == name:
                continue
            twin = (Swimmer.objects
                    .filter(name__iexact=new_name, is_relay_team=False)
                    .exclude(id=swimmer.id).first())
            if twin:
                dupes.append({'id': swimmer.id, 'twin_id': twin.id, 'name': new_name})
            swimmer.name = new_name
            swimmer.save(update_fields=['name'])
            renamed += 1
        # Also swap relay leg names inside relay_swimmers JSON so they
        # match the individual swimmer profiles.
        relay_results = (Result.objects
                         .filter(championship=championship,
                                 relay_swimmers__isnull=False,
                                 event__is_relay=True))
        relay_legs_swapped = 0
        for r in relay_results:
            if not r.relay_swimmers:
                continue
            changed = False
            new_legs = []
            for leg in r.relay_swimmers:
                name = leg.get('name', '') if isinstance(leg, dict) else str(leg)
                new_name = do_swap(name) if name else name
                if new_name and new_name != name:
                    changed = True
                    relay_legs_swapped += 1
                if isinstance(leg, dict):
                    new_legs.append({**leg, 'name': new_name or name})
                else:
                    new_legs.append(new_name or name)
            if changed:
                r.relay_swimmers = new_legs
                r.save(update_fields=['relay_swimmers'])

        return Response({
            'renamed': renamed,
            'skipped_already_correct': skipped_correct,
            'relay_legs_swapped': relay_legs_swapped,
            'duplicates': dupes,
        })

    @action(detail=True, methods=['post'], url_path='quick-import',
            parser_classes=[MultiPartParser, FormParser])
    def quick_import(self, request, pk=None):
        """Quick-import results from a file directly into this championship.
        Auto-matches swimmers by name. Used for uploading heats in live mode."""
        import tempfile, os, threading
        from django.db import connection as db_conn

        championship = self.get_object()
        uploaded = request.FILES.get('file')
        if not uploaded:
            return Response({'error': 'file is required'}, status=400)

        from core.uploads import validate_import_file
        err = validate_import_file(uploaded)
        if err:
            return Response({'error': err}, status=400)

        # Save to temp file so the background thread can read it
        ext = os.path.splitext(uploaded.name)[1].lower()
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            for chunk in uploaded.chunks():
                tmp.write(chunk)
            tmp_path = tmp.name

        champ_id = championship.id

        # Step 1: Parse SYNCHRONOUSLY so the admin gets a real error message
        # right away (e.g. an Excel sheet missing name/time columns) instead
        # of a silent background failure that looks like "nothing happened".
        try:
            from importer.services import parse_file
            preview = parse_file(file_path=tmp_path)
            if isinstance(preview, list):
                preview = preview[0]
        except Exception as exc:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return Response({'error': f'Could not read this file: {exc}'}, status=400)

        stats = preview.get('stats', {})

        def run_import():
            db_conn.close()
            try:
                from importer.services import match_swimmers_preview, confirm_import

                # Step 2: Match swimmers — returns a list of match dicts
                matched = match_swimmers_preview(preview)

                # Step 3: Auto-decide all swimmers
                decisions = {}
                for m in matched:
                    name = m['parsed_name']
                    if m.get('matched_swimmer') and m['confidence'] >= 92:
                        decisions[name] = {'action': 'match', 'swimmer_id': m['matched_swimmer']['id']}
                    else:
                        decisions[name] = {'action': 'create'}
                # Also decide non-Arab swimmers (not in matched list) — create them
                for sw in preview.get('swimmers', []):
                    if sw['name'] not in decisions:
                        decisions[sw['name']] = {'action': 'create'}

                # Step 4: Import into existing championship
                confirm_import(preview, decisions, championship_id=champ_id)
            except Exception:
                import traceback
                traceback.print_exc()
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

        threading.Thread(target=run_import, daemon=True).start()
        return Response({
            'status': 'importing',
            'stats': stats,
            'message': (
                f"Parsed {stats.get('total_events', 0)} events / "
                f"{stats.get('total_results', 0)} results / "
                f"{stats.get('total_swimmers', 0)} swimmers — importing in the background. "
                'Refresh in a few seconds to see results.'
            ),
        })


class ResultViewSet(viewsets.ModelViewSet):
    queryset = Result.objects.select_related('swimmer', 'swimmer__nationality', 'nationality', 'championship', 'event')

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return ResultCreateSerializer
        return ResultSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        from core.permissions import is_admin
        # Never serve rows from an unpublished meet to a non-admin.
        if not is_admin(self.request.user):
            qs = qs.filter(championship__is_published=True)
        swimmer = self.request.query_params.get('swimmer')
        championship = self.request.query_params.get('championship')
        event = self.request.query_params.get('event')
        if swimmer:
            qs = qs.filter(swimmer_id=swimmer)
        if championship:
            qs = qs.filter(championship_id=championship)
        if event:
            qs = qs.filter(event_id=event)
        return qs

    def perform_create(self, serializer):
        # Any admin-created result is a manual edit and must survive re-imports.
        result = serializer.save(manually_edited=True)
        self._auto_fina(result)
        self._post_save(result)
        from core.audit import log_create
        log_create(result, self.request.user)

    def perform_update(self, serializer):
        # Any admin edit locks the result against being overwritten by a
        # later re-import of the same meet — manual edits always win.
        from core.audit import snapshot, log_update
        old_snapshot = snapshot(Result.objects.get(pk=serializer.instance.pk))
        result = serializer.save(manually_edited=True)
        self._auto_fina(result)
        self._post_save(result)
        result.refresh_from_db()
        log_update(result, old_snapshot, snapshot(result), self.request.user)

    @staticmethod
    def _auto_fina(result):
        """Calculate and save FINA points if not already set."""
        if result.time_centiseconds and result.time_centiseconds > 0:
            from importer.points import calculate_points
            gender = result.swimmer.sex if result.swimmer else 'M'
            pool = result.championship.pool if result.championship else 'LCM'
            pts = calculate_points(
                result.time_centiseconds,
                result.event.name,
                gender,
                pool,
            )
            if pts and pts > 0:
                result.fina_points = pts
                result.save(update_fields=['fina_points'])

    def perform_destroy(self, instance):
        from core.audit import log_delete
        log_delete(instance, self.request.user)
        championship = instance.championship
        # Delete this result's medals FIRST. Medal.result is SET_NULL, so a bare
        # instance.delete() would leave the medal with result=NULL, which
        # recompute_medals treats as a hand-entered (manual) medal: it survives
        # forever AND blocks re-awarding that swimmer/event. The bulk-delete
        # paths already do this; the single delete did not.
        from medals.models import Medal
        Medal.objects.filter(result=instance).delete()
        instance.delete()
        from medals.utils import recompute_medals
        recompute_medals(championship)

    @staticmethod
    def _post_save(result):
        """After creating or updating a result: recompute medals, check
        records, restamp nationality — so every manual edit reflects
        everywhere on the website."""
        from medals.utils import recompute_medals
        recompute_medals(result.championship)
        # First demote any record this swim used to hold but no longer earns
        # (time edited slower / to HC), handing the book to the real fastest
        # swim; then promote this swim if its new time beats a standing record.
        from records.sync import resync_result_records
        resync_result_records(result)
        from records.auto import check_and_update_records
        check_and_update_records(result)
        if result.swimmer.nationality_changes.exists():
            from swimmers.models import restamp_result_nationalities
            restamp_result_nationalities(result.swimmer)
