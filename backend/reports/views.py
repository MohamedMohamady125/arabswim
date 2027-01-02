"""Cross-meet analytics for the public Reports page.

Every endpoint shares one filter vocabulary so the Arab Swim analytics
IG pages can slice the whole database any way they need:

    date_from / date_to   championship dates (YYYY-MM-DD)
    championship          single meet id
    classification        classification id
    country               ISO-3 code the swim was represented under
    host_country          ISO-3 code of the meet's host country
    team                  club name (case-insensitive substring)
    event                 event id
    pool                  LCM / SCM
    gender                M / F
    age_min / age_max     swimmer age at competition
    round                 Finals / Prelims / ...
    limit                 rows to return (default 50, max 500)

All read-only aggregations over indexed FKs — no new models.
"""
from django.db.models import Avg, Count, F, Max, Min, Q
from rest_framework.decorators import api_view
from rest_framework.response import Response

from core.models import Event
from championships.models import Result
from medals.models import Medal
from records.models import Record


def _limit(request, default=50, cap=500):
    try:
        return max(1, min(int(request.query_params.get('limit', default)), cap))
    except (TypeError, ValueError):
        return default


def _int_param(p, key):
    """Return an int query param, or None if absent/non-numeric."""
    val = p.get(key)
    if val in (None, ''):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _filtered_results(request):
    p = request.query_params
    qs = Result.objects.filter(time_centiseconds__gt=0, is_hc=False)
    if p.get('date_from'):
        qs = qs.filter(championship__date__gte=p['date_from'])
    if p.get('date_to'):
        qs = qs.filter(championship__date__lte=p['date_to'])
    if _int_param(p, 'championship') is not None:
        qs = qs.filter(championship_id=_int_param(p, 'championship'))
    if _int_param(p, 'classification') is not None:
        qs = qs.filter(championship__classification_id=_int_param(p, 'classification'))
    if _int_param(p, 'sub_classification') is not None:
        qs = qs.filter(championship__sub_classification_id=_int_param(p, 'sub_classification'))
    if p.get('country'):
        qs = qs.filter(nationality__code=p['country'].upper())
    elif not p.get('swimmer'):
        # "All countries" on the Reports page means every Arab country, never
        # foreign guests at hosted meets. The result's own nationality wins;
        # when it has none, the swimmer's nationality decides. A report about
        # one named swimmer is exempt, so a guest's own profile still works.
        qs = qs.filter(Q(nationality__region__in=('ARAB', 'GCC')) |
                       Q(nationality__isnull=True,
                         swimmer__nationality__region__in=('ARAB', 'GCC')))
    if p.get('host_country'):
        qs = qs.filter(championship__country__code=p['host_country'].upper())
    if p.get('team'):
        qs = qs.filter(team__icontains=p['team'])
    if _int_param(p, 'event') is not None:
        qs = qs.filter(event_id=_int_param(p, 'event'))
    if p.get('pool'):
        qs = qs.filter(championship__pool=p['pool'])
    if p.get('gender'):
        qs = qs.filter(swimmer__sex=p['gender'])
    if _int_param(p, 'age_min') is not None:
        qs = qs.filter(age_at_competition__gte=_int_param(p, 'age_min'))
    if _int_param(p, 'age_max') is not None:
        qs = qs.filter(age_at_competition__lte=_int_param(p, 'age_max'))
    if _int_param(p, 'year') is not None:
        qs = qs.filter(championship__date__year=_int_param(p, 'year'))
    if p.get('round'):
        qs = qs.filter(round_type=p['round'])
    if p.get('meet_category'):
        qs = qs.filter(championship__meet_category=p['meet_category'])
    if p.get('fina_min'):
        try:
            qs = qs.filter(fina_points__gte=int(p['fina_min']))
        except (TypeError, ValueError):
            pass
    return qs


