"""Update swimmer birth years from a PDF's entry list pages."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Update swimmer birth years from entry list pages in an Omega PDF'

    def add_arguments(self, parser):
        parser.add_argument('pdf_path')
        parser.add_argument('championship_id', type=int)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        from importer.parsers.omega_parser import _extract_dob_map
        from importer.parsers.detector import _extract_simple
        from championships.models import Result
        from swimmers.models import Swimmer

        text = _extract_simple(options['pdf_path'])
        dob_map = _extract_dob_map(text)
        self.stdout.write(f'Found {len(dob_map)} DOBs in entry list')

        champ_id = options['championship_id']
        dry = options['dry_run']
        updated = 0

        swimmers = (Swimmer.objects
                    .filter(results__championship_id=champ_id, is_relay_team=False)
                    .distinct())

        for sw in swimmers:
            key = sw.name.upper().strip()
            dob = dob_map.get(key)
            if dob and not sw.birth_year:
                if not dry:
                    sw.birth_year = dob[0]
                    sw.save(update_fields=['birth_year'])
                updated += 1
                self.stdout.write(f'  {sw.name}: birth_year={dob[0]}')

        verb = 'Would update' if dry else 'Updated'
        self.stdout.write(self.style.SUCCESS(f'{verb} {updated} swimmers'))
