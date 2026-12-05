#!/usr/bin/env python3
"""Merge duplicate swimmer profiles that hold records.

Two profiles are duplicates when their names collapse to the same token
set after stripping a birth-year suffix ("OSMAN FARIDA 1995" ==
"Farida OSMAN") and they share the same nationality. Safety checks:
  - skip if both have a DOB/birth_year and they disagree
  - skip if sexes disagree
Keeper = profile with most results (tie: lowest id).

Usage:  DEBUG=True .venv/bin/python merge_dup_record_holders.py [--fix]
"""
import os, sys, re, subprocess
from collections import defaultdict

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

from records.models import Record  # noqa: E402
from swimmers.models import Swimmer  # noqa: E402
from importer.matcher import merge_swimmers  # noqa: E402

FIX = '--fix' in sys.argv


def norm(name):
    return tuple(sorted(re.sub(r'\b(19|20)\d{2}\b', '', name or '').lower().split()))


def year_of(s):
    if s.date_of_birth:
        return s.date_of_birth.year
    if s.birth_year:
        return s.birth_year
    m = re.search(r'\b((19|20)\d{2})\b', s.name or '')
    return int(m.group(1)) if m else None


holder_ids = set(Record.objects.values_list('swimmer_id', flat=True))
groups = defaultdict(set)
for s in Swimmer.objects.filter(is_relay_team=False):
    groups[(norm(s.name), s.nationality_id)].add(s.id)

merged = skipped = 0
for key, ids in groups.items():
    if len(ids) < 2 or not (ids & holder_ids):
        continue
    swimmers = list(Swimmer.objects.filter(id__in=ids))
    sexes = {s.sex for s in swimmers if s.sex}
    if len(sexes) > 1:
        print(f'SKIP (sex mismatch): {[(s.id, s.name) for s in swimmers]}')
        skipped += 1
        continue
    years = {year_of(s) for s in swimmers if year_of(s)}
    if len(years) > 1:
        print(f'SKIP (birth year mismatch {years}): '
              f'{[(s.id, s.name) for s in swimmers]}')
        skipped += 1
        continue
    def ugly(s):
        return 1 if re.search(r'\b(19|20)\d{2}\b', s.name or '') else 0
    swimmers.sort(key=lambda s: (-s.results.count(), ugly(s), s.id))
    keep, rest = swimmers[0], swimmers[1:]
    # never keep a year-suffixed name if a clean spelling exists
    if ugly(keep):
        clean = next((s for s in rest if not ugly(s)), None)
        if clean:
            new_name = clean.name
            print(f'  (renaming keeper #{keep.id} "{keep.name}" -> "{new_name}")')
            if FIX:
                keep.name = new_name
                keep.save(update_fields=['name'])
    for r in rest:
        print(f'MERGE #{r.id} "{r.name}" ({r.results.count()} results, '
              f'{r.records.count()} records) -> #{keep.id} "{keep.name}" '
              f'({keep.results.count()} results)')
        if FIX:
            merge_swimmers(keep, r)
        merged += 1

print(f'\n{"merged" if FIX else "would merge"}: {merged}, skipped: {skipped}')