def _filtered_medals(request):
    p = request.query_params
    qs = Medal.objects.all()
    if p.get('date_from'):
        qs = qs.filter(championship__date__gte=p['date_from'])
    if p.get('date_to'):
        qs = qs.filter(championship__date__lte=p['date_to'])
    if _int_param(p, 'championship') is not None:
        qs = qs.filter(championship_id=_int_param(p, 'championship'))
    if _int_param(p, 'classification') is not None:
        qs = qs.filter(championship__classification_id=_int_param(p, 'classification'))
    if _int_param(p, 'sub_classification') is not None:
        qs = qs.filter(championship__sub_classification_id=_int_param(p, 'sub_classification'))
    if p.get('country'):
        qs = qs.filter(nationality__code=p['country'].upper())
    else:
        # Same Arab-only default as _filtered_results above.
        qs = qs.filter(Q(nationality__region__in=('ARAB', 'GCC')) |
                       Q(nationality__isnull=True,
                         swimmer__nationality__region__in=('ARAB', 'GCC')))
    if p.get('host_country'):
        qs = qs.filter(championship__country__code=p['host_country'].upper())
    if p.get('team'):
        qs = qs.filter(result__team__icontains=p['team'])
    if _int_param(p, 'event') is not None:
        qs = qs.filter(event_id=_int_param(p, 'event'))
    if p.get('pool'):
        qs = qs.filter(championship__pool=p['pool'])
    if p.get('gender'):
        qs = qs.filter(swimmer__sex=p['gender'])
    if p.get('scope'):
        qs = qs.filter(scope=p['scope'].upper())
    if p.get('meet_category'):
        qs = qs.filter(championship__meet_category=p['meet_category'])
    return qs


@api_view(['GET'])
def overview(request):
    """Headline totals for the current filter selection."""
    rs = _filtered_results(request)
    individual = rs.filter(swimmer__is_relay_team=False)
    agg = individual.aggregate(
        results=Count('id'),
        swimmers=Count('swimmer_id', distinct=True),
        meets=Count('championship_id', distinct=True),
        clubs=Count('team', distinct=True, filter=~Q(team='')),
        countries=Count('nationality_id', distinct=True,
                        filter=Q(nationality__isnull=False)),
        events=Count('event_id', distinct=True),
        best_fina=Max('fina_points'),
        avg_fina=Avg('fina_points'),
        men=Count('swimmer_id', distinct=True, filter=Q(swimmer__sex='M')),
        women=Count('swimmer_id', distinct=True, filter=Q(swimmer__sex='F')),
        avg_age=Avg('age_at_competition'),
    )
    agg['medals'] = _filtered_medals(request).count()
    agg['avg_fina'] = round(agg['avg_fina']) if agg['avg_fina'] else None
    agg['avg_age'] = round(agg['avg_age'], 1) if agg['avg_age'] else None
    return Response(agg)


@api_view(['GET'])
def medal_table(request):
    """Medal tally grouped by country, club or swimmer (?group=...)."""
    group = request.query_params.get('group', 'country')
    qs = _filtered_medals(request)
    if group == 'club':
        qs = qs.exclude(result__team='').exclude(result__isnull=True)
        key, name_expr = 'result__team', {'name': F('result__team')}
    elif group == 'swimmer':
        qs = qs.filter(swimmer__is_relay_team=False)
        key = 'swimmer_id'
        name_expr = {'name': F('swimmer__name'),
                     'swimmer_id_': F('swimmer_id'),
                     'country_code': F('swimmer__nationality__code'),
                     'country_name': F('swimmer__nationality__name')}
    elif group == 'championship':
        key = 'championship_id'
        name_expr = {'name': F('championship__name'),
                     'championship_id_': F('championship_id'),
                     'date': F('championship__date'),
                     'pool': F('championship__pool')}
    else:  # country
        qs = qs.filter(nationality__isnull=False)
        key = 'nationality_id'
        name_expr = {'name': F('nationality__name'),
                     'country_code': F('nationality__code')}
    order = ('-date',) if group == 'championship' else ('-gold', '-silver', '-bronze')
    rows = (qs.values(key, **name_expr)
            .annotate(gold=Count('id', filter=Q(medal_type='GOLD')),
                      silver=Count('id', filter=Q(medal_type='SILVER')),
                      bronze=Count('id', filter=Q(medal_type='BRONZE')),
                      total=Count('id'))
            .order_by(*order))[:_limit(request)]
    out = []
    for r in rows:
        row = {'name': r['name'], 'gold': r['gold'], 'silver': r['silver'],
               'bronze': r['bronze'], 'total': r['total']}
        if 'country_code' in r:
            row['country_code'] = r['country_code']
        if 'country_name' in r:
            row['country_name'] = r['country_name']
        if 'swimmer_id_' in r:
            row['swimmer_id'] = r['swimmer_id_']
        if 'championship_id_' in r:
            row['championship_id'] = r['championship_id_']
            row['date'] = r['date']
            row['pool'] = r['pool']
        out.append(row)
    return Response(out)


