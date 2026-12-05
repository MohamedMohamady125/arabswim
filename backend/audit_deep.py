#!/usr/bin/env python3
"""Deep meet-by-meet audit: parse each local file and compare every detail
against what's stored in the production database.

Checks per meet:
  - Total result count
  - Per-event result counts
  - Individual swimmer times
  - Round coverage (Heats/Semis/Finals)
  - Gender assignment
  - Program (day mapping)
  - Missing/extra results

Usage:  DEBUG=True .venv/bin/python audit_deep.py [--meet ID]
"""
import os, sys, re, subprocess, json
from collections import defaultdict, Counter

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

sys.path.insert(0, os.path.dirname(__file__))
import django; django.setup()

from championships.models import Championship, Result, ProgramItem
from medals.models import Medal
from importer.services import parse_file
from importer.parsers.base import normalize_event_name

ROOT = '/Users/mohamedmohamady/arabswim'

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
    215: ['national_swimming_championship_2024_2025_results.xlsx',
          'national_swimming_championship_2025_2026_results.xlsx'],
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
    259: ['national_swimming_championship_2025_2026_results.xlsx'],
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
}


def _norm(name):
    """Normalize a swimmer/event name for fuzzy comparison."""
    return re.sub(r'\s+', ' ', name.strip().upper())


def _norm_event(name):
    """Normalize event name for matching."""
    n = name.upper().strip()
    n = re.sub(r'\s+', ' ', n)
    # Remove "M " → "M " standardize
    n = n.replace(' M ', 'M ')
    return n


def _round_key(rt):
    """Normalize round type for comparison."""
    rt = (rt or '').strip()
    if rt in ('Heats', 'Prelims'):
        return 'Prelims'
    if rt in ('Semis', 'Semifinals', 'Semi-Final'):
        return 'Semis'
    if rt in ('Finals', 'Final'):
        return 'Finals'
    if rt in ('Consolation',):
        return 'Consolation'
    return rt


