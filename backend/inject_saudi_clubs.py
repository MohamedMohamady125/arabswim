#!/usr/bin/env python3
"""Backfill Result.team for imported Saudi meets from 'Saudi Results2.xlsx'.

The imported file had no club column; this companion file adds one. We match
each DB result to a file row by championship + swimmer name (case-insensitive)
+ exact time, then set team. A swimmer's club is also refreshed to the club
from their most recent Saudi meet (single-current-club rule).

Usage:
    DEBUG=True .venv/bin/python inject_saudi_clubs.py          # dry run
    DEBUG=True .venv/bin/python inject_saudi_clubs.py --fix    # apply
"""
import os, sys, subprocess
import pandas as pd

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')

kv = subprocess.check_output(
    ['railway', 'variables', '--service', 'Postgres', '--kv'],
    stderr=subprocess.DEVNULL, text=True)
for l in kv.split('\n'):
    if l.startswith('DATABASE_PUBLIC_URL='):
        os.environ['DATABASE_URL'] = l.split('=', 1)[1]
        break

import django  # noqa: E402
django.setup()

from importer.parsers.base import parse_time_to_centiseconds  # noqa: E402
from core.models import Country  # noqa: E402
from championships.models import Championship, Result  # noqa: E402
from swimmers.models import Swimmer  # noqa: E402

FIX = '--fix' in sys.argv
XLSX = '/Users/mohamedmohamady/arabswim/Saudi Results2.xlsx'


def cf(s):
    return ' '.join(str(s).split()).casefold()


def iso_date(v):
    d = pd.to_datetime(v, dayfirst=True, errors='coerce')
    return d.date().isoformat() if pd.notna(d) else ''


def pool_norm(v):
    s = str(v).upper()
    if 'SCM' in s or 'SHORT' in s or '25' in s:
        return 'SCM'
    return 'LCM'


# --- DB championship lookup: (name_cf, city_cf, date_iso, pool) -> id
ksa = Country.objects.get(name='Saudi Arabia')
champ_key = {}
dupe = 0
for c in Championship.objects.filter(country=ksa):
    k = (cf(c.name), cf(c.location), c.date.isoformat() if c.date else '', c.pool)
    if k in champ_key:
        dupe += 1
    champ_key[k] = c.id
print(f'DB Saudi championships: {len(champ_key)} keys (dupe keys: {dupe})')

# --- file club map: (champ_id, swimmer_name_cf, time_cs) -> club
df = pd.read_excel(XLSX, sheet_name='Individual')
print(f'file Individual rows: {len(df)}')
club_map = {}
unmatched_champ = {}
for row in df.itertuples(index=False):
    d = row._asdict() if hasattr(row, '_asdict') else None
    name = getattr(row, 'Swimmer Name', None)
    # itertuples renames cols with spaces; access by position via df iteration instead
    break

# column positions
cols = list(df.columns)
ci = {c: i for i, c in enumerate(cols)}
vals = df.values.tolist()
for r in vals:
    cname = r[ci['Championships Name']]
    city = r[ci['Meet City']]
    date = r[ci['Date']]
    pool = r[ci['Pool']]
    ckey = (cf(cname), cf(city), iso_date(date), pool_norm(pool))
    cid = champ_key.get(ckey)
    if cid is None:
        unmatched_champ[ckey] = unmatched_champ.get(ckey, 0) + 1
        continue
    club = r[ci['Club']]
    if club is None or str(club).strip() == '' or str(club).strip().lower() == 'nan':
        continue
    sname = r[ci['Swimmer Name']]
    tcs = parse_time_to_centiseconds(str(r[ci['Time']]))
    if not tcs:
        continue
    club_map[(cid, cf(sname), tcs)] = str(club).strip()

print(f'file club entries: {len(club_map)}')
if unmatched_champ:
    print(f'file rows under UNMATCHED championships: {sum(unmatched_champ.values())} '
          f'across {len(unmatched_champ)} champ keys')
    for k, n in sorted(unmatched_champ.items(), key=lambda x: -x[1])[:15]:
        print(f'   {n:>6}  {k}')

# --- match DB results
res = (Result.objects.filter(championship__country=ksa, is_relay=False)
       .select_related('swimmer'))
total = matched = already = 0
updates = []
misses = []
for rr in res.iterator(chunk_size=2000):
    total += 1
    k = (rr.championship_id, cf(rr.swimmer.name), rr.time_centiseconds)
    club = club_map.get(k)
    if club is None:
        misses.append(rr)
        continue
    matched += 1
    if (rr.team or '').strip() == club:
        already += 1
        continue
    updates.append((rr, club))

print(f'\nDB individual results: {total}')
print(f'  matched to a club:   {matched} ({100*matched/max(total,1):.1f}%)')
print(f'  already correct:     {already}')
print(f'  to update:           {len(updates)}')
print(f'  no match (misses):   {len(misses)}')
for rr in misses[:10]:
    print(f'     miss: champ={rr.championship_id} {rr.swimmer.name!r} t={rr.time_centiseconds}')

if not FIX:
    print('\nDRY RUN — pass --fix to write team on the matched results.')
    sys.exit(0)

from django.db import transaction  # noqa: E402
with transaction.atomic():
    for rr, club in updates:
        rr.team = club
        rr.save(update_fields=['team'])
print(f'\nAPPLIED: set team on {len(updates)} results.')

# refresh swimmer.club from most-recent Saudi meet
latest = {}
for rr in (Result.objects.filter(championship__country=ksa, is_relay=False)
           .exclude(team='').select_related('championship')
           .order_by('championship__date')):
    latest[rr.swimmer_id] = rr.team  # later (newer) overwrites
with transaction.atomic():
    n = 0
    for sid, club in latest.items():
        sw = Swimmer.objects.filter(id=sid).first()
        if sw and (sw.club or '') != club:
            sw.club = club
            sw.save(update_fields=['club'])
            n += 1
print(f'updated swimmer.club on {n} swimmers.')
