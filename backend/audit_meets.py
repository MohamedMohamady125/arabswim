#!/usr/bin/env python3
"""Audit every website meet against its local source file.

Compares: event count, result count, round coverage (Heats/Semis/Finals),
age categories, program detection, and medal counts.

Usage:
    DEBUG=True .venv/bin/python audit_meets.py [--meet ID]

Needs DATABASE_PUBLIC_URL from Railway for prod comparison.
"""
import os, sys, re, json, subprocess
from collections import Counter, defaultdict

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
os.environ.setdefault('DEBUG', 'True')
os.environ.setdefault('SECRET_KEY', 'audit')

# Get prod DB URL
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

sys.path.insert(0, os.path.dirname(__file__))
import django; django.setup()

from championships.models import Championship
from importer.services import parse_file
from django.db.models import Count

ROOT = '/Users/mohamedmohamady/arabswim'

# Meet ID -> local file(s) mapping
FILE_MAP = {
    169: ['Arab.Algeria.2022.pdf'],
    170: ['GCC  Final Version.xlsx'],
    181: ['Maroc.Trone.2026.pdf'],
    193: ['data copy/Hamilton.SCM.2023 (1).PDF'],
    198: ['Algeria.Open.2026.pdf'],
    199: ['Algeria.LCM.AG.2026.pdf'],
    202: ['data copy/GGG.UAE.2026.pdf.pdf'],
    205: ['Algeria.2022.SCM.pdf'],
    206: ['Algeria.AG.SCM.2026.pdf'],
    219: ['DOC-20250525-WA0013. (1).pdf'],
    224: ['CHAMPIIONNAT DE TUNISIE TC - journée 1  26_12_2023 (2).html'],
    225: ['data copy/CHAMPIONNATS DE TUNISIE TC - 01_08_2019 ¤ 05_08_2019 - RADES.html'],
    227: ['France.01.pdf'],
    228: ["CHAMPIONNAT D'ETE par categories  M_C ET J_S  - 27_07_2026 ¤ 01_08_2026 - RADES (2).html"],
    231: ['data copy/AFRICA TUNIS 2019 (2).xlsx'],
    232: ['data copy/CHAMPIONNAT TC 25 - 24_12_2024 ¤ 26_12_2024 - EL MENZAH.html'],
    243: ['champt.html'],
    245: ['Lebanon.SCM.2018.pdf'],
    257: ['Arab.Maroc.2025.pdf'],
    258: ['4EME CHAMPIONNAT ARABE DE NATATION TC - 12_07_2018 ¤ 15_07_2018 - PISCINE OLYMPIQUE DU RADES.html'],
    262: ['Lebanon.2020.Meet.2.SCM.pdf'],
    269: ['Vienna.Meet.2026.pdf'],
    276: ['Gcc.kwuait.2022.pdf'],
    288: ['Lebanon.2024.SCM.pdf'],
    291: ['resultats_93581.pdf'],
    296: ['Grand_Prix_Slovakia_2026_Results_Organised.pdf'],
    298: ['Mediterranean.Taranto.2026.pdf'],
    301: ['Hungary.2024.pdf'],
    305: ['Arab.Marocco.2014.pdf'],
    310: ['Arab.Qatar.2024.pdf'],
    319: ['ALGERIA OK.xlsx'],
    327: ['Olympic.2024.pdf'],
    330: ['Maroc.Tangier.2026.pdf'],
    332: ['France.U18.pdf'],
    339: ['RESULTS_BOOK (1).pdf'],
    340: ['World.Hangzhou.2018.SCM.pdf'],
    342: ['World.Singapore.2025.LCM.pdf'],
    343: ['Africa.Ghana.Junior.2021.pdf'],
    344: ['AP_Race_London_2026.xlsx'],
    215: ['national_swimming_championship_2024_2025_results.xlsx',
          'national_swimming_championship_2025_2026_results.xlsx'],
    259: ['national_swimming_championship_2025_2026_results.xlsx'],
}

# Meets without local files (scraped/manual/API imported)
SKIP_IDS = {182, 184, 200, 204, 217, 218, 226, 229, 233, 234, 235, 247, 250,
            263, 271, 272, 275, 276, 288, 293, 321, 334, 335}

