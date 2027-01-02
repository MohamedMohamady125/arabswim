"""Deterministic report catalogue — Phase 0 of the boss's Reports spec.

The spec is 10 sections / 98 reports, each a FIXED query + filter set (no AI,
no free-text). This module is the single source of truth:

* ``SECTIONS``  — the 10 sections the wizard shows in step 1.
* ``REPORTS``   — every seeded report: id, title, filter schema, runner.
* ``GET /reports/catalogue/``        — serialises the registry for the wizard.
* ``GET /reports/run/<section>/<id>/`` — validates filters, runs the query,
  returns ``{rows, columns, meta}`` where meta carries source / coverage /
  update date (hard requirement, deck page 10).

Every runner reuses the deterministic helpers in ``views`` (``_filtered_results``
etc.) so the numbers stay identical to the rest of the analytics endpoints.
"""
from django.db.models import Count, F, Max, Min
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import Event
from records.models import Record

from .views import (_filtered_results, _filtered_medals, _fmt_time, _limit,
                    _int_param)


# ── helpers ──────────────────────────────────────────────────────────────────

def _parse_time_to_cs(v):
    """'25.50' or '1:02.30' → centiseconds. None if blank/unparseable."""
    if v in (None, ''):
        return None
    s = str(v).strip()
    try:
        if ':' in s:
            mins, rest = s.split(':', 1)
            return int(mins) * 6000 + int(round(float(rest) * 100))
        return int(round(float(s) * 100))
    except (ValueError, TypeError):
        return None


def _span(a, b):
    if not a or not b:
        return 'No data in range'
    return f'{a.isoformat()} → {b.isoformat()}'


def _meta_results(qs, source='Arab Swim results database'):
    """source / coverage period / update date from a results queryset."""
    agg = qs.aggregate(a=Min('championship__date'), b=Max('championship__date'))
    return {'source': source, 'coverage': _span(agg['a'], agg['b']),
            'updated': agg['b'].isoformat() if agg['b'] else None}


def _meta_records(qs, source='Arab Swim records archive'):
    agg = qs.aggregate(a=Min('result_date'), b=Max('result_date'))
    return {'source': source, 'coverage': _span(agg['a'], agg['b']),
            'updated': agg['b'].isoformat() if agg['b'] else None}


def _nat(r):
    return r.nationality or r.swimmer.nationality


# ── column shorthands ─────────────────────────────────────────────────────────
C_SWIMMER = {'key': 'swimmer', 'label': 'Swimmer'}
C_COUNTRY = {'key': 'country', 'label': 'Country', 'type': 'country'}
C_TIME = {'key': 'time', 'label': 'Time', 'align': 'time'}
C_FINA = {'key': 'fina', 'label': 'FINA', 'align': 'num'}
C_AGE = {'key': 'age', 'label': 'Age', 'align': 'num'}
C_MEET = {'key': 'meet', 'label': 'Meet'}
C_DATE = {'key': 'date', 'label': 'Date', 'type': 'date'}
C_EVENT = {'key': 'event', 'label': 'Event'}


# ── runners: return (rows, columns, meta) ─────────────────────────────────────

def _r_ranking_fastest(request):
    """Ranking → fastest performances in a chosen event, or — with no event
    picked — the strongest swims overall, ranked by FINA points (raw times
    are not comparable across events)."""
    all_events = _int_param(request.query_params, 'event') is None
    qs = (_filtered_results(request).filter(swimmer__is_relay_team=False)
          .select_related('swimmer', 'swimmer__nationality', 'event',
                          'championship', 'nationality'))
    if all_events:
        qs = qs.filter(fina_points__isnull=False).order_by('-fina_points',
                                                           'time_centiseconds')
    else:
        qs = qs.order_by('time_centiseconds')
    dedup = request.query_params.get('best_per_swimmer') in ('1', 'true')
    rows, seen = [], set()
    for r in qs.iterator(chunk_size=2000):
        if dedup:
            if r.swimmer_id in seen:
                continue
            seen.add(r.swimmer_id)
        nat = _nat(r)
        row = {
            'swimmer': r.swimmer.name, 'swimmer_id': r.swimmer_id,
            'country': nat.name if nat else None,
            'country_code': nat.code if nat else None,
            'time': _fmt_time(r.time_centiseconds), 'fina': r.fina_points,
            'age': r.age_at_competition, 'meet': r.championship.name,
            'date': r.championship.date,
        }
        if all_events:
            row['event'] = r.event.name
        rows.append(row)
        if len(rows) >= _limit(request):
            break
    cols = ([C_SWIMMER, C_COUNTRY, C_EVENT, C_TIME, C_FINA, C_AGE, C_MEET, C_DATE]
            if all_events else
            [C_SWIMMER, C_COUNTRY, C_TIME, C_FINA, C_AGE, C_MEET, C_DATE])
    return rows, cols, _meta_results(qs)