def _time_row(r):
    nat = r.nationality or r.swimmer.nationality
    return {
        'swimmer_id': r.swimmer_id,
        'swimmer_name': r.swimmer.name,
        'country_code': nat.code if nat else None,
        'country_name': nat.name if nat else None,
        'event_id': r.event_id,
        'event_name': r.event.name,
        'time_centiseconds': r.time_centiseconds,
        'fina_points': r.fina_points,
        'age': r.age_at_competition,
        'team': r.team,
        'round': r.round_type,
        'championship_id': r.championship_id,
        'championship_name': r.championship.name,
        'date': r.championship.date,
        'pool': r.championship.pool,
    }


@api_view(['GET'])
def top_times(request):
    """Fastest swims. With ?event= the list is ordered by time; without an
    event, swims aren't comparable so it orders by FINA points instead.
    ?best_per_swimmer=1 keeps only each swimmer's best swim.
    ?per_event=1 returns the top N *of every event* (grouped breakdown)."""
    qs = (_filtered_results(request)
          .filter(swimmer__is_relay_team=False)
          .select_related('swimmer', 'swimmer__nationality', 'event',
                          'championship', 'nationality'))
    limit = _limit(request)
    dedup = request.query_params.get('best_per_swimmer') in ('1', 'true')
    if request.query_params.get('per_event') in ('1', 'true'):
        # Top N per event: a section of rows for every event with data.
        rows = []
        event_ids = list(qs.order_by().values_list('event_id', flat=True)
                         .distinct())
        for ev in Event.objects.filter(id__in=event_ids).order_by(
                'is_relay', 'stroke', 'distance'):
            sub = qs.filter(event_id=ev.id).order_by('time_centiseconds')
            seen, n = set(), 0
            for r in sub.iterator(chunk_size=500):
                if dedup:
                    if r.swimmer_id in seen:
                        continue
                    seen.add(r.swimmer_id)
                rows.append(_time_row(r))
                n += 1
                if n >= limit:
                    break
        return Response(rows)
    has_event = bool(request.query_params.get('event'))
    if has_event:
        qs = qs.order_by('time_centiseconds')
    else:
        qs = qs.exclude(fina_points__isnull=True).order_by('-fina_points')
    rows, seen = [], set()
    for r in qs.iterator(chunk_size=2000):
        if dedup:
            k = (r.swimmer_id, r.event_id) if not has_event else r.swimmer_id
            if k in seen:
                continue
            seen.add(k)
        rows.append(_time_row(r))
        if len(rows) >= limit:
            break
    return Response(rows)


@api_view(['GET'])
def participation(request):
    """Result / swimmer counts grouped by meet, club, country, event or swimmer."""
    group = request.query_params.get('group', 'meet')
    qs = _filtered_results(request).filter(swimmer__is_relay_team=False)
    if group == 'swimmer':
        # Busiest swimmers: swims, meets and events attended.
        rows = (qs.values('swimmer_id',
                          **{'name': F('swimmer__name'),
                             'country_code': F('swimmer__nationality__code')})
                .annotate(results=Count('id'),
                          meets=Count('championship_id', distinct=True),
                          events=Count('event_id', distinct=True),
                          best_fina=Max('fina_points'))
                .order_by('-results'))[:_limit(request)]
        return Response([{'name': r['name'], 'swimmer_id': r['swimmer_id'],
                          'country_code': r['country_code'],
                          'results': r['results'], 'meets': r['meets'],
                          'events': r['events'], 'best_fina': r['best_fina']}
                         for r in rows])
    key_map = {
        'meet': ('championship_id', {'name': F('championship__name'),
                                     'date': F('championship__date'),
                                     'pool': F('championship__pool')}),
        'club': ('team', {'name': F('team')}),
        'country': ('nationality_id', {'name': F('nationality__name'),
                                       'country_code': F('nationality__code')}),
        'event': ('event_id', {'name': F('event__name')}),
    }
    key, extra = key_map.get(group, key_map['meet'])
    if group == 'club':
        qs = qs.exclude(team='')
    if group == 'country':
        qs = qs.filter(nationality__isnull=False)
    rows = (qs.values(key, **extra)
            .annotate(results=Count('id'),
                      swimmers=Count('swimmer_id', distinct=True),
                      clubs=Count('team', distinct=True, filter=~Q(team='')),
                      best_fina=Max('fina_points'))
            .order_by('-swimmers'))[:_limit(request)]
    out = []
    for r in rows:
        row = {'name': r['name'], 'results': r['results'],
               'swimmers': r['swimmers'], 'clubs': r['clubs'],
               'best_fina': r['best_fina']}
        if group == 'meet':
            row.update(championship_id=r['championship_id'],
                       date=r['date'], pool=r['pool'])
        if 'country_code' in r:
            row['country_code'] = r['country_code']
        out.append(row)
    return Response(out)


