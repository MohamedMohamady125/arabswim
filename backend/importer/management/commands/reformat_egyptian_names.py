"""Backfill: reformat Egyptian swimmers' names to the site convention
"Given + rest ALL CAPS" (e.g. "Ahmed MOHAMED HASSAN").

A swimmer is Egyptian for this purpose if they have at least one result in an
Egyptian meet (championship country code EGY) or their nationality is EGY.
Dry-run by default; pass --apply to write. Relay teams are skipped.
"""
from django.core.management.base import BaseCommand
from django.db.models import Q

from championships.models import Result
from importer.services import egyptian_name_format
from swimmers.models import Swimmer


class Command(BaseCommand):
    help = "Reformat Egyptian swimmers' names to 'Given + rest ALL CAPS'."

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Write the changes (otherwise dry-run).')

    def handle(self, *args, **opts):
        apply = opts['apply']
        egy_meet_ids = set(Result.objects
                           .filter(championship__country__code='EGY', swimmer__is_relay_team=False)
                           .values_list('swimmer_id', flat=True))
        egy_nat_ids = set(Swimmer.objects
                          .filter(nationality__code='EGY', is_relay_team=False)
                          .values_list('id', flat=True))
        ids = egy_meet_ids | egy_nat_ids
        changed = 0
        samples = []
        for sw in Swimmer.objects.filter(id__in=ids).iterator():
            new = egyptian_name_format(sw.name)
            if new != sw.name:
                changed += 1
                if len(samples) < 20:
                    samples.append((sw.name, new))
                if apply:
                    sw.name = new
                    sw.save(update_fields=['name'])
        mode = 'APPLIED' if apply else 'DRY-RUN (no changes written)'
        self.stdout.write(f'Egyptian swimmers considered: {len(ids)}')
        for old, new in samples:
            self.stdout.write(f'  {old!r} -> {new!r}')
        if changed > len(samples):
            self.stdout.write(f'  … and {changed - len(samples)} more')
        self.stdout.write(f'{mode}: {changed} name(s) reformatted.')
