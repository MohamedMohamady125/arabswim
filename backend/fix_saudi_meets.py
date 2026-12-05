#!/usr/bin/env python3
"""Saudi meets: clear end_date for all; set pool=LCM except short-course meets.

Dry-run by default. Pass --apply to write.

Usage:
    DEBUG=True SECRET_KEY=audit .venv/bin/python fix_saudi_meets.py          # dry run
    DEBUG=True SECRET_KEY=audit .venv/bin/python fix_saudi_meets.py --apply  # write
"""
import os
import re
import sys
import subprocess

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
from championships.models import Championship  # noqa: E402

# Short-course name detection (handles the source's many typos):
#   "short course", "shourt course", "short cors", "short crs", "SCM",
#   "25m" / "25 m" / "(25m)".
SHORT_COURSE_RE = re.compile(
    r'sh[ou]*rt\s*c[o]?[u]?rs|short\s*crs|\bscm\b|\(?\s*25\s*m\b',
    re.IGNORECASE)


def is_short_course(name):
    return bool(SHORT_COURSE_RE.search(name or ''))


def main():
    apply = '--apply' in sys.argv
    ksa = Country.objects.filter(name__icontains='saudi').first()
    champs = list(Championship.objects.filter(country=ksa).order_by('date'))
    print(f'Saudi championships: {len(champs)}')

    scm, lcm, cleared_end = [], [], 0
    for c in champs:
        if c.end_date is not None:
            cleared_end += 1
        (scm if is_short_course(c.name) else lcm).append(c)

    print(f'  end_date currently set on: {cleared_end}  -> will clear all')
    print(f'  -> SCM (short course): {len(scm)}')
    print(f'  -> LCM:                {len(lcm)}')

    print('\n--- meets flagged SHORT COURSE / SCM ---')
    for c in sorted(scm, key=lambda x: x.date or ''):
        flag = '' if c.pool == 'SCM' else f'  (was {c.pool})'
        print(f'  {c.date}  {c.name!r} / {c.location!r}{flag}')

    # LCM meets that are currently SCM — these flip to LCM; show them so a
    # mis-detection is obvious before writing.
    flipping = [c for c in lcm if c.pool == 'SCM']
    print(f'\n--- currently SCM but NOT name-flagged -> will become LCM: '
          f'{len(flipping)} ---')
    for c in sorted(flipping, key=lambda x: x.date or ''):
        print(f'  {c.date}  {c.name!r} / {c.location!r}')

    if not apply:
        print('\nDRY RUN — no changes written. Re-run with --apply to write.')
        return

    n = 0
    for c in scm:
        changed = False
        if c.pool != 'SCM':
            c.pool = 'SCM'; changed = True
        if c.end_date is not None:
            c.end_date = None; changed = True
        if changed:
            c.save(update_fields=['pool', 'end_date']); n += 1
    for c in lcm:
        changed = False
        if c.pool != 'LCM':
            c.pool = 'LCM'; changed = True
        if c.end_date is not None:
            c.end_date = None; changed = True
        if changed:
            c.save(update_fields=['pool', 'end_date']); n += 1
    print(f'\nAPPLIED. Rows updated: {n}')


if __name__ == '__main__':
    main()
