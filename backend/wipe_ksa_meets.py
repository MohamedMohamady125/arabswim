"""One-off: wipe all Saudi Arabia (KSA) championships + attached data.

Dry run by default; set APPLY=1 to delete. Run with DATABASE_URL pointed at
prod (see project memory: APPLY-guarded one-off prod scripts).

Deletes: KSA championships (Results/Medals/ProgramItems/Documents/Live/
prediction rows CASCADE with them) and Record rows computed from KSA results
(Record.result is SET_NULL, so they would otherwise linger pointing nowhere).
Keeps: swimmers (re-import rematches by name; manual edits preserved),
manual records (result already NULL), ImportJob + CalendarEvent rows
(championship FK goes NULL).
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arabswim.settings')
django.setup()

from championships.models import Championship, Result  # noqa: E402
from medals.models import Medal  # noqa: E402
from records.models import Record  # noqa: E402

APPLY = os.environ.get('APPLY') == '1'

champs = Championship.objects.filter(country__code='KSA')
results = Result.objects.filter(championship__in=champs)
medals = Medal.objects.filter(championship__in=champs)
records = Record.objects.filter(result__championship__in=champs)

print(f"KSA championships: {champs.count()}")
for c in champs.order_by('date').values('id', 'name', 'date'):
    print(f"  {c['id']}  {c['date']}  {c['name']}")
print(f"results: {results.count()}")
print(f"medals: {medals.count()}")
print(f"records from KSA results: {records.count()}")

# swimmers whose entire career is inside these meets (kept, reported only)
affected = set(results.values_list('swimmer_id', flat=True).distinct())
outside = set(Result.objects.filter(swimmer_id__in=affected)
              .exclude(championship__in=champs)
              .values_list('swimmer_id', flat=True).distinct())
print(f"swimmers in these meets: {len(affected)}; "
      f"would be left with no results: {len(affected - outside)} (kept)")

if APPLY:
    print("APPLY=1 — deleting…")
    n_rec = records.delete()
    n_ch = champs.delete()
    print("deleted records:", n_rec)
    print("deleted championships cascade:", n_ch)
    print("remaining KSA champs:",
          Championship.objects.filter(country__code='KSA').count())
else:
    print("dry run only — set APPLY=1 to delete")
