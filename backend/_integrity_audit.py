#!/usr/bin/env python3
"""READ-ONLY data-quality audit of the prod DB. Writes nothing.

Usage (from backend/):
    DATABASE_URL='<prod url>' DEBUG=True SECRET_KEY=audit \
        DJANGO_SETTINGS_MODULE=arabswim.settings .venv/bin/python -u _integrity_audit.py
"""
import os
import subprocess
from collections import defaultdict

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')

if 'DATABASE_URL' not in os.environ:
    kv = subprocess.check_output(
        ['railway', 'variables', '--service', 'Postgres', '--kv'],
        stderr=subprocess.DEVNULL, text=True)
    for line in kv.split('\n'):
        if line.startswith('DATABASE_PUBLIC_URL='):
            os.environ['DATABASE_URL'] = line.split('=', 1)[1]
            break

import django  # noqa: E402
django.setup()

from django.db.models import Count, Q, F  # noqa: E402
from core.models import Country, Event  # noqa: E402
from championships.models import Championship, Result  # noqa: E402
from swimmers.models import Swimmer  # noqa: E402
from teams.models import Team  # noqa: E402
from records.models import Record  # noqa: E402
from medals.models import Medal  # noqa: E402


def hdr(n, t):
    print(f'\n{"="*70}\n[{n}] {t}\n{"="*70}')


# ---- global counts ----
hdr(0, 'TOTALS')
print('Countries   :', Country.objects.count())
print('Championships:', Championship.objects.count())
print('Results     :', Result.objects.count())
print('Swimmers    :', Swimmer.objects.count())
print('Teams       :', Team.objects.count())
print('Records     :', Record.objects.count())
print('Medals      :', Medal.objects.count())


# ---- 1. orphan teams: 0 results referencing them (by name+country) AND 0 swimmers (by club+country) ----
hdr(1, 'ORPHAN TEAMS (0 results & 0 swimmers)')
# Results store team as a free string; swimmers store club as free string.
# Build name sets of teams that ARE referenced.
result_team_names = set(
    n.strip().casefold() for n in
    Result.objects.exclude(team='').values_list('team', flat=True).distinct()
    if n and n.strip())
swimmer_club_names = set(
    n.strip().casefold() for n in
    Swimmer.objects.exclude(club='').values_list('club', flat=True).distinct()
    if n and n.strip())
referenced = result_team_names | swimmer_club_names

orphans = []
for t in Team.objects.select_related('country'):
    key = (t.name or '').strip().casefold()
    if key not in referenced:
        orphans.append(t)
print('Orphan teams:', len(orphans))
by_country = defaultdict(int)
for t in orphans:
    by_country[t.country.name if t.country else '?'] += 1
for c, n in sorted(by_country.items(), key=lambda x: -x[1]):
    print(f'   {c}: {n}')
print('examples:')
for t in orphans[:5]:
    print(f'   id={t.id} "{t.name}" country={t.country.name if t.country else None} national={t.is_national_team}')


# ---- 2. duplicate swimmers: same casefold(name)+nationality (+ YoB variant) ----
hdr(2, 'DUPLICATE SWIMMERS')
name_nat = defaultdict(list)
name_nat_yob = defaultdict(list)
for s in Swimmer.objects.all().values('id', 'name', 'nationality_id',
                                      'birth_year', 'date_of_birth',
                                      'is_relay_team'):
    nm = ' '.join((s['name'] or '').split()).casefold()
    if not nm:
        continue
    yob = s['birth_year'] or (s['date_of_birth'].year if s['date_of_birth'] else None)
    name_nat[(nm, s['nationality_id'])].append(s['id'])
    name_nat_yob[(nm, s['nationality_id'], yob)].append(s['id'])

dup_nn = {k: v for k, v in name_nat.items() if len(v) > 1}
dup_nny = {k: v for k, v in name_nat_yob.items() if len(v) > 1}
redundant_nn = sum(len(v) - 1 for v in dup_nn.values())
redundant_nny = sum(len(v) - 1 for v in dup_nny.values())
print(f'Clusters by name+nationality          : {len(dup_nn)}  (redundant rows: {redundant_nn})')
print(f'Clusters by name+nationality+YoB(tight): {len(dup_nny)}  (redundant rows: {redundant_nny})')
print('top clusters by name+nationality:')
for k, v in sorted(dup_nn.items(), key=lambda x: -len(x[1]))[:5]:
    print(f'   "{k[0]}" nat={k[1]}  x{len(v)}  ids={v[:8]}')


# ---- 3. duplicate teams: same casefold(name)+country ----
hdr(3, 'DUPLICATE TEAMS (name+country)')
tkey = defaultdict(list)
for t in Team.objects.all().values('id', 'name', 'country_id'):
    nm = ' '.join((t['name'] or '').split()).casefold()
    tkey[(nm, t['country_id'])].append(t['id'])
dup_t = {k: v for k, v in tkey.items() if len(v) > 1}
print('Duplicate team clusters:', len(dup_t), ' redundant rows:',
      sum(len(v) - 1 for v in dup_t.values()))
