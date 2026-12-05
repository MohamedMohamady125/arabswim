#!/usr/bin/env python3
"""Audit the records table for data-quality problems.

A record row is JUNK if, at its result_date, a faster (or equal) record
with an earlier-or-same date already existed in the same scope group —
i.e. the row was never actually the record. These appear when meets are
imported out of chronological order.

Groups: (record_type, country for NATIONAL, event, sex, pool, age_category)
Relay events are grouped by the relay-team swimmer's sex too.

Usage:  DEBUG=True .venv/bin/python audit_records.py [--fix]
"""
import os, sys, subprocess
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

FIX = '--fix' in sys.argv

rows = list(Record.objects.select_related('swimmer', 'event')
            .order_by('result_date', 'time_centiseconds'))
print(f'total record rows: {len(rows)}')

groups = defaultdict(list)
for r in rows:
    country = r.country_id if r.record_type == 'NATIONAL' else None
    # fall back to swimmer nationality when country FK empty
    if r.record_type == 'NATIONAL' and country is None:
        country = r.swimmer.nationality_id
    key = (r.record_type, country, r.event_id, r.swimmer.sex,
           r.pool, r.age_category)
    groups[key].append(r)

junk, current, progressions = [], [], 0
for key, grp in groups.items():
    grp.sort(key=lambda r: (r.result_date, r.time_centiseconds))
    best_so_far = None
    legit = []
    for r in grp:
        if best_so_far is None or r.time_centiseconds < best_so_far:
            best_so_far = r.time_centiseconds
            legit.append(r)
        else:
            junk.append(r)
    progressions += len(legit) - 1
    current.append(min(legit, key=lambda r: r.time_centiseconds))

print(f'groups (event/sex/pool/type/age): {len(groups)}')
print(f'current records: {len(current)}')
print(f'legit progression history rows: {progressions}')
print(f'JUNK rows (never were a record): {len(junk)}')

if junk:
    print('\n--- junk sample (up to 40) ---')
    for r in junk[:40]:
        print(f'  #{r.id} {r.record_type:9s} {r.swimmer.sex} {r.pool} '
              f'{r.event.name:28s} {r.formatted_time:>10s} '
              f'{r.result_date} {r.swimmer.name}')

# Inconsistency: an ARAB/GCC record slower than some NATIONAL record
# for the same event/sex/pool/age (national times count for regional scopes)
nat_best = {}
for r in current:
    if r.record_type == 'NATIONAL':
        k = (r.event_id, r.swimmer.sex, r.pool, r.age_category)
        if k not in nat_best or r.time_centiseconds < nat_best[k].time_centiseconds:
            nat_best[k] = r
print('\n--- regional records slower than a national record ---')
bad_regional = 0
for r in current:
    if r.record_type in ('ARAB', 'GCC'):
        k = (r.event_id, r.swimmer.sex, r.pool, r.age_category)
        nb = nat_best.get(k)
        if nb and nb.time_centiseconds < r.time_centiseconds:
            bad_regional += 1
            print(f'  {r.record_type} {r.event.name} {r.swimmer.sex} {r.pool}: '
                  f'{r.formatted_time} ({r.swimmer.name}) vs NATIONAL '
                  f'{nb.formatted_time} ({nb.swimmer.name})')
print(f'total: {bad_regional}')

# Records whose linked result time disagrees with the record time
print('\n--- record/result time mismatches ---')
mm = 0
for r in rows:
    if r.result_id and r.result and r.result.time_centiseconds != r.time_centiseconds:
        mm += 1
        if mm <= 15:
            print(f'  #{r.id} {r.event.name} rec={r.formatted_time} '
                  f'result={r.result.time_centiseconds}')
print(f'total: {mm}')

if FIX and junk:
    import json
    backup = [{
        'id': r.id, 'swimmer_id': r.swimmer_id, 'swimmer': r.swimmer.name,
        'event_id': r.event_id, 'event': r.event.name,
        'record_type': r.record_type, 'age_category': r.age_category,
        'pool': r.pool, 'time_centiseconds': r.time_centiseconds,
        'location': r.location, 'meet_name': r.meet_name,
        'country_id': r.country_id, 'result_date': str(r.result_date),
        'result_id': r.result_id, 'is_new': r.is_new,
    } for r in junk]
    with open('/tmp/deleted_junk_records.json', 'w') as f:
        json.dump(backup, f, indent=1)
    print(f'\nbacked up {len(backup)} rows to /tmp/deleted_junk_records.json')
    n = Record.objects.filter(id__in=[r.id for r in junk]).delete()
    print(f'DELETED junk rows: {n}')