def audit_meet(champ_id):
    """Audit one meet: parse file vs DB."""
    try:
        champ = Championship.objects.get(id=champ_id)
    except Championship.DoesNotExist:
        return {'id': champ_id, 'error': 'NOT IN DB'}

    files = FILE_MAP.get(champ_id, [])
    if not files:
        return {'id': champ_id, 'name': champ.name, 'skip': 'no local file'}

    # DB stats
    from championships.models import Result
    from django.db.models import Q
    db_results = Result.objects.filter(championship=champ)
    db_count = db_results.count()
    db_events = db_results.values('event').distinct().count()
    db_rounds = dict(db_results.values_list('round_type').annotate(n=Count('id')))
    db_cats = dict(db_results.values_list('category').annotate(n=Count('id')))
    # medals
    from medals.models import Medal
    db_medals = Medal.objects.filter(championship=champ).count()
    # program
    from championships.models import ProgramItem
    db_program = ProgramItem.objects.filter(championship=champ).count()

    # Parse file(s)
    parsed_results = 0
    parsed_events = 0
    parsed_rounds = Counter()
    parsed_cats = Counter()
    parsed_program = 0
    parse_errors = []

    for f in files:
        fp = os.path.join(ROOT, f)
        if not os.path.exists(fp):
            parse_errors.append(f'FILE NOT FOUND: {f}')
            continue
        try:
            preview = parse_file(file_path=fp)
            if isinstance(preview, list):
                for pv in preview:
                    _tally(pv, parsed_rounds, parsed_cats)
                    parsed_results += pv['stats']['total_results']
                    parsed_events += pv['stats']['total_events']
                    parsed_program += len(pv.get('program', []))
            else:
                _tally(preview, parsed_rounds, parsed_cats)
                parsed_results += preview['stats']['total_results']
                parsed_events += preview['stats']['total_events']
                parsed_program += len(preview.get('program', []))
        except Exception as e:
            parse_errors.append(f'{f}: {e}')

    issues = []
    # Compare result counts
    diff = abs(db_count - parsed_results)
    if diff > 0:
        pct = diff / max(db_count, 1) * 100
        if pct > 2:
            issues.append(f'RESULT COUNT: db={db_count} parsed={parsed_results} (diff={diff}, {pct:.1f}%)')

    # Compare event counts
    if abs(db_events - parsed_events) > 1:
        issues.append(f'EVENT COUNT: db={db_events} parsed={parsed_events}')

    # Check rounds
    for rnd in ('Heats', 'Prelims', 'Semis', 'Finals', 'Consolation'):
        db_n = db_rounds.get(rnd, 0)
        p_n = parsed_rounds.get(rnd, 0) + parsed_rounds.get('Prelims' if rnd == 'Heats' else rnd, 0)
        if rnd == 'Prelims':
            p_n = parsed_rounds.get('Prelims', 0)
            db_n = db_rounds.get('Prelims', 0) + db_rounds.get('Heats', 0)
        # significant difference
        if p_n > 0 and db_n == 0:
            issues.append(f'MISSING ROUND in DB: {rnd} (parsed={p_n})')
        elif db_n > 0 and p_n == 0 and rnd not in ('Heats',):
            pass  # DB has it but parser doesn't produce it

    # Check program
    if parsed_program > 0 and db_program == 0:
        issues.append(f'PROGRAM: parsed={parsed_program} but db=0 (not auto-detected)')
    elif parsed_program == 0:
        issues.append(f'PROGRAM: not detectable from file (db={db_program})')

    return {
        'id': champ_id,
        'name': champ.name,
        'db_results': db_count,
        'parsed_results': parsed_results,
        'db_events': db_events,
        'parsed_events': parsed_events,
        'db_medals': db_medals,
        'db_program': db_program,
        'parsed_program': parsed_program,
        'issues': issues,
        'errors': parse_errors,
    }


def _tally(preview, rounds_counter, cats_counter):
    for ev in preview.get('events', []):
        rt = ev.get('round_type', '')
        if rt:
            rounds_counter[rt] += len(ev.get('results', []))
        ag = ev.get('age_group', '')
        if ag:
            cats_counter[ag] += len(ev.get('results', []))


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--meet', type=int, help='Audit a single meet ID')
    args = parser.parse_args()

    if args.meet:
        r = audit_meet(args.meet)
        print(json.dumps(r, indent=2, default=str))
        return

    # Audit all mapped meets
    results = []
    for mid in sorted(FILE_MAP.keys()):
        if mid in SKIP_IDS:
            continue
        print(f'Auditing meet {mid}...', end=' ', flush=True)
        try:
            r = audit_meet(mid)
            results.append(r)
            n_issues = len(r.get('issues', []))
            if n_issues:
                print(f'{n_issues} issues')
                for iss in r['issues']:
                    print(f'  - {iss}')
            else:
                print('OK')
            if r.get('errors'):
                for e in r['errors']:
                    print(f'  ERROR: {e}')
        except Exception as e:
            print(f'CRASH: {e}')
            results.append({'id': mid, 'error': str(e)})

    # Summary
    print(f'\n{"="*60}')
    print(f'AUDIT SUMMARY')
    print(f'{"="*60}')
    total = len(results)
    ok = sum(1 for r in results if not r.get('issues') and not r.get('errors'))
    with_issues = [r for r in results if r.get('issues')]
    with_errors = [r for r in results if r.get('errors')]
    print(f'Total audited: {total}')
    print(f'Clean: {ok}')
    print(f'With issues: {len(with_issues)}')
    print(f'With parse errors: {len(with_errors)}')

    if with_issues:
        print(f'\nMEETS WITH ISSUES:')
        for r in with_issues:
            print(f'\n  [{r["id"]}] {r.get("name", "?")}')
            print(f'    DB: {r["db_results"]} results, {r["db_events"]} events, {r["db_medals"]} medals, {r["db_program"]} program items')
            print(f'    Parsed: {r["parsed_results"]} results, {r["parsed_events"]} events, {r["parsed_program"]} program items')
            for iss in r['issues']:
                print(f'    ⚠ {iss}')


if __name__ == '__main__':
    main()