@api_view(['GET'])
def records_report(request):
    """Record counts grouped by country, swimmer, event or record type.

    Extra filter: ?record_type=ARAB|NATIONAL|GCC|... — dates apply to the
    record's result_date; country matches the record's country (falling
    back to the swimmer's nationality for supra-national records).
    """
    p = request.query_params
    qs = Record.objects.all()
    if p.get('date_from'):
        qs = qs.filter(result_date__gte=p['date_from'])
    if p.get('date_to'):
        qs = qs.filter(result_date__lte=p['date_to'])
    if p.get('country'):
        c = p['country'].upper()
        qs = qs.filter(Q(country__code=c) |
                       Q(country__isnull=True, swimmer__nationality__code=c))
    if p.get('event'):
        qs = qs.filter(event_id=p['event'])
    if p.get('pool'):
        qs = qs.filter(pool=p['pool'])
    if p.get('gender'):
        qs = qs.filter(swimmer__sex=p['gender'])
    if p.get('record_type'):
        qs = qs.filter(record_type=p['record_type'].upper())

    group = p.get('group', 'swimmer')
    key_map = {
        'country': ('swimmer__nationality_id',
                    {'name': F('swimmer__nationality__name'),
                     'country_code': F('swimmer__nationality__code')}),
        'swimmer': ('swimmer_id',
                    {'name': F('swimmer__name'),
                     'country_code': F('swimmer__nationality__code')}),
        'event': ('event_id', {'name': F('event__name')}),
        'type': ('record_type', {'name': F('record_type')}),
    }
    key, extra = key_map.get(group, key_map['swimmer'])
    if group == 'country':
        qs = qs.filter(swimmer__nationality__isnull=False)
    rows = (qs.values(key, **extra)
            .annotate(records=Count('id'),
                      standing=Count('id', filter=Q(is_new=True)),
                      latest=Max('result_date'))
            .order_by('-records'))[:_limit(request)]
    out = []
    for r in rows:
        row = {'name': r['name'], 'records': r['records'],
               'standing': r['standing'], 'latest': r['latest']}
        if 'country_code' in r:
            row['country_code'] = r['country_code']
        if group == 'swimmer':
            row['swimmer_id'] = r['swimmer_id']
        out.append(row)
    return Response(out)


def _fmt_time(cs):
    """Centiseconds → 'M:SS.CC' / 'SS.CC'."""
    if not cs:
        return ''
    minutes = cs // 6000
    seconds = (cs % 6000) // 100
    centis = cs % 100
    if minutes:
        return f'{minutes}:{seconds:02d}.{centis:02d}'
    return f'{seconds}.{centis:02d}'