def _r_records_standing(request):
    """Records → records standing as of a selected date (default: today).

    The standing record for an (event, type, pool) scope on a date is the
    record-setting swim with the latest result_date on or before that date.
    """
    p = request.query_params
    qs = Record.objects.select_related('swimmer', 'swimmer__nationality',
                                       'event', 'country')
    if p.get('as_of'):
        qs = qs.filter(result_date__lte=p['as_of'])
    if p.get('record_type'):
        qs = qs.filter(record_type=p['record_type'].upper())
    # classification narrows through the record's source swim; manually added
    # records without a linked result have no meet and drop out of the scope
    if _int_param(p, 'classification') is not None:
        qs = qs.filter(result__championship__classification_id=_int_param(p, 'classification'))
    if _int_param(p, 'sub_classification') is not None:
        qs = qs.filter(result__championship__sub_classification_id=_int_param(p, 'sub_classification'))
    if _int_param(p, 'championship') is not None:
        qs = qs.filter(result__championship_id=_int_param(p, 'championship'))
    if p.get('pool'):
        qs = qs.filter(pool=p['pool'])
    if _int_param(p, 'event') is not None:
        qs = qs.filter(event_id=_int_param(p, 'event'))
    if p.get('gender'):
        qs = qs.filter(swimmer__sex=p['gender'])
    if p.get('country'):
        c = p['country'].upper()
        from django.db.models import Q
        qs = qs.filter(Q(country__code=c) |
                       Q(country__isnull=True, swimmer__nationality__code=c))
    # latest record-setting date per (event, type, pool) scope = standing mark
    latest = (qs.values('event_id', 'record_type', 'pool')
              .annotate(d=Max('result_date')))
    keep = {(x['event_id'], x['record_type'], x['pool']): x['d'] for x in latest}
    rows = []
    for r in qs.order_by('event__sort_order', 'event__distance', 'record_type'):
        if keep.get((r.event_id, r.record_type, r.pool)) != r.result_date:
            continue
        nat = r.country or r.swimmer.nationality
        rows.append({
            'event': r.event.name, 'type': r.get_record_type_display(),
            'pool': r.pool, 'swimmer': r.swimmer.name,
            'swimmer_id': r.swimmer_id,
            'country': nat.name if nat else None,
            'country_code': nat.code if nat else None,
            'time': _fmt_time(r.time_centiseconds), 'date': r.result_date,
        })
        if len(rows) >= _limit(request):
            break
    cols = [C_EVENT, {'key': 'type', 'label': 'Level'},
            {'key': 'pool', 'label': 'Course'}, C_SWIMMER, C_COUNTRY,
            C_TIME, C_DATE]
    return rows, cols, _meta_records(qs)


def _medal_rows(qs, key, name_expr, order):
    return (qs.values(key, **name_expr)
            .annotate(gold=Count('id', filter=_mq('GOLD')),
                      silver=Count('id', filter=_mq('SILVER')),
                      bronze=Count('id', filter=_mq('BRONZE')),
                      total=Count('id'))
            .order_by(*order))


def _mq(kind):
    from django.db.models import Q
    return Q(medal_type=kind)


