"""Find (and optionally delete) Record rows at non-standard distances.

A record must only exist for a standard competition distance (see
records/standards.py). Older data may hold rows minted from 25 m splits or
other junk distances before that rule existed. This reports them grouped by
event; with --apply it deletes them. Report only by default — nothing is
removed without --apply.
"""
from collections import Counter

from django.core.management.base import BaseCommand

from records.standards import nonstandard_records_qs


class Command(BaseCommand):
    help = 'Report Record rows at non-standard distances; delete them with --apply.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Delete the rows (default: report only)')

    def handle(self, *args, **opts):
        bad = list(nonstandard_records_qs().select_related('event', 'swimmer'))
        self.stdout.write(f'{len(bad)} record rows are at a non-standard distance:')
        by_event = Counter(
            f'{r.event.name} [{r.pool}/{r.record_type}]' for r in bad)
        for name, n in by_event.most_common():
            self.stdout.write(f'  {n:4d}  {name}')
        if not opts['apply']:
            self.stdout.write('Report only. Run again with --apply to delete them.')
            return
        n = len(bad)
        nonstandard_records_qs().delete()
        self.stdout.write(f'Deleted {n} non-standard record rows.')