@api_view(['GET'])
def swimmer_report(request):
    """Everything about one swimmer: quick stats, best time per event, the
    meets they attended, and (when ?championship= is given) their results at
    that meet. ?swimmer= is required."""
    from swimmers.models import Swimmer
    sid = request.query_params.get('swimmer')
    if not sid:
        return Response({'error': 'swimmer is required'}, status=400)
    try:
        swimmer = Swimmer.objects.select_related('nationality').get(pk=sid)
    except (Swimmer.DoesNotExist, ValueError, TypeError):
        return Response({'error': 'swimmer not found'}, status=404)

    results = (Result.objects
               .filter(swimmer_id=sid, time_centiseconds__gt=0, is_hc=False)
               .select_related('event', 'championship', 'championship__country'))
    medals = Medal.objects.filter(swimmer_id=sid)
    magg = medals.aggregate(
        gold=Count('id', filter=Q(medal_type='GOLD')),
        silver=Count('id', filter=Q(medal_type='SILVER')),
        bronze=Count('id', filter=Q(medal_type='BRONZE')),
    )
    ragg = results.aggregate(
        results=Count('id'),
        meets=Count('championship_id', distinct=True),
        events=Count('event_id', distinct=True),
        best_fina=Max('fina_points'),
    )

    # Best time per event (one fastest swim per event).
    best_per_event = (results.values('event_id')
                      .annotate(best=Min('time_centiseconds')))
    best_times = []
    for entry in best_per_event:
        r = (results.filter(event_id=entry['event_id'],
                            time_centiseconds=entry['best'])
             .order_by('championship__date').first())
        if r:
            best_times.append({
                'event_id': r.event_id,
                'event_name': r.event.name,
                'event_sort_order': r.event.sort_order,
                'event_distance': r.event.distance,
                'time': r.formatted_time,
                'time_centiseconds': r.time_centiseconds,
                'fina_points': r.fina_points,
                'age': r.age_at_competition,
                'championship_id': r.championship_id,
                'championship_name': r.championship.name,
                'date': r.championship.date,
                'pool': r.championship.pool,
            })
    best_times.sort(key=lambda x: (x['event_sort_order'], x['event_distance']))

    # Meets attended (for the "choose championship" dropdown).
    champs = (results.values('championship_id',
                             name=F('championship__name'),
                             date=F('championship__date'),
                             pool=F('championship__pool'))
              .distinct().order_by('-date'))
    championships = [{'id': c['championship_id'], 'name': c['name'],
                     'date': c['date'], 'pool': c['pool']} for c in champs]

    # Results at a single chosen meet.
    results_in_championship = []
    cid = request.query_params.get('championship')
    if cid:
        for r in (results.filter(championship_id=cid)
                  .order_by('event__sort_order', 'event__distance')):
            results_in_championship.append({
                'event_id': r.event_id,
                'event_name': r.event.name,
                'time': r.formatted_time,
                'time_centiseconds': r.time_centiseconds,
                'fina_points': r.fina_points,
                'round': r.round_type,
                'age': r.age_at_competition,
            })

    nat = swimmer.nationality
    return Response({
        'swimmer': {
            'id': swimmer.id,
            'name': swimmer.name,
            'gender': swimmer.sex,
            'age': swimmer.age,
            'country_name': nat.name if nat else None,
            'country_code': nat.code if nat else None,
            'country_flag': nat.flag_url if nat else None,
        },
        'quick_stats': {
            'results': ragg['results'],
            'meets': ragg['meets'],
            'events': ragg['events'],
            'best_fina': ragg['best_fina'],
            'gold': magg['gold'],
            'silver': magg['silver'],
            'bronze': magg['bronze'],
            'medals': magg['gold'] + magg['silver'] + magg['bronze'],
        },
        'best_times': best_times,
        'championships': championships,
        'results_in_championship': results_in_championship,
    })


@api_view(['GET'])
def age_report(request):
    """Age of athletes: distribution (distinct swimmers + swims per age) plus a
    roster of swimmers with their age. Uses the shared result filters."""
    qs = _filtered_results(request).filter(
        swimmer__is_relay_team=False, age_at_competition__isnull=False)
    dist = (qs.values('age_at_competition')
            .annotate(swimmers=Count('swimmer_id', distinct=True),
                      results=Count('id'))
            .order_by('age_at_competition'))
    distribution = [{'age': d['age_at_competition'], 'swimmers': d['swimmers'],
                     'results': d['results']} for d in dist]
    # Roster: one row per swimmer with their (min) competition age.
    roster_rows = (qs.values('swimmer_id',
                             name=F('swimmer__name'),
                             country_code=F('swimmer__nationality__code'),
                             gender=F('swimmer__sex'))
                   .annotate(age=Min('age_at_competition'),
                             results=Count('id'))
                   .order_by('age', 'name'))[:_limit(request)]
    roster = [{'swimmer_id': r['swimmer_id'], 'name': r['name'],
               'country_code': r['country_code'], 'gender': r['gender'],
               'age': r['age'], 'results': r['results']} for r in roster_rows]
    return Response({'distribution': distribution, 'roster': roster})