def _r_medals_decorated(request):
    """Medals → most decorated swimmers."""
    qs = _filtered_medals(request).filter(swimmer__is_relay_team=False)
    rows = _medal_rows(qs, 'swimmer_id',
                       {'name': F('swimmer__name'),
                        'cc': F('swimmer__nationality__code'),
                        'cn': F('swimmer__nationality__name')},
                       ('-gold', '-silver', '-bronze'))[:_limit(request)]
    out = [{'swimmer': r['name'], 'swimmer_id': r['swimmer_id'],
            'country': r['cn'], 'country_code': r['cc'],
            'gold': r['gold'], 'silver': r['silver'], 'bronze': r['bronze'],
            'total': r['total']} for r in rows]
    cols = [C_SWIMMER, C_COUNTRY,
            {'key': 'gold', 'label': 'G', 'align': 'num'},
            {'key': 'silver', 'label': 'S', 'align': 'num'},
            {'key': 'bronze', 'label': 'B', 'align': 'num'},
            {'key': 'total', 'label': 'Total', 'align': 'num'}]
    return out, cols, _meta_medals(request)


def _r_medals_country(request):
    """Medals → medal table by country."""
    qs = _filtered_medals(request).filter(nationality__isnull=False)
    rows = _medal_rows(qs, 'nationality_id',
                       {'name': F('nationality__name'),
                        'cc': F('nationality__code')},
                       ('-gold', '-silver', '-bronze'))[:_limit(request)]
    out = [{'country': r['name'], 'country_code': r['cc'], 'gold': r['gold'],
            'silver': r['silver'], 'bronze': r['bronze'], 'total': r['total']}
           for r in rows]
    cols = [C_COUNTRY,
            {'key': 'gold', 'label': 'G', 'align': 'num'},
            {'key': 'silver', 'label': 'S', 'align': 'num'},
            {'key': 'bronze', 'label': 'B', 'align': 'num'},
            {'key': 'total', 'label': 'Total', 'align': 'num'}]
    return out, cols, _meta_medals(request)


def _meta_medals(request):
    return _meta_results(_filtered_results(request),
                         source='Arab Swim medals database')


def _r_participation_recap(request):
    """Participation → championship recap (per-country breakdown for a meet)."""
    qs = _filtered_results(request).filter(swimmer__is_relay_team=False,
                                           nationality__isnull=False)
    rows = (qs.values('nationality_id', name=F('nationality__name'),
                      cc=F('nationality__code'))
            .annotate(swimmers=Count('swimmer_id', distinct=True),
                      results=Count('id'), best_fina=Max('fina_points'))
            .order_by('-swimmers'))[:_limit(request)]
    out = [{'country': r['name'], 'country_code': r['cc'],
            'swimmers': r['swimmers'], 'results': r['results'],
            'best_fina': r['best_fina']} for r in rows]
    cols = [C_COUNTRY,
            {'key': 'swimmers', 'label': 'Swimmers', 'align': 'num'},
            {'key': 'results', 'label': 'Swims', 'align': 'num'},
            {'key': 'best_fina', 'label': 'Best FINA', 'align': 'num'}]
    return out, cols, _meta_results(qs)


def _r_age_extremes(request):
    """Age → youngest and oldest competitors (each swimmer's youngest age)."""
    qs = _filtered_results(request).filter(
        swimmer__is_relay_team=False, age_at_competition__isnull=False)
    base = (qs.values('swimmer_id', name=F('swimmer__name'),
                      cc=F('swimmer__nationality__code'),
                      cn=F('swimmer__nationality__name'),
                      g=F('swimmer__sex'))
            .annotate(age=Min('age_at_competition')))
    n = _limit(request)
    youngest = list(base.order_by('age', 'name')[:n])
    oldest = list(base.order_by('-age', 'name')[:n])

    def row(r, band):
        return {'band': band, 'swimmer': r['name'], 'swimmer_id': r['swimmer_id'],
                'country': r['cn'], 'country_code': r['cc'],
                'gender': r['g'], 'age': r['age']}
    out = [row(r, 'Youngest') for r in youngest] + \
          [row(r, 'Oldest') for r in oldest]
    cols = [{'key': 'band', 'label': ''}, C_SWIMMER, C_COUNTRY,
            {'key': 'gender', 'label': 'Sex'}, C_AGE]
    return out, cols, _meta_results(qs)


