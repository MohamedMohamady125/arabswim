"""Recompute Result.age_at_competition to the site-wide calendar-year basis.

Older rows were stored with a birthday-based age (off by up to one year from
the calendar-year age the whole site now uses: competition_year - birth_year).
This brings every result row in line.

Only rows backed by a known birth year/DOB are touched. A result whose age the
source file stated (and that already matches) is left alone when it is correct;
we always write the calendar-year value so the column is uniform.

SAFE BY DEFAULT: prints what would change and writes nothing. Pass --apply to
persist. Never wired into deploy — run it by hand after reviewing the dry run.
"""
from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help = 'Recompute Result.age_at_competition as calendar-year age (dry-run unless --apply).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='Persist changes (default is a dry run).')

    def handle(self, *args, **opts):
        from championships.models import Result

        qs = (Result.objects
              .filter(championship__date__isnull=False, swimmer__is_relay_team=False)
              .select_related('championship', 'swimmer'))

        changed = 0
        scanned = 0
        examples = []
        for r in qs.iterator(chunk_size=2000):
            sw = r.swimmer
            by = (sw.date_of_birth.year if sw.date_of_birth else sw.birth_year)
            if not by:
                continue
            scanned += 1
            calendar_age = r.championship.date.year - by
            if calendar_age < 0 or calendar_age > 120:
                continue  # garbage birth data — leave it, flag nothing
            if r.age_at_competition != calendar_age:
                changed += 1
                if len(examples) < 15:
                    examples.append(
                        f'  result #{r.id} ({sw.name}, {r.championship.date.year}): '
                        f'{r.age_at_competition} -> {calendar_age}')

        for line in examples:
            self.stdout.write(line)
        self.stdout.write(self.style.NOTICE(
            f'Scanned {scanned} dated results with a known birth year; '
            f'{changed} would change.'))

        if not opts['apply']:
            self.stdout.write(self.style.WARNING('Dry run — nothing written. Re-run with --apply.'))
            return

        with transaction.atomic():
            updated = 0
            for r in qs.iterator(chunk_size=2000):
                sw = r.swimmer
                by = (sw.date_of_birth.year if sw.date_of_birth else sw.birth_year)
                if not by:
                    continue
                calendar_age = r.championship.date.year - by
                if calendar_age < 0 or calendar_age > 120:
                    continue
                if r.age_at_competition != calendar_age:
                    r.age_at_competition = calendar_age
                    r.save(update_fields=['age_at_competition'])
                    updated += 1
        self.stdout.write(self.style.SUCCESS(f'Updated {updated} results.'))
