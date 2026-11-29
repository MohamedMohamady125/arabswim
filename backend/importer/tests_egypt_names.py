from django.test import TestCase

from core.models import Country
from swimmers.models import Swimmer
from importer.services import confirm_import, egyptian_name_format


class EgyptianNameFormatUnitTests(TestCase):
    def test_given_rest_all_caps(self):
        self.assertEqual(egyptian_name_format('Ahmed Mohamed Hassan'), 'Ahmed MOHAMED HASSAN')
        self.assertEqual(egyptian_name_format('Ahmed'), 'Ahmed')


class ImporterEgyptNameTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.sa = Country.objects.create(name='Saudi Arabia', code='KSA')

    def _preview(self, name, fmt=None, nat=''):
        meet = {'name': 'Meet X', 'date': '2025-06-01', 'pool': 'LCM'}
        if fmt:
            meet['format'] = fmt
        return {'meet': meet, 'events': [{
            'event_name': '100 M Freestyle', 'distance': 100, 'stroke': 'Freestyle',
            'gender': 'M', 'is_relay': False, 'round_type': 'Finals',
            'results': [{'swimmer_name': name, 'gender': 'M', 'category': '',
                         'time_centiseconds': 5600, 'birth_year': 0, 'nationality_code': nat}],
        }]}

    def test_egyptian_meet_excel_applies_given_rest_caps(self):
        confirm_import(self._preview('Ahmed Mohamed Hassan', fmt='excel'), {},
                       championship_details={'name': 'Cairo Meet', 'date': '2025-06-01',
                                             'pool': 'LCM', 'country': self.eg.id})
        self.assertTrue(Swimmer.objects.filter(name='Ahmed MOHAMED HASSAN').exists(),
                        list(Swimmer.objects.values_list('name', flat=True)))

    def test_non_egyptian_excel_keeps_exact_name(self):
        confirm_import(self._preview('Ahmed Mohamed Hassan', fmt='excel', nat='KSA'), {},
                       championship_details={'name': 'Riyadh Meet', 'date': '2025-06-02',
                                             'pool': 'LCM', 'country': self.sa.id})
        self.assertTrue(Swimmer.objects.filter(name='Ahmed Mohamed Hassan').exists(),
                        list(Swimmer.objects.values_list('name', flat=True)))


from django.core.management import call_command
from core.models import Event
from championships.models import Championship, Result


class EgyptBackfillTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100, stroke='Freestyle', is_relay=False)

    def test_backfill_reformats_egyptian_meet_swimmers(self):
        champ = Championship.objects.create(name='Cairo', date='2025-01-01', pool='LCM', country=self.eg)
        sw = Swimmer.objects.create(name='Ahmed Mohamed Hassan', sex='M', nationality=self.eg)
        Result.objects.create(swimmer=sw, championship=champ, event=self.ev,
                              round_type='Finals', category='', team='X', time_centiseconds=5600)
        call_command('reformat_egyptian_names')  # dry-run leaves it
        sw.refresh_from_db(); self.assertEqual(sw.name, 'Ahmed Mohamed Hassan')
        call_command('reformat_egyptian_names', '--apply')
        sw.refresh_from_db(); self.assertEqual(sw.name, 'Ahmed MOHAMED HASSAN')