def _r_performance_season_best(request):
    """Performance → season bests. Three shapes from the same query:
    * event chosen — the fastest time each season in that event;
    * no event, year chosen — that season's best time in EVERY event;
    * neither — each season's strongest swim by FINA points (times across
      different events aren't comparable, points are).
    """
    qs = (_filtered_results(request)
          .filter(swimmer__is_relay_team=False)
          .select_related('championship', 'swimmer', 'swimmer__nationality',
                          'nationality', 'event')
          .order_by('championship__date'))
    has_event = _int_param(request.query_params, 'event') is not None
    year = _int_param(request.query_params, 'year')

    def _row(r):
        nat = _nat(r)
        return {'swimmer': r.swimmer.name, 'swimmer_id': r.swimmer_id,
                'country': nat.name if nat else None,
                'country_code': nat.code if nat else None,
                'time': _fmt_time(r.time_centiseconds),
                'fina': r.fina_points, 'meet': r.championship.name,
                'date': r.championship.date}

    if not has_event and year is not None:
        # One season, every event: the year's best time per event.
        best = {}
        for r in qs.iterator(chunk_size=2000):
            cur = best.get(r.event_id)
            if cur is None or r.time_centiseconds < cur.time_centiseconds:
                best[r.event_id] = r
        rows = [{'event': r.event.name, **_row(r)}
                for r in sorted(best.values(),
                                key=lambda x: (x.event.sort_order, x.event.distance))]
        cols = [C_EVENT, C_SWIMMER, C_COUNTRY, C_TIME, C_FINA, C_MEET, C_DATE]
        return rows, cols, _meta_results(qs)

    by_year = {}
    for r in qs.iterator(chunk_size=2000):
        y = r.championship.date.year
        cur = by_year.get(y)
        if has_event:
            better = cur is None or r.time_centiseconds < cur.time_centiseconds
        else:
            better = cur is None or (r.fina_points or 0) > (cur.fina_points or 0)
        if better:
            by_year[y] = r
    rows = []
    for y in sorted(by_year):
        r = by_year[y]
        row = {'season': y}
        if not has_event:
            row['event'] = r.event.name
        row.update(_row(r))
        rows.append(row)
    cols = ([{'key': 'season', 'label': 'Season', 'align': 'num'}]
            + ([] if has_event else [C_EVENT])
            + [C_SWIMMER, C_COUNTRY, C_TIME, C_FINA, C_MEET, C_DATE])
    return rows, cols, _meta_results(qs)


def _r_swimmers_profile(request):
    """Swimmers → swimmer profile (best time per event)."""
    qs = (_filtered_results(request)
          .select_related('event', 'championship'))
    sid = _int_param(request.query_params, 'swimmer')
    if sid is not None:
        qs = qs.filter(swimmer_id=sid)
    best = {}
    for r in qs.iterator(chunk_size=2000):
        cur = best.get(r.event_id)
        if cur is None or r.time_centiseconds < cur.time_centiseconds:
            best[r.event_id] = r
    rows = []
    for r in sorted(best.values(),
                    key=lambda x: (x.event.sort_order, x.event.distance)):
        rows.append({'event': r.event.name, 'time': _fmt_time(r.time_centiseconds),
                     'fina': r.fina_points, 'age': r.age_at_competition,
                     'meet': r.championship.name, 'date': r.championship.date})
    cols = [C_EVENT, C_TIME, C_FINA, C_AGE, C_MEET, C_DATE]
    meta = _meta_results(qs)
    # the answer renders as a summary card, so it carries who the swimmer is
    if sid is not None:
        from swimmers.models import Swimmer
        s = Swimmer.objects.select_related('nationality').filter(pk=sid).first()
        if s:
            from medals.models import Medal
            med = dict(Medal.objects.filter(swimmer_id=sid)
                       .values_list('medal_type').annotate(n=Count('id')))
            meta['swimmer'] = {
                'id': s.id, 'name': s.name, 'sex': s.sex, 'club': s.club,
                'birth_year': s.birth_year or (s.date_of_birth.year if s.date_of_birth else None),
                'country': s.nationality.name if s.nationality else None,
                'country_code': s.nationality.code if s.nationality else None,
                'photo': s.photo.url if s.photo else None,
                'medals': {'gold': med.get('GOLD', 0), 'silver': med.get('SILVER', 0),
                           'bronze': med.get('BRONZE', 0)},
            }
    return rows, cols, meta