for k, v in sorted(dup_t.items(), key=lambda x: -len(x[1]))[:5]:
    print(f'   "{k[0]}" country={k[1]}  ids={v}')


# ---- 4. championships with 0 results ----
hdr(4, 'CHAMPIONSHIPS WITH 0 RESULTS')
empty = (Championship.objects.annotate(n=Count('results'))
         .filter(n=0))
# split calendar-only / unpublished
empty_real = empty.filter(is_calendar_only=False, is_published=True)
print('Empty meets total     :', empty.count())
print('  calendar-only        :', empty.filter(is_calendar_only=True).count())
print('  unpublished          :', empty.filter(is_published=False).count())
print('  REAL (published,non-cal):', empty_real.count())
for c in empty_real.order_by('-date')[:6]:
    print(f'   id={c.id} "{c.name}" {c.date} country={c.country.name if c.country else None}')


# ---- 5. null/blank critical fields ----
hdr(5, 'NULL / BLANK CRITICAL FIELDS')
print('Swimmers nationality NULL     :', Swimmer.objects.filter(nationality__isnull=True).count())
print('Swimmers no YoB & no DOB      :',
      Swimmer.objects.filter(birth_year__isnull=True, date_of_birth__isnull=True).count())
print('   (excl relay placeholders)  :',
      Swimmer.objects.filter(birth_year__isnull=True, date_of_birth__isnull=True,
                             is_relay_team=False).count())
print('Swimmers blank name           :', Swimmer.objects.filter(Q(name='') | Q(name__isnull=True)).count())
print('Results time<=0               :', Result.objects.filter(time_centiseconds__lte=0).count())
print('Results blank team            :', Result.objects.filter(team='').count())
print('Championships date NULL       :', Championship.objects.filter(date__isnull=True).count())
# note: swimmer/event are non-null FKs so cannot be NULL at DB level
for s in Swimmer.objects.filter(nationality__isnull=True)[:3]:
    print(f'   nat-null swimmer id={s.id} "{s.name}"')
for r in Result.objects.filter(time_centiseconds__lte=0).select_related('swimmer', 'event')[:3]:
    print(f'   time<=0 result id={r.id} {r.swimmer.name} {r.event.name} cs={r.time_centiseconds}')


# ---- 6. pool/date anomalies ----
hdr(6, 'DATE ANOMALIES')
bad_range = Championship.objects.filter(end_date__isnull=False, end_date__lt=F('date'))
print('end_date before date          :', bad_range.count())
for c in bad_range[:5]:
    print(f'   id={c.id} "{c.name}" date={c.date} end={c.end_date}')
from datetime import date as _date
future = Championship.objects.filter(date__gt=_date.today(), is_calendar_only=False)
print('date in the future (non-cal)  :', future.count())

# impossible ages: age_at_competition negative or >80
bad_age = Result.objects.filter(Q(age_at_competition__lt=5) | Q(age_at_competition__gt=80)).exclude(age_at_competition__isnull=True)
print('age_at_competition <5 or >80  :', bad_age.count())
for r in bad_age.select_related('swimmer')[:3]:
    print(f'   result id={r.id} {r.swimmer.name} age={r.age_at_competition}')


# ---- 7. record / medal mismatches ----
hdr(7, 'RECORD / MEDAL MISMATCHES')
# records linked to a result (FK already enforces existence; SET_NULL on delete)
rec_null_result = Record.objects.filter(result__isnull=True).count()
print('Records with no linked result :', rec_null_result, '(of', Record.objects.count(), ')')
med_null_result = Medal.objects.filter(result__isnull=True).count()
print('Medals with no linked result  :', med_null_result, '(of', Medal.objects.count(), ')')
med_null_nat = Medal.objects.filter(nationality__isnull=True).count()
print('Medals with NULL nationality  :', med_null_nat)
# medal swimmer vs result swimmer mismatch (non-relay)
mism = 0
for m in Medal.objects.filter(result__isnull=False).select_related('result', 'event')[:200000]:
    if m.result and not m.event.is_relay and m.result.swimmer_id != m.swimmer_id:
        mism += 1
print('Medal.swimmer != result.swimmer (indiv, sampled):', mism)


# ---- 8. speed sanity: impossibly fast times per event ----
hdr(8, 'IMPOSSIBLY FAST TIMES')
# flag individual (non-relay) results faster than a plausible floor for the distance.
# floor ~ world-record-ish seconds; anything below is corrupt.
# centiseconds floors keyed by distance (very lenient, below = impossible)
floors = {50: 1900, 100: 4400, 200: 10000, 400: 21000,
          800: 44000, 1500: 85000}
fast = []
for r in (Result.objects.filter(time_centiseconds__gt=0)
          .select_related('event', 'swimmer')
          .exclude(event__is_relay=True)):
    d = r.event.distance
    f = floors.get(d)
    if f and r.time_centiseconds < f:
        fast.append(r)
print('Suspiciously fast individual results:', len(fast))
for r in fast[:6]:
    print(f'   id={r.id} {r.swimmer.name} {r.event.name} = {r.formatted_time}')

print('\nDONE.')
