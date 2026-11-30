"""Backfill Record.result_date to the exact swim day.

Records were stored with the meet's opening date; a multi-day meet therefore
showed the same (start) date on every record. This recomputes each AUTO
record's date from the meet program (``records.auto.result_swim_date``).

Only AUTO records that link to a result are touched — hand-entered / manual
records keep the admin's date (manual edits always win). Dry run by default.
"""
from django.core.management.base import BaseCommand

from records.auto import result_swim_date
from records.models import Record


class Command(BaseCommand):
    help = "Recompute Record.result_date to the exact swim day from the meet program (AUTO records with a linked result)."

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write changes (default: dry run).')

    def handle(self, *args, **opts):
        qs = (Record.objects.filter(source='AUTO', result__isnull=False)
              .select_related('result', 'result__championship', 'result__swimmer', 'result__event'))
        total = qs.count()
        changed = []
        for rec in qs.iterator():
            new_date = result_swim_date(rec.result)
            if new_date and new_date != rec.result_date:
                rec.result_date = new_date
                changed.append(rec)
        self.stdout.write(f'{len(changed)} of {total} AUTO record(s) have a corrected swim date.')
        if opts['apply']:
            if changed:
                Record.objects.bulk_update(changed, ['result_date'], batch_size=500)
            self.stdout.write(self.style.SUCCESS(f'Updated {len(changed)}.'))
        else:
            self.stdout.write('Dry run — pass --apply to write.')