def _barrier_qs(request):
    cs = _parse_time_to_cs(request.query_params.get('barrier'))
    qs = _filtered_results(request).filter(swimmer__is_relay_team=False)
    if cs:
        qs = qs.filter(time_centiseconds__lte=cs)
    return qs


def _r_most_under_barrier(request):
    """Most → swimmers with the most swims under a time barrier."""
    qs = _barrier_qs(request)
    rows = (qs.values('swimmer_id', name=F('swimmer__name'),
                      cc=F('swimmer__nationality__code'),
                      cn=F('swimmer__nationality__name'))
            .annotate(swims=Count('id'), best=Min('time_centiseconds'))
            .order_by('-swims', 'best'))[:_limit(request)]
    out = [{'swimmer': r['name'], 'swimmer_id': r['swimmer_id'],
            'country': r['cn'], 'country_code': r['cc'],
            'swims': r['swims'], 'best': _fmt_time(r['best'])} for r in rows]
    cols = [C_SWIMMER, C_COUNTRY,
            {'key': 'swims', 'label': 'Swims under', 'align': 'num'},
            {'key': 'best', 'label': 'Best', 'align': 'time'}]
    return out, cols, _meta_results(qs)


def _r_last_under_barrier(request):
    """Last → most recent swims under a time barrier."""
    qs = (_barrier_qs(request)
          .select_related('swimmer', 'swimmer__nationality', 'championship',
                          'nationality')
          .order_by('-championship__date', 'time_centiseconds'))
    rows = []
    for r in qs.iterator(chunk_size=2000):
        nat = _nat(r)
        rows.append({'date': r.championship.date, 'swimmer': r.swimmer.name,
                     'swimmer_id': r.swimmer_id,
                     'country': nat.name if nat else None,
                     'country_code': nat.code if nat else None,
                     'time': _fmt_time(r.time_centiseconds),
                     'meet': r.championship.name})
        if len(rows) >= _limit(request):
            break
    cols = [C_DATE, C_SWIMMER, C_COUNTRY, C_TIME, C_MEET]
    return rows, cols, _meta_results(qs)


def _r_first_under_barrier(request):
    """First → the first time each swimmer went under a time barrier."""
    qs = (_barrier_qs(request)
          .select_related('swimmer', 'swimmer__nationality', 'championship',
                          'nationality')
          .order_by('championship__date', 'time_centiseconds'))
    rows, seen = [], set()
    for r in qs.iterator(chunk_size=2000):
        if r.swimmer_id in seen:
            continue
        seen.add(r.swimmer_id)
        nat = _nat(r)
        rows.append({'date': r.championship.date, 'swimmer': r.swimmer.name,
                     'swimmer_id': r.swimmer_id,
                     'country': nat.name if nat else None,
                     'country_code': nat.code if nat else None,
                     'time': _fmt_time(r.time_centiseconds),
                     'meet': r.championship.name})
        if len(rows) >= _limit(request):
            break
    cols = [C_DATE, C_SWIMMER, C_COUNTRY, C_TIME, C_MEET]
    return rows, cols, _meta_results(qs)


# ── filter-schema shorthands ──────────────────────────────────────────────────
def F_(key, label, type_, required=False, **extra):
    d = {'key': key, 'label': label, 'type': type_, 'required': required}
    d.update(extra)
    return d