@api_view(['GET'])
def improvement_report(request):
    """Biggest time drops: for each swimmer+event, best time in the baseline
    year (?year_from=) vs the comparison year (?year_to=); rank by largest
    improvement. All the shared result filters apply to both years."""
    p = request.query_params
    try:
        year_from = int(p.get('year_from'))
        year_to = int(p.get('year_to'))
    except (TypeError, ValueError):
        return Response({'error': 'year_from and year_to are required'},
                        status=400)
    base = _filtered_results(request).filter(swimmer__is_relay_team=False)

    def bests(year):
        rows = (base.filter(championship__date__year=year)
                .values('swimmer_id', 'event_id')
                .annotate(best=Min('time_centiseconds')))
        return {(r['swimmer_id'], r['event_id']): r['best'] for r in rows}

    b_from = bests(year_from)
    b_to = bests(year_to)
    common = set(b_from) & set(b_to)
    if not common:
        return Response([])

    # Resolve names/events for the swimmers/events involved.
    from swimmers.models import Swimmer
    swimmer_ids = {k[0] for k in common}
    event_ids = {k[1] for k in common}
    swimmers = {s.id: s for s in Swimmer.objects.select_related('nationality')
                .filter(id__in=swimmer_ids)}
    events = {e.id: e for e in Event.objects.filter(id__in=event_ids)}

    rows = []
    for (swid, evid) in common:
        from_cs, to_cs = b_from[(swid, evid)], b_to[(swid, evid)]
        drop = from_cs - to_cs
        if drop <= 0:
            continue
        s = swimmers.get(swid)
        e = events.get(evid)
        if not s or not e:
            continue
        nat = s.nationality
        rows.append({
            'swimmer_id': swid,
            'swimmer_name': s.name,
            'country_code': nat.code if nat else None,
            'gender': s.sex,
            'event_id': evid,
            'event_name': e.name,
            'from_time': _fmt_time(from_cs),
            'to_time': _fmt_time(to_cs),
            'drop_cs': drop,
            'drop_pct': round(drop / from_cs * 100, 2),
        })
    rows.sort(key=lambda r: r['drop_cs'], reverse=True)
    return Response(rows[:_limit(request)])


@api_view(['GET'])
def high_performance(request):
    """High-FINA swims, grouped by swimmer / country / club. ?fina_min= sets
    the floor (default 700). Country/club rows carry a best-FINA leaderboard;
    swimmer rows list each swimmer's single best high-FINA swim."""
    p = request.query_params
    try:
        floor = int(p.get('fina_min', 700))
    except (TypeError, ValueError):
        floor = 700
    group = p.get('group', 'swimmer')
    qs = (_filtered_results(request)
          .filter(swimmer__is_relay_team=False,
                  fina_points__isnull=False, fina_points__gte=floor)
          .select_related('swimmer', 'swimmer__nationality', 'event',
                          'championship', 'nationality'))
    if group == 'country':
        rows = (qs.filter(nationality__isnull=False)
                .values('nationality_id',
                        name=F('nationality__name'),
                        country_code=F('nationality__code'))
                .annotate(swims=Count('id'),
                          swimmers=Count('swimmer_id', distinct=True),
                          best_fina=Max('fina_points'))
                .order_by('-best_fina', '-swims'))[:_limit(request)]
        return Response([{'name': r['name'], 'country_code': r['country_code'],
                          'swims': r['swims'], 'swimmers': r['swimmers'],
                          'best_fina': r['best_fina']} for r in rows])
    if group == 'club':
        rows = (qs.exclude(team='')
                .values('team', name=F('team'))
                .annotate(swims=Count('id'),
                          swimmers=Count('swimmer_id', distinct=True),
                          best_fina=Max('fina_points'))
                .order_by('-best_fina', '-swims'))[:_limit(request)]
        return Response([{'name': r['name'], 'swims': r['swims'],
                          'swimmers': r['swimmers'],
                          'best_fina': r['best_fina']} for r in rows])
    # group == swimmer: each swimmer's single best high-FINA swim.
    qs = qs.order_by('-fina_points')
    rows, seen = [], set()
    for r in qs.iterator(chunk_size=2000):
        if r.swimmer_id in seen:
            continue
        seen.add(r.swimmer_id)
        rows.append(_time_row(r))
        if len(rows) >= _limit(request):
            break
    return Response(rows)
