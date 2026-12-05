#!/usr/bin/env python3
"""Dry-run audit (and optional delete) of all Saudi Arabia meet data.

Usage:
    DEBUG=True .venv/bin/python audit_saudi.py          # dry run
    DEBUG=True .venv/bin/python audit_saudi.py --delete  # apply
"""
import os, sys, subprocess

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')

try:
    kv = subprocess.check_output(
        ['railway', 'variables', '--service', 'Postgres', '--kv'],
        stderr=subprocess.DEVNULL, text=True)
    for line in kv.strip().split('\n'):
        if line.startswith('DATABASE_PUBLIC_URL='):
            os.environ['DATABASE_URL'] = line.split('=', 1)[1]
            break
except Exception:
    pass

import django  # noqa: E402
django.setup()

from django.db import transaction  # noqa: E402
from core.models import Country  # noqa: E402
from championships.models import Championship, Result  # noqa: E402
from medals.models import Medal  # noqa: E402
from records.models import Record  # noqa: E402
from swimmers.models import Swimmer  # noqa: E402

DELETE = '--delete' in sys.argv

ksa = Country.objects.filter(name__icontains='saudi').first()
if not ksa:
    print('No country matching "saudi" found. Countries:')
    for c in Country.objects.all():
        print(f'  id={c.id} {c.name!r} code={c.code!r}')
    sys.exit(1)

print(f'Saudi country: id={ksa.id} name={ksa.name!r} code={ksa.code!r}\n')

champs = Championship.objects.filter(country=ksa)
champ_ids = list(champs.values_list('id', flat=True))
results = Result.objects.filter(championship__in=champ_ids)
result_ids = list(results.values_list('id', flat=True))
medals = Medal.objects.filter(championship__in=champ_ids)

# records that point at a Saudi result, OR national records tagged to KSA
rec_by_result = Record.objects.filter(result__in=result_ids)
rec_by_country = Record.objects.filter(country=ksa)
rec_all_ids = set(rec_by_result.values_list('id', flat=True)) | set(
    rec_by_country.values_list('id', flat=True))

# swimmers that would have ZERO results left after deleting Saudi results:
# all swimmers in Saudi meets, minus any that also appear outside them.
swimmer_ids = set(results.values_list('swimmer_id', flat=True))
has_outside = set(
    Result.objects.filter(swimmer_id__in=swimmer_ids)
    .exclude(championship__in=champ_ids)
    .values_list('swimmer_id', flat=True))
orphaned = list(swimmer_ids - has_outside)

print(f'Championships (country=Saudi): {len(champ_ids)}')
print(f'Results:                       {results.count()}')
print(f'Medals:                        {medals.count()}')
print(f'Records via Saudi results:     {rec_by_result.count()}')
print(f'Records tagged country=Saudi:  {rec_by_country.count()}')
print(f'  (unique records total:       {len(rec_all_ids)})')
print(f'Swimmers appearing in Saudi meets: {len(swimmer_ids)}')
print(f'  of which have NO non-Saudi results (would be orphaned): {len(orphaned)}')

print('\nFirst 40 championships:')
for c in champs.order_by('date')[:40]:
    n = Result.objects.filter(championship=c).count()
    print(f'  id={c.id} {c.date} {c.pool} {c.name!r} loc={c.location!r} results={n}')
if len(champ_ids) > 40:
    print(f'  ... and {len(champ_ids) - 40} more')

if not DELETE:
    print('\nDRY RUN. Re-run with --delete to remove:')
    print('  - all Saudi championships (cascades results, medals, program items, documents)')
    print(f'  - {len(rec_all_ids)} record rows')
    print(f'  - {len(orphaned)} orphaned swimmers (0 results left)')
    sys.exit(0)

with transaction.atomic():
    Record.objects.filter(id__in=rec_all_ids).delete()
    champs.delete()            # cascades results, medals, program items, documents
    Swimmer.objects.filter(id__in=orphaned).delete()
print('\nDELETED.')
print(f'  championships removed: {len(champ_ids)}')
print(f'  records removed:       {len(rec_all_ids)}')
print(f'  swimmers removed:      {len(orphaned)}')
