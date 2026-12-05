"""Audit: for every meet file, does the importer detect a day-by-day program?

Runs detect_and_parse on each file and reports the source format, event count,
and how many events carry a session date (what the program is built from).
"""
import glob
import os
import sys
import traceback

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
django.setup()

from importer.parsers.detector import detect_and_parse  # noqa: E402

ROOTS = [
    '/Users/mohamedmohamady/arabswim',
    '/Users/mohamedmohamady/arabswim/data copy',
]

files = []
for root in ROOTS:
    for ext in ('*.pdf', '*.PDF', '*.xlsx', '*.xls'):
        files.extend(glob.glob(os.path.join(root, ext)))
files = sorted(set(files))

print(f'{len(files)} files\n')
rows = []
for path in files:
    name = os.path.basename(path)
    try:
        parsed = detect_and_parse(path)
        meets = parsed if isinstance(parsed, list) else [parsed]
        for m in meets:
            n_ev = len(m.events)
            n_dated = sum(1 for e in m.events if getattr(e, 'date_text', ''))
            dates = sorted({e.date_text for e in m.events if getattr(e, 'date_text', '')})
            status = 'OK' if n_ev and n_dated == n_ev else (
                'PARTIAL' if n_dated else 'NO-PROGRAM')
            rows.append((status, name, m.source_format, n_ev, n_dated, len(dates)))
    except Exception as exc:
        rows.append(('ERROR', name, str(exc)[:60], 0, 0, 0))

order = {'ERROR': 0, 'NO-PROGRAM': 1, 'PARTIAL': 2, 'OK': 3}
rows.sort(key=lambda r: (order.get(r[0], 9), r[1]))
for status, name, fmt, n_ev, n_dated, n_days in rows:
    print(f'{status:11} {name[:52]:52} fmt={fmt:20} events={n_ev:3} dated={n_dated:3} days={n_days}')
