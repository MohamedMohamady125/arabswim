#!/usr/bin/env python3
"""READ-ONLY drill-down on the big findings. Writes nothing."""
import os
import subprocess
from collections import defaultdict

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')
if 'DATABASE_URL' not in os.environ:
    kv = subprocess.check_output(['railway', 'variables', '--service', 'Postgres', '--kv'],
                                 stderr=subprocess.DEVNULL, text=True)
    for line in kv.split('\n'):
        if line.startswith('DATABASE_PUBLIC_URL='):
            os.environ['DATABASE_URL'] = line.split('=', 1)[1]
            break

import django  # noqa
django.setup()
from django.db.models import Count, Q  # noqa
from core.models import Country  # noqa
from championships.models import Result  # noqa
from swimmers.models import Swimmer  # noqa

# duplicate swimmer clusters, by country, and how many dup rows carry results
print('== DUP SWIMMERS: concentration & impact ==')
rows = list(Swimmer.objects.values('id', 'name', 'nationality_id', 'birth_year',
                                   'date_of_birth', 'is_relay_team'))
clusters = defaultdict(list)
for s in rows:
    nm = ' '.join((s['name'] or '').split()).casefold()
    if not nm:
        continue
    clusters[(nm, s['nationality_id'])].append(s)
dups = {k: v for k, v in clusters.items() if len(v) > 1}

# result counts in one query
rc = dict(Result.objects.values_list('swimmer_id').annotate(n=Count('id')))
# per-country redundancy + how many redundant rows have >=1 result
by_country_redundant = defaultdict(int)
by_country_clusters = defaultdict(int)
relay_clusters = 0
redundant_with_results = 0
redundant_zero_results = 0
for (nm, nat), members in dups.items():
    by_country_redundant[nat] += len(members) - 1
    by_country_clusters[nat] += 1
    if any(m['is_relay_team'] for m in members):
        relay_clusters += 1
    # keep the one with most results as "canonical", rest are redundant
    members_sorted = sorted(members, key=lambda m: rc.get(m['id'], 0), reverse=True)
    for m in members_sorted[1:]:
        if rc.get(m['id'], 0) > 0:
            redundant_with_results += 1
        else:
            redundant_zero_results += 1

names = {c.id: c.name for c in Country.objects.all()}
print('clusters total:', len(dups))
print('redundant rows with >=1 result (split a swimmer\'s history):', redundant_with_results)
print('redundant rows with 0 results (pure ghosts):', redundant_zero_results)
print('clusters containing a relay placeholder:', relay_clusters)
print('top countries by redundant dup rows:')
for nat, n in sorted(by_country_redundant.items(), key=lambda x: -x[1])[:10]:
    print(f'   {names.get(nat, nat)}: {n} redundant rows in {by_country_clusters[nat]} clusters')

# time<=0 breakdown: negative vs exactly 0
print('\n== TIME<=0 breakdown ==')
print('exactly 0 :', Result.objects.filter(time_centiseconds=0).count())
print('negative  :', Result.objects.filter(time_centiseconds__lt=0).count())
# are they relay or individual?
print('of time<=0, relay events:', Result.objects.filter(time_centiseconds__lte=0, event__is_relay=True).count())
print('of time<=0, individual  :', Result.objects.filter(time_centiseconds__lte=0, event__is_relay=False).count())

# how many DISTINCT swimmers are affected by dup split histories (Saudi nat=1?)
print('\n== Saudi cluster spot check ==')
saudi = [c for c in Country.objects.filter(name='Saudi Arabia')]
if saudi:
    sid = saudi[0].id
    print('Saudi swimmers total:', Swimmer.objects.filter(nationality_id=sid).count())
    sd = {k: v for k, v in dups.items() if k[1] == sid}
    print('Saudi dup clusters:', len(sd), 'redundant rows:', sum(len(v)-1 for v in sd.values()))
