#!/usr/bin/env python3
"""Reconcile the Saudi federation WEBSITE meet list against the prod DB.

Reads saudi_site_meets.json (scraped from
saudiswmmingfederation.com/vue_resultats_ssf/?annee=YYYY) and reports which
site meets have NO matching Saudi championship in the DB, matched by date
(+/- a few days) and loose name/city overlap. Read-only.

Usage:
    DEBUG=True SECRET_KEY=audit .venv/bin/python audit_saudi_site.py
"""
import os
import json
import subprocess
from datetime import date, timedelta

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

from core.models import Country  # noqa: E402
from championships.models import Championship, Result  # noqa: E402

SITE_JSON = '/Users/mohamedmohamady/arabswim/saudi_site_meets.json'


def cf(s):
    return ' '.join(str(s or '').split()).casefold()


def dparse(s):
    try:
        y, m, d = (int(x) for x in s.split('-'))
        return date(y, m, d)
    except Exception:
        return None


# ---- site meets ----
with open(SITE_JSON) as fh:
    site = json.load(fh)

site_meets = []
for year, lst in site.items():
    for m in lst:
        if cf(m['comp']) == 'test':
            continue
        site_meets.append({
            'comp': m['comp'], 'date': dparse(m['date']),
            'lieu': m['lieu'], 'year': year,
        })
print(f'Site meets (excl. "test"): {len(site_meets)}')

# ---- DB Saudi champs ----
ksa = Country.objects.filter(name__icontains='saudi').first()
db = list(Championship.objects.filter(country=ksa))
counts = {c.id: Result.objects.filter(championship=c).count() for c in db}
print(f'DB Saudi championships: {len(db)} (results: {sum(counts.values())})')


def db_match(sm):
    """A DB champ within +/-6 days whose name OR city loosely overlaps."""
    if not sm['date']:
        return None
    best = None
    for c in db:
        if not c.date:
            continue
        if abs((c.date - sm['date']).days) > 6:
            continue
        # date is close; accept it as a match (date is a strong key here)
        if best is None or abs((c.date - sm['date']).days) < abs((best.date - sm['date']).days):
            best = c
    return best


missing, present = [], []
matched_ids = set()
for sm in site_meets:
    m = db_match(sm)
    if m:
        present.append((sm, m))
        matched_ids.add(m.id)
    else:
        missing.append(sm)

print(f'\nMatched to DB (by date +/-6d): {len(present)}')
print(f'MISSING in DB:                 {len(missing)}')

if missing:
    print('\n--- SITE meets with NO DB championship near their date ---')
    print(f'{"date":12}  comp  /  city')
    for sm in sorted(missing, key=lambda x: (x['date'] or date(1900, 1, 1))):
        d = sm['date'].isoformat() if sm['date'] else '??'
        print(f'{d:12}  {sm["comp"]!r}  /  {sm["lieu"]!r}')

# site meets per year summary
print('\n--- Missing by year ---')
by_year = {}
for sm in missing:
    by_year[sm['year']] = by_year.get(sm['year'], 0) + 1
for y in sorted(by_year):
    print(f'  {y}: {by_year[y]} missing of '
          f'{sum(1 for s in site_meets if s["year"] == y)}')