F_EVENT = F_('event', 'Event', 'event')
F_POOL = F_('pool', 'Course', 'pool')
F_GENDER = F_('gender', 'Gender', 'gender')
F_COUNTRY = F_('country', 'Country', 'country')
F_CHAMPIONSHIP = F_('championship', 'Championship', 'championship')
F_LIMIT = F_('limit', 'Show', 'limit')
F_DATE_FROM = F_('date_from', 'From', 'date')
F_DATE_TO = F_('date_to', 'To', 'date')
F_AGE_MIN = F_('age_min', 'Min age', 'number')
F_AGE_MAX = F_('age_max', 'Max age', 'number')
F_BARRIER = F_('barrier', 'Time barrier (e.g. 25.50 or 1:02.30)', 'barrier',
               required=True)
# Meet classification pair. The shared _filtered_results/_filtered_medals
# helpers already honour both params, so every report built on them gets the
# narrowing for free; records narrow via their source result's championship.
F_CLASSIFICATION = F_('classification', 'Classification', 'classification')
F_SUBCLASS = F_('sub_classification', 'Sub-classification', 'sub_classification')
F_CLASS_PAIR = [F_CLASSIFICATION, F_SUBCLASS]


# ── the registry ──────────────────────────────────────────────────────────────
SECTIONS = [
    {'id': 'ranking', 'title': 'Ranking',
     'blurb': 'Fastest performances, ranked.'},
    {'id': 'records', 'title': 'Records',
     'blurb': 'Standing and historical records.'},
    {'id': 'medals', 'title': 'Medals',
     'blurb': 'Medal tallies by swimmer and country.'},
    {'id': 'participation', 'title': 'Participation',
     'blurb': 'Who competed, and how much.'},
    {'id': 'age', 'title': 'Age',
     'blurb': 'Youngest, oldest and age breakdowns.'},
    {'id': 'performance', 'title': 'Performance',
     'blurb': 'Progression and improvement over time.'},
    {'id': 'swimmers', 'title': 'Swimmers',
     'blurb': 'A single swimmer, in full.'},
    {'id': 'most', 'title': 'Most',
     'blurb': 'Who did something the most times.'},
    {'id': 'last', 'title': 'Last',
     'blurb': 'The most recent milestones.'},
    {'id': 'first', 'title': 'First',
     'blurb': 'The first milestones on record.'},
]