def audit_meet(champ_id):
    """Deep audit one meet."""
    try:
        champ = Championship.objects.get(id=champ_id)
    except Championship.DoesNotExist:
        return {'id': champ_id, 'error': 'NOT IN DB'}

    files = FILE_MAP.get(champ_id, [])
    if not files:
        return {'id': champ_id, 'name': champ.name, 'skip': 'no local file'}

    # ===== PARSE FILE(S) =====
    parsed_results = []  # list of (event_name, gender, round, swimmer, time_text, time_cs, rank, category)
    parsed_events_set = set()
    parse_errors = []
    parsed_program_count = 0

    for f in files:
        fp = os.path.join(ROOT, f)
        if not os.path.exists(fp):
            parse_errors.append(f'FILE NOT FOUND: {f}')
            continue
        try:
            preview = parse_file(file_path=fp)
            previews = preview if isinstance(preview, list) else [preview]
            for pv in previews:
                parsed_program_count += len(pv.get('program', []))
                for ev in pv.get('events', []):
                    en = ev.get('event_name', '')
                    gender = ev.get('gender', '')
                    rnd = _round_key(ev.get('round_type', ''))
                    cat = ev.get('age_group', '')
                    parsed_events_set.add((en, gender, rnd))
                    for r in ev.get('results', []):
                        parsed_results.append({
                            'event': en,
                            'gender': gender,
                            'round': rnd,
                            'swimmer': r.get('swimmer_name', ''),
                            'time_text': r.get('time_text', ''),
                            'time_cs': r.get('time_centiseconds', 0),
                            'rank': r.get('rank', 0),
                            'category': cat,
                        })
        except Exception as e:
            parse_errors.append(f'{f}: {e}')

    if parse_errors and not parsed_results:
        return {'id': champ_id, 'name': champ.name, 'errors': parse_errors}

    # ===== DB DATA =====
    db_results_qs = Result.objects.filter(championship=champ).select_related(
        'swimmer', 'event')
    db_results = []
    for r in db_results_qs:
        db_results.append({
            'event': r.event.name if r.event else '',
            'gender': (r.swimmer.sex if r.swimmer and not r.swimmer.is_relay_team else '') or '',
            'round': _round_key(r.round_type),
            'swimmer': r.swimmer.name if r.swimmer else '',
            'time_text': '',
            'time_cs': r.time_centiseconds or 0,
            'rank': r.original_rank or 0,
            'category': r.category or '',
            'is_relay': r.swimmer.is_relay_team if r.swimmer else False,
        })

    db_program = ProgramItem.objects.filter(championship=champ).count()
    db_program_days = ProgramItem.objects.filter(championship=champ).values('day').distinct().count()
    db_medals = Medal.objects.filter(championship=champ).count()

    # ===== COMPARISON =====
    issues = []

    # 1. Total result count
    diff = len(parsed_results) - len(db_results)
    if diff != 0:
        pct = abs(diff) / max(len(db_results), 1) * 100
        if abs(diff) > 2:
            issues.append(f'RESULT COUNT: file={len(parsed_results)} db={len(db_results)} (diff={diff:+d}, {pct:.1f}%)')

    # 2. Build lookup sets for matching
    # Key: (normalized_swimmer, time_cs, normalized_event_name)
    def result_key(r):
        return (_norm(r['swimmer']), r['time_cs'],
                _norm(r['event']), r['gender'])

    parsed_set = Counter(result_key(r) for r in parsed_results)
    db_set = Counter(result_key(r) for r in db_results)

    in_file_not_db = parsed_set - db_set
    in_db_not_file = db_set - parsed_set

    if in_file_not_db:
        # Group by event for readability
        by_event = defaultdict(list)
        for (swimmer, tcs, event, gender), count in in_file_not_db.items():
            by_event[event].append((swimmer, tcs, gender, count))
        n = sum(in_file_not_db.values())
        issues.append(f'IN FILE NOT IN DB: {n} results across {len(by_event)} events')
        # Show up to 5 examples
        shown = 0
        for ev, swimmers in sorted(by_event.items()):
            for sw, tcs, g, cnt in swimmers[:2]:
                t = f'{tcs//6000}:{(tcs%6000)//100:02d}.{tcs%100:02d}' if tcs >= 6000 else f'{tcs//100}.{tcs%100:02d}'
                issues.append(f'  → {ev} {g} | {sw} {t}')
                shown += 1
                if shown >= 8:
                    break
            if shown >= 8:
                break

    if in_db_not_file:
        by_event = defaultdict(list)
        for (swimmer, tcs, event, gender), count in in_db_not_file.items():
            by_event[event].append((swimmer, tcs, gender, count))
        n = sum(in_db_not_file.values())
        issues.append(f'IN DB NOT IN FILE: {n} results across {len(by_event)} events')
        shown = 0
        for ev, swimmers in sorted(by_event.items()):
            for sw, tcs, g, cnt in swimmers[:2]:
                t = f'{tcs//6000}:{(tcs%6000)//100:02d}.{tcs%100:02d}' if tcs >= 6000 else f'{tcs//100}.{tcs%100:02d}'
                issues.append(f'  → {ev} {g} | {sw} {t}')
                shown += 1
                if shown >= 8:
                    break
            if shown >= 8:
                break

    # 3. Round coverage
    parsed_rounds = Counter(r['round'] for r in parsed_results if r['round'])
    db_rounds = Counter(r['round'] for r in db_results if r['round'])
    for rnd in set(list(parsed_rounds.keys()) + list(db_rounds.keys())):
        p = parsed_rounds.get(rnd, 0)
        d = db_rounds.get(rnd, 0)
        if p > 0 and d == 0:
            issues.append(f'ROUND MISSING IN DB: {rnd} ({p} results in file)')
        elif d > 0 and p == 0:
            pass  # DB has it, file doesn't — could be manual additions

    # 4. Gender check — look for gender mismatches on matched results
    gender_mismatches = 0
    for r in parsed_results:
        key = (_norm(r['swimmer']), r['time_cs'], _norm(r['event']))
        # Find matching DB result
        for dr in db_results:
            if (_norm(dr['swimmer']), dr['time_cs'], _norm(dr['event'])) == key:
                if r['gender'] and dr['gender'] and r['gender'] != dr['gender']:
                    gender_mismatches += 1
                break
    if gender_mismatches > 2:
        issues.append(f'GENDER MISMATCHES: {gender_mismatches} results have different gender in file vs DB')

    # 5. Program
    n_days = 1
    if champ.end_date and champ.date:
        n_days = (champ.end_date - champ.date).days + 1
    if parsed_program_count > 0 and db_program == 0:
        issues.append(f'PROGRAM: file has {parsed_program_count} items, DB has 0')
    if n_days >= 3 and db_program_days <= 1 and db_program > 0:
        issues.append(f'PROGRAM SPREAD: {n_days}-day meet but program only covers {db_program_days} day(s) — likely needs re-import or manual fix')

    return {
        'id': champ_id,
        'name': champ.name,
        'file_results': len(parsed_results),
        'db_results': len(db_results),
        'file_events': len(parsed_events_set),
        'db_medals': db_medals,
        'db_program': db_program,
        'parsed_program': parsed_program_count,
        'issues': issues,
        'errors': parse_errors,
        'match_pct': round(100 * (1 - len(in_file_not_db | in_db_not_file) /
                                  max(len(parsed_set | db_set), 1)), 1),
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--meet', type=int)
    args = parser.parse_args()

    SKIP_HUGE = {215, 259}  # 54k+ results, too slow over DB proxy

    if args.meet:
        r = audit_meet(args.meet)
        print(json.dumps(r, indent=2, default=str))
        return

    results = []
    for mid in sorted(FILE_MAP.keys()):
        if mid in SKIP_HUGE:
            print(f'\n{"="*70}')
            print(f'MEET {mid} — SKIPPED (too large for proxy)')
            results.append({'id': mid, 'skip': 'too large', 'name': '?'})
            continue
        print(f'\n{"="*70}')
        print(f'MEET {mid}', end=' — ', flush=True)
        try:
            r = audit_meet(mid)
            results.append(r)
            if r.get('skip'):
                print(f'{r["name"]}: SKIPPED ({r["skip"]})')
                continue
            name = r.get('name', '?')
            match = r.get('match_pct', 0)
            n_issues = len(r.get('issues', []))
            status = '✓ PERFECT' if match == 100 and n_issues == 0 else f'{match}% match'
            print(f'{name}: {status} (file={r["file_results"]} db={r["db_results"]})')
            if r.get('issues'):
                for iss in r['issues']:
                    print(f'  ⚠ {iss}')
            if r.get('errors'):
                for e in r['errors']:
                    print(f'  ✗ {e}')
        except Exception as e:
            print(f'CRASH: {e}')
            import traceback; traceback.print_exc()

    # ===== FINAL SUMMARY =====
    print(f'\n{"="*70}')
    print(f'FINAL SUMMARY')
    print(f'{"="*70}')
    total = len(results)
    perfect = [r for r in results if r.get('match_pct') == 100 and not r.get('issues')]
    close = [r for r in results if r.get('match_pct', 0) >= 95 and r not in perfect]
    problems = [r for r in results if r.get('match_pct', 0) < 95 and not r.get('skip')]
    skipped = [r for r in results if r.get('skip')]

    print(f'Total meets audited: {total}')
    print(f'  Perfect match (100%): {len(perfect)}')
    print(f'  Close match (≥95%):   {len(close)}')
    print(f'  Problems (<95%):      {len(problems)}')
    print(f'  Skipped:              {len(skipped)}')

    if problems:
        print(f'\nPROBLEM MEETS:')
        for r in sorted(problems, key=lambda x: x.get('match_pct', 0)):
            print(f'  [{r["id"]}] {r.get("name","?")} — {r.get("match_pct",0)}% match '
                  f'(file={r.get("file_results","?")} db={r.get("db_results","?")})')

    if close:
        print(f'\nCLOSE MATCHES (≥95%):')
        for r in sorted(close, key=lambda x: x.get('match_pct', 0)):
            print(f'  [{r["id"]}] {r.get("name","?")} — {r.get("match_pct",0)}% match '
                  f'(file={r.get("file_results","?")} db={r.get("db_results","?")})')


if __name__ == '__main__':
    main()
