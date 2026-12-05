#!/usr/bin/env python3
"""Repair Result.team fields that got stuffed with a whole result line.

FRMN distance events (e.g. 800m) that print split times make pdftotext
collapse two swimmers onto one text line. The RESULT_LINE regex then
backtracks the club group until the pattern reaches end-of-line, so the
club field captures the NEXT (slower) finisher's entire line:

    team = "UNO 9:37.78 479 479 1:03.39 2:16.99 3:32.34 ... 7:12.59"

The row's own swimmer, time and points are correct — only `team` is junk,
and it shows up as a phantom club (team_id=null) in the medal standings.
The real club is not recoverable from the scrambled text, so we fall back
to the swimmer's registered club.

Usage:
    DEBUG=True .venv/bin/python fix_corrupt_team_field.py            # dry run, all meets
    DEBUG=True .venv/bin/python fix_corrupt_team_field.py --championship 448
    DEBUG=True .venv/bin/python fix_corrupt_team_field.py --fix      # apply
"""
import os, sys, re, subprocess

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

from championships.models import Result  # noqa: E402

FIX = '--fix' in sys.argv
CH = None
for i, a in enumerate(sys.argv):
    if a == '--championship' and i + 1 < len(sys.argv):
        CH = int(sys.argv[i + 1])

# corruption signature: "CODE  m:ss.hh ..." — a club token immediately
# followed by a time. A clean club is just a short code with no digits.
CORRUPT = re.compile(r'^\S+\s+\d{1,2}[:.]\d{2}[.:]\d{2}\b')

qs = Result.objects.select_related('swimmer')
if CH is not None:
    qs = qs.filter(championship_id=CH)

# scan ALL meets for the signature so the name->club map is complete, even
# when --championship narrows what we ultimately fix.
all_bad = [r for r in Result.objects.select_related('swimmer')
           if r.team and CORRUPT.match(r.team.strip())]

# The embedded lead token is the NEXT finisher's club (off-by-one) and is NOT
# reliable. The real club is the swimmer's registered club; the same swimmers
# recur across these meets, so borrow a known club by name where a row's own
# swimmer record has an empty club.
name_club = {}
for r in all_bad:
    if r.swimmer_id and (r.swimmer.club or '').strip():
        name_club.setdefault(r.swimmer.name, (r.swimmer.club or '').strip())

bad = all_bad if CH is None else [r for r in all_bad if r.championship_id == CH]
print(f'scanned scope: {"meet "+str(CH) if CH is not None else "ALL meets"}')
print(f'corrupt team rows found: {len(bad)}')

by_meet = {}
unresolved = []
updates = []
for r in bad:
    lead = r.team.strip().split()[0]            # next finisher's club (off-by-one) — NOT used
    name = r.swimmer.name if r.swimmer_id else '(no swimmer)'
    sw_club = (r.swimmer.club or '').strip() if r.swimmer_id else ''
    new_team = sw_club or name_club.get(name, '')
    by_meet.setdefault(r.championship_id, 0)
    by_meet[r.championship_id] += 1
    if not new_team:
        unresolved.append(r)
        print(f'  meet={r.championship_id} id={r.id} {name!r} time={r.formatted_time} '
              f'-> UNRESOLVED (no club anywhere; lead token was {lead!r})')
        continue
    src = 'own' if sw_club else 'by-name'
    flag = f'  (lead token {lead!r} ignored)' if new_team != lead else ''
    print(f'  meet={r.championship_id} id={r.id} {name!r} time={r.formatted_time} '
          f'-> team={new_team!r} [{src}]{flag}')
    updates.append((r, new_team))

print('\nby meet:', dict(sorted(by_meet.items())))
if unresolved:
    print(f'\n{len(unresolved)} row(s) UNRESOLVED (no known club) — left untouched.')

if FIX:
    for r, new_team in updates:
        r.team = new_team
        r.save(update_fields=['team'])
    print(f'\nAPPLIED: fixed {len(updates)} row(s).')
else:
    print(f'\nDRY RUN: pass --fix to update {len(updates)} row(s).')