REPORTS = [
    {'section': 'ranking', 'id': 'fastest_in_event', 'render': 'table',
     'title': 'Fastest performances in an event',
     'desc': 'Rank every swim in one event from fastest to slowest — or leave '
             'the event open to rank the strongest swims overall by FINA points.',
     'filters': [F_EVENT, F_POOL, F_GENDER, F_COUNTRY,
                 F_CHAMPIONSHIP,
                 F_AGE_MIN, F_AGE_MAX, F_DATE_FROM, F_DATE_TO,
                 F_('best_per_swimmer', 'One row per swimmer', 'bool'),
                 F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_ranking_fastest},

    {'section': 'records', 'id': 'standing_on_date', 'render': 'table',
     'title': 'Standing records on a selected date',
     'desc': 'The record that was current on a given date, per event and level.',
     'filters': [F_('as_of', 'As of date', 'date'),
                 F_('record_type', 'Level', 'record_type'), F_POOL, F_GENDER,
                 F_EVENT, F_COUNTRY, F_CHAMPIONSHIP, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_records_standing},

    {'section': 'medals', 'id': 'most_decorated', 'render': 'table',
     'title': 'Most decorated swimmers',
     'desc': 'Swimmers ranked by golds, then silvers, then bronzes.',
     'filters': [F_COUNTRY, F_GENDER, F_POOL, F_EVENT, F_CHAMPIONSHIP,
                 F_DATE_FROM, F_DATE_TO, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_medals_decorated},

    {'section': 'medals', 'id': 'table_by_country', 'render': 'table',
     'title': 'Medal table by country',
     'desc': 'Gold / silver / bronze tally grouped by represented country.',
     'filters': [F_GENDER, F_POOL, F_EVENT, F_CHAMPIONSHIP,
                 F_DATE_FROM, F_DATE_TO, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_medals_country},

    {'section': 'participation', 'id': 'championship_recap', 'render': 'table',
     'title': 'Championship recap',
     'desc': 'Per-country participation for one championship.',
     'filters': [dict(F_CHAMPIONSHIP, required=True), F_GENDER, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_participation_recap},

    {'section': 'age', 'id': 'youngest_oldest', 'render': 'table',
     'title': 'Youngest and oldest competitors',
     'desc': 'The youngest and oldest swimmers in the selection.',
     'filters': [F_GENDER, F_COUNTRY, F_EVENT, F_POOL, F_CHAMPIONSHIP,
                 F_DATE_FROM, F_DATE_TO, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_age_extremes},

    {'section': 'performance', 'id': 'season_best', 'render': 'table',
     'title': 'Season-best progression',
     'desc': 'The fastest time swum each season in one event — leave the event '
             'open for each season\'s strongest swim by FINA points, or pick a '
             'year to see that season\'s best in every event.',
     'filters': [F_EVENT, F_('year', 'Season (year)', 'number'),
                 F_POOL, F_GENDER, F_COUNTRY, F_CHAMPIONSHIP,
                 *F_CLASS_PAIR],
     'runner': _r_performance_season_best},

    {'section': 'swimmers', 'id': 'profile', 'render': 'table',
     'title': 'Swimmer profile',
     'desc': 'Every event a swimmer has raced, with their best time in each.',
     'filters': [dict(F_('swimmer', 'Swimmer', 'swimmer'), required=True),
                 F_POOL, F_CHAMPIONSHIP,
                 *F_CLASS_PAIR],
     'runner': _r_swimmers_profile},

    {'section': 'most', 'id': 'swims_under_barrier', 'render': 'table',
     'title': 'Most swims under a time barrier',
     'desc': 'Who has gone under a target time the most times.',
     'filters': [dict(F_EVENT, required=True), F_BARRIER, F_POOL, F_GENDER,
                 F_COUNTRY, F_CHAMPIONSHIP, F_DATE_FROM, F_DATE_TO, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_most_under_barrier},

    {'section': 'last', 'id': 'recent_under_barrier', 'render': 'table',
     'title': 'Most recent swim under a time barrier',
     'desc': 'The latest swims to break a target time.',
     'filters': [dict(F_EVENT, required=True), F_BARRIER, F_POOL, F_GENDER,
                 F_COUNTRY, F_CHAMPIONSHIP, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_last_under_barrier},

    {'section': 'first', 'id': 'first_under_barrier', 'render': 'table',
     'title': 'First swimmer under a time barrier',
     'desc': 'The first time each swimmer broke a target time.',
     'filters': [dict(F_EVENT, required=True), F_BARRIER, F_POOL, F_GENDER,
                 F_COUNTRY, F_CHAMPIONSHIP, F_LIMIT,
                 *F_CLASS_PAIR],
     'runner': _r_first_under_barrier},
]

_INDEX = {(r['section'], r['id']): r for r in REPORTS}


def _public(report):
    """Report without its runner — safe to serialise."""
    return {k: v for k, v in report.items() if k != 'runner'}


@api_view(['GET'])
def catalogue(request):
    """The whole registry: sections + their reports + filter schemas."""
    by_section = {}
    for r in REPORTS:
        by_section.setdefault(r['section'], []).append(_public(r))
    sections = [dict(s, reports=by_section.get(s['id'], [])) for s in SECTIONS]
    return Response({'sections': sections})


@api_view(['GET'])
def run(request, section, report_id):
    """Validate filters against a report's schema, run it, return rows/columns/meta."""
    report = _INDEX.get((section, report_id))
    if not report:
        return Response({'error': 'Unknown report.'}, status=404)
    missing = [f['label'] for f in report['filters']
               if f.get('required')
               and request.query_params.get(f['key']) in (None, '')]
    if missing:
        return Response({'error': 'Missing required filter(s): '
                         + ', '.join(missing)}, status=400)
    rows, columns, meta = report['runner'](request)
    return Response({'report': _public(report), 'rows': rows,
                     'columns': columns, 'meta': meta})
