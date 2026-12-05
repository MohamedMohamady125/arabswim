#!/usr/bin/env python3
"""Compare the meets the Excel SHOULD produce vs what's actually in the DB.

Uses the importer's own meet-collection logic (detector._collect_excel_meets)
so the "expected" list matches exactly how an import would split the file into
championships. Then matches each expected meet to a Saudi championship in the
production DB and reports which ones are missing.

Usage (read-only):
    DEBUG=True SECRET_KEY=audit .venv/bin/python audit_saudi_excel.py
"""
import os
import subprocess
from collections import OrderedDict

import pandas as pd

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')

kv = subprocess.check_output(
    ['railway', 'variables', '--service', 'Postgres', '--kv'],
    stderr=subprocess.DEVNULL, text=True)
for line in kv.split('\n'):
    if line.startswith('DATABASE_PUBLIC_URL='):
        os.environ['DATABASE_URL'] = line.split('=', 1)[1]
        break

import django  # noqa: E402
django.setup()

from importer.parsers import detector as D  # noqa: E402
from core.models import Country  # noqa: E402
from championships.models import Championship, Result  # noqa: E402

XLSX = '/Users/mohamedmohamady/arabswim/Saudi Results2.xlsx'
MEET_NAME_CANDIDATES = ['championships name', 'championship', 'meet name',
                        'meet', 'competition']


def cf(s):
    return ' '.join(str(s or '').split()).casefold()


# ---- 1) Expected meets, via the importer's own logic -----------------------
ind = pd.read_excel(XLSX, sheet_name='Individual')
rel = pd.read_excel(XLSX, sheet_name='Relay')
dfs = [ind, rel]

meets_info, resolver = D._collect_excel_meets(dfs, MEET_NAME_CANDIDATES)
print(f'Expected meets from Excel (importer grouping): {len(meets_info)}')

# Tally rows + date span + city per expected meet key.
expected = OrderedDict()
for m in meets_info:
    expected[m['key']] = {'name': m['name'], 'city': '', 'rows': 0,
                          'dates': set()}

for df in dfs:
    cols = {str(c).lower().strip(): c for c in df.columns}
    nm = D._find_column(cols, MEET_NAME_CANDIDATES)
    cc = D._find_column(cols, D._MEET_CITY_CANDS)
    dc = D._find_column(cols, D._MEET_DATE_CANDS)
    names = df[nm].tolist()
    cities = df[cc].tolist() if cc else [None] * len(names)
    dates = df[dc].tolist() if dc else [None] * len(names)
    for n, c, d in zip(names, cities, dates):
        key = resolver(n, c, d)
        if key not in expected:
            continue
        e = expected[key]
        e['rows'] += 1
        if not e['city'] and c is not None and str(c).strip().lower() != 'nan':
            e['city'] = str(c).strip()
        dd = D._coerce_date(d)
        if dd is not None:
            e['dates'].add(dd)


# ---- 2) DB Saudi championships ---------------------------------------------
ksa = Country.objects.filter(name__icontains='saudi').first()
db_champs = list(Championship.objects.filter(country=ksa))
db_counts = {c.id: Result.objects.filter(championship=c).count() for c in db_champs}
print(f'DB Saudi championships: {len(db_champs)}  '
      f'(total results: {sum(db_counts.values())})')

# Index DB meets by (name_cf, city_cf) -> list of champs
db_index = {}
for c in db_champs:
    db_index.setdefault((cf(c.name), cf(c.location)), []).append(c)


def db_match(name, city, dates):
    """Find a DB champ for an expected meet by name+city, date-nearby."""
    cands = db_index.get((cf(name), cf(city)), [])
    if not cands:
        # city sometimes blank in DB; fall back to name-only
        cands = [c for (n, _), lst in db_index.items() if n == cf(name) for c in lst]
    if not cands:
        return None
    if dates:
        start = min(dates)
        cands = sorted(cands, key=lambda c: abs((c.date - start).days)
                       if c.date else 9999)
        best = cands[0]
        if best.date and abs((best.date - start).days) <= 10:
            return best
        return None
    return cands[0]


# ---- 3) Match + report -----------------------------------------------------
missing, present = [], []
matched_ids = set()
for key, e in expected.items():
    m = db_match(e['name'], e['city'], e['dates'])
    if m:
        present.append((e, m))
        matched_ids.add(m.id)
    else:
        missing.append(e)

print(f'\nMatched to DB:  {len(present)}')
print(f'MISSING in DB:  {len(missing)}')

if missing:
    print('\n--- Expected meets NOT found in the DB ---')
    print(f'{"rows":>7}  {"date":10}  name  /  city')
    for e in sorted(missing, key=lambda x: -x['rows']):
        start = min(e['dates']).isoformat() if e['dates'] else '??'
        print(f'{e["rows"]:>7}  {start:10}  {e["name"]!r}  /  {e["city"]!r}')

extra = [c for c in db_champs if c.id not in matched_ids]
if extra:
    print(f'\n--- DB Saudi meets NOT matched to any Excel meet: {len(extra)} ---')
    for c in sorted(extra, key=lambda c: -db_counts[c.id])[:40]:
        print(f'{db_counts[c.id]:>7}  {c.date}  {c.name!r}  /  {c.location!r}')

# Row-count reconciliation for matched meets (spot big gaps)
print('\n--- Matched meets where Excel rows >> DB results (top 20 gaps) ---')
gaps = []
for e, m in present:
    gap = e['rows'] - db_counts[m.id]
    if gap > 0:
        gaps.append((gap, e, m))
for gap, e, m in sorted(gaps, key=lambda x: -x[0])[:20]:
    print(f'  excel={e["rows"]:>6}  db={db_counts[m.id]:>6}  gap={gap:>6}  '
          f'{m.name!r} / {m.location!r} ({m.date})')
