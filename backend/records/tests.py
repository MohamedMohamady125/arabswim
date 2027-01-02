from django.test import TestCase

from core.models import Country, Event
from swimmers.models import Swimmer
from championships.models import Championship, Result
from records.models import Record, IntermediateTime
from records.intermediates import leading_splits_cs, sync_intermediate_times
from records.auto import check_and_update_records


class _Fixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.e50 = Event.objects.create(name='50 M Freestyle', distance=50,
                                       stroke='Freestyle', sort_order=1)
        cls.e100 = Event.objects.create(name='100 M Freestyle', distance=100,
                                        stroke='Freestyle', sort_order=2)
        cls.e200im = Event.objects.create(name='200 M Individual Medley',
                                          distance=200,
                                          stroke='Individual Medley',
                                          sort_order=9)
        cls.swimmer = Swimmer.objects.create(
            name='Test SWIMMER', sex='M', nationality=cls.tun, birth_year=2000)
        cls.champ = Championship.objects.create(
            name='Test Meet', date='2026-01-10', pool='LCM', country=cls.tun)

    def _result(self, event, total_cs, splits):
        return Result.objects.create(
            championship=self.champ, event=event, swimmer=self.swimmer,
            nationality=self.tun, time_centiseconds=total_cs, splits=splits,
            round_type='Finals')


class LeadingSplitsTests(_Fixture):
    def test_per_lap_splits_yield_lead_in_time(self):
        # 100 free in 52.00 with laps 25.30 + 26.70: first 50 = 25.30
        r = self._result(self.e100, 5200, [
            {'distance': 50, 'time': '25.30'},
            {'distance': 100, 'time': '26.70'},
        ])
        self.assertEqual(leading_splits_cs(r), [(50, 2530)])

    def test_cumulative_splits_detected(self):
        # Same race stored cumulatively: 25.30 then 52.00
        r = self._result(self.e100, 5200, [
            {'distance': 50, 'time': '25.30'},
            {'distance': 100, 'time': '52.00'},
        ])
        self.assertEqual(leading_splits_cs(r), [(50, 2530)])

    def test_im_races_never_count(self):
        r = self._result(self.e200im, 14000, [
            {'distance': 50, 'time': '30.00'},
            {'distance': 100, 'time': '35.00'},
            {'distance': 150, 'time': '38.00'},
            {'distance': 200, 'time': '37.00'},
        ])
        self.assertEqual(leading_splits_cs(r), [])

    def test_unconfirmed_totals_rejected(self):
        # Splits that don't add up to the official time are unreliable
        r = self._result(self.e100, 5200, [
            {'distance': 50, 'time': '20.00'},
            {'distance': 100, 'time': '21.00'},
        ])
        self.assertEqual(leading_splits_cs(r), [])

    def test_sync_creates_rows_for_existing_events_only(self):
        r = self._result(self.e100, 5200, [
            {'distance': 50, 'time': '25.30'},
            {'distance': 100, 'time': '26.70'},
        ])
        rows = sync_intermediate_times(r)
        self.assertEqual(len(rows), 1)
        it = IntermediateTime.objects.get(result=r)
        self.assertEqual(it.event, self.e50)
        self.assertEqual(it.time_centiseconds, 2530)
        # Re-sync replaces, never duplicates
        sync_intermediate_times(r)
        self.assertEqual(IntermediateTime.objects.filter(result=r).count(), 1)


class SplitRecordTests(_Fixture):
    def test_first_lap_split_breaks_shorter_record(self):
        # Standing 50 free record: 25.40
        Record.objects.create(
            swimmer=self.swimmer, event=self.e50, record_type='NATIONAL',
            pool='LCM', time_centiseconds=2540, country=self.tun,
            result_date='2025-05-01')
        # 100 free whose first 50 is 25.30 — faster than the 50 record
        r = self._result(self.e100, 5200, [
            {'distance': 50, 'time': '25.30'},
            {'distance': 100, 'time': '26.70'},
        ])
        broken = check_and_update_records(r)
        self.assertIn('NATIONAL', broken)
        best50 = (Record.objects.filter(event=self.e50, record_type='NATIONAL')
                  .order_by('time_centiseconds').first())
        self.assertEqual(best50.time_centiseconds, 2530)
        self.assertEqual(best50.result, r)

    def test_slow_split_breaks_nothing(self):
        Record.objects.create(
            swimmer=self.swimmer, event=self.e50, record_type='NATIONAL',
            pool='LCM', time_centiseconds=2540, country=self.tun,
            result_date='2025-05-01')
        r = self._result(self.e100, 5600, [
            {'distance': 50, 'time': '27.00'},
            {'distance': 100, 'time': '29.00'},
        ])
        check_and_update_records(r)
        self.assertEqual(
            Record.objects.filter(event=self.e50).order_by(
                'time_centiseconds').first().time_centiseconds, 2540)


class StaleTimeResyncTests(_Fixture):
    """Editing the record-holding swim to a slower time hands the book to the
    real fastest swim instead of leaving a stale record."""

    def test_slower_edit_demotes_and_reawards(self):
        from records.sync import resync_result_records
        other = Swimmer.objects.create(name='Rival TUN', sex='M',
                                       nationality=self.tun, birth_year=2000)
        rival = Result.objects.create(
            championship=self.champ, event=self.e50, swimmer=other,
            nationality=self.tun, time_centiseconds=2600, round_type='Finals')
        check_and_update_records(rival)              # rival holds 26.00
        mine = Result.objects.create(
            championship=self.champ, event=self.e50, swimmer=self.swimmer,
            nationality=self.tun, time_centiseconds=2500, round_type='Finals')
        check_and_update_records(mine)               # I take it with 25.00
        nat = Record.objects.filter(event=self.e50, record_type='NATIONAL',
                                    pool='LCM', is_new=True)
        self.assertEqual(nat.count(), 1)
        self.assertEqual(nat.first().result_id, mine.id)

        # Admin corrects my swim to a SLOWER 27.00 — the book must fall back
        # to the rival's 26.00, not keep showing my old 25.00.
        mine.time_centiseconds = 2700
        mine.save(update_fields=['time_centiseconds'])
        resync_result_records(mine)
        current = Record.objects.filter(event=self.e50, record_type='NATIONAL',
                                         pool='LCM', is_new=True).order_by('time_centiseconds').first()
        self.assertEqual(current.result_id, rival.id)
        self.assertEqual(current.time_centiseconds, 2600)
        # No AUTO record anywhere still carries my stale 25.00.
        self.assertFalse(Record.objects.filter(
            event=self.e50, source='AUTO', time_centiseconds=2500).exists())


class RecordListPagingTests(_Fixture):
    """The record list is read whole by the site: page size is selectable,
    the order is stable, and a national book can be narrowed to a country."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.egy = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        for i in range(30):
            Record.objects.create(
                swimmer=cls.swimmer, event=cls.e50, record_type='NATIONAL',
                pool='LCM', time_centiseconds=2500 + i, is_new=True,
                country=cls.egy if i < 4 else cls.tun, result_date='2026-01-10')

    def get(self, **params):
        from rest_framework.test import APIClient
        resp = APIClient().get('/api/v1/records/', params)
        self.assertEqual(resp.status_code, 200)
        return resp.json()

    def test_page_size_param(self):
        d = self.get(is_new='true', page_size=500)
        self.assertEqual(d['count'], 30)
        self.assertEqual(len(d['results']), 30)
        self.assertEqual(len(self.get(is_new='true')['results']), 25)

    def test_pages_do_not_overlap_when_dates_tie(self):
        a = [r['id'] for r in self.get(page_size=15)['results']]
        b = [r['id'] for r in self.get(page_size=15, page=2)['results']]
        self.assertEqual(len(set(a) | set(b)), 30)

    def test_country_filter_and_country_ordering(self):
        self.assertEqual(self.get(country=self.egy.id)['count'], 4)
        d = self.get(ordering='country__name,-result_date', page_size=500)
        names = [r['country_detail']['name'] for r in d['results']]
        self.assertEqual(names, sorted(names))


class HandEnteredRecordTests(_Fixture):
    """Records added on the New Records page (by hand or Excel) show on New
    Records and in the record books, and never inside a meet."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.admin = get_user_model().objects.create_superuser('boss', 'b@example.com', 'pw')
        self.client.force_login(self.admin)
        from rest_framework.test import APIClient
        self.api = APIClient()
        self.api.force_authenticate(self.admin)
        self.mar = Country.objects.create(name='Morocco', code='MAR', region='ARAB')
        # a meet swim on file: 50 free in 23.00
        self.res = self._result(self.e50, 2300, [])

    def _post(self, **over):
        body = {'swimmer': self.swimmer.id, 'event': self.e50.id, 'record_type': 'NATIONAL',
                'pool': 'LCM', 'time_centiseconds': 2250, 'result_date': '2026-03-01',
                'meet_name': 'Away meet', 'country': self.mar.id, 'result': self.res.id}
        body.update(over)
        return self.api.post('/api/v1/records/', body, format='json')

    def test_manual_record_takes_the_chosen_country_and_never_a_result(self):
        r = self._post()
        self.assertEqual(r.status_code, 201, r.content)
        rec = Record.objects.get(pk=r.json()['id'])
        self.assertEqual(rec.country_id, self.mar.id)   # the country picked, not the swimmer's
        self.assertEqual(rec.source, 'MANUAL')
        self.assertIsNone(rec.result_id)                # a posted result id is ignored
        self.assertFalse(Record.objects.filter(result__championship=self.champ).exists())

    def test_national_record_without_country_falls_back_to_swimmer_nationality(self):
        r = self._post(country=None)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(Record.objects.get(pk=r.json()['id']).country_id, self.tun.id)

    def test_shows_in_new_records_and_the_record_book_not_in_the_meet(self):
        self._post(country=self.tun.id)
        new = self.api.get('/api/v1/records/', {'is_new': 'true'}).json()
        self.assertEqual([x['source'] for x in new['results']], ['MANUAL'])
        book = self.api.get('/api/v1/records/computed/',
                            {'scope': 'national', 'country': self.tun.id, 'pool': 'LCM'}).json()
        row = next(x for x in book if x['event_id'] == self.e50.id)
        self.assertEqual(row['time_centiseconds'], 2250)
        self.assertTrue(row['manual'])
        self.assertIsNone(row['championship_id'])
        self.assertIsNone(row['result_id'])
        # the book narrowed to that one meet still shows the meet's own swim
        meet_book = self.api.get('/api/v1/records/computed/',
                                 {'scope': 'national', 'country': self.tun.id, 'pool': 'LCM',
                                  'championship': self.champ.id}).json()
        self.assertEqual(next(x for x in meet_book if x['event_id'] == self.e50.id)['time_centiseconds'], 2300)
        # and the meet's own records list has nothing from the manual entry
        meet = self.api.get(f'/api/v1/championships/{self.champ.id}/records-broken/')
        self.assertEqual(meet.status_code, 200)
        self.assertNotIn('Away meet', meet.content.decode())

    def test_slower_manual_record_does_not_replace_a_faster_meet_swim(self):
        self._post(country=self.tun.id, time_centiseconds=2400)
        book = self.api.get('/api/v1/records/computed/',
                            {'scope': 'national', 'country': self.tun.id, 'pool': 'LCM'}).json()
        row = next(x for x in book if x['event_id'] == self.e50.id)
        self.assertEqual(row['time_centiseconds'], 2300)
        self.assertEqual(row['result_id'], self.res.id)

    def test_meet_import_never_prunes_a_hand_entered_record(self):
        self._post(country=self.tun.id, time_centiseconds=2400, result_date='2026-06-01')
        check_and_update_records(self.res)   # faster swim, earlier date
        self.assertTrue(Record.objects.filter(source='MANUAL', time_centiseconds=2400).exists())

    def test_excel_import_with_scope_and_country_chosen_in_the_dialog(self):
        import io
        from openpyxl import Workbook
        from django.core.files.uploadedfile import SimpleUploadedFile
        wb = Workbook(); ws = wb.active
        ws.append(['Swimmer', 'Event', 'Time', 'Date'])          # no Scope, no Country column
        ws.append(['Test SWIMMER', '50 M Freestyle', '22.10', '2026-04-02'])
        buf = io.BytesIO(); wb.save(buf)
        up = lambda: SimpleUploadedFile('r.xlsx', buf.getvalue())
        r = self.api.post('/api/v1/records/import-excel/', {'file': up(), 'record_type': 'NATIONAL'}, format='multipart')
        self.assertEqual(r.status_code, 400)                      # national needs a country
        r = self.api.post('/api/v1/records/import-excel/',
                          {'file': up(), 'record_type': 'NATIONAL', 'country': self.mar.id}, format='multipart')
        self.assertEqual(r.json()['created'], 1, r.content)
        rec = Record.objects.get(time_centiseconds=2210)
        self.assertEqual((rec.record_type, rec.country_id, rec.source, rec.result_id),
                         ('NATIONAL', self.mar.id, 'IMPORT', None))


class RecordCountryFollowsResultTests(_Fixture):
    """A record made before a nationality change was recorded must not stay
    in the book of a country the swim was not swum for."""

    def setUp(self):
        import datetime
        from swimmers.models import NationalityChange
        self.ksa = Country.objects.create(name='Saudi Arabia', code='KSA', region='GCC')
        # an older Tunisian record by someone else: 50 free in 23.50
        self.other = Swimmer.objects.create(name='Other TUNISIAN', sex='M', nationality=self.tun, birth_year=1998)
        old = Result.objects.create(swimmer=self.other, championship=self.champ, event=self.e50,
                                    nationality=self.tun, time_centiseconds=2350)
        check_and_update_records(old)
        # the swim: imported while the profile still said Tunisia
        self.res = self._result(self.e50, 2300, [])
        check_and_update_records(self.res)
        self.assertEqual(
            set(Record.objects.filter(swimmer=self.swimmer).values_list('record_type', 'country__code')),
            {('NATIONAL', 'TUN'), ('ARAB', 'TUN')})
        # admin records that he already swam for Saudi Arabia at that meet
        NationalityChange.objects.create(swimmer=self.swimmer, from_country=self.tun, to_country=self.ksa,
                                         effective_date=datetime.date(2026, 1, 9))
        self.swimmer.nationality = self.ksa
        self.swimmer.save(update_fields=['nationality'])

    def test_records_move_to_the_country_the_swim_was_swum_for(self):
        from swimmers.models import restamp_result_nationalities
        restamp_result_nationalities(self.swimmer)
        self.res.refresh_from_db()
        self.assertEqual(self.res.nationality_id, self.ksa.id)
        mine = set(Record.objects.filter(swimmer=self.swimmer).values_list('record_type', 'country__code'))
        self.assertEqual(mine, {('NATIONAL', 'KSA'), ('ARAB', 'KSA'), ('GCC', 'KSA')})
        # Tunisia's book goes back to its own fastest swimmer
        tun = Record.objects.filter(record_type='NATIONAL', country=self.tun, event=self.e50).order_by('time_centiseconds').first()
        self.assertEqual(tun.swimmer_id, self.other.id)
        self.assertFalse(Record.objects.filter(country=self.tun, swimmer=self.swimmer).exists())

    def test_running_it_again_changes_nothing(self):
        from records.sync import resync_swimmer_records
        from swimmers.models import restamp_result_nationalities
        restamp_result_nationalities(self.swimmer)
        before = sorted(Record.objects.values_list('id', 'country_id', 'record_type'))
        self.assertEqual(resync_swimmer_records(self.swimmer), {'relabelled': 0, 'removed': 0, 'created': 0})
        self.assertEqual(sorted(Record.objects.values_list('id', 'country_id', 'record_type')), before)

    def test_hand_entered_records_keep_their_country(self):
        from swimmers.models import restamp_result_nationalities
        manual = Record.objects.create(swimmer=self.swimmer, event=self.e100, record_type='NATIONAL', pool='LCM',
                                       time_centiseconds=5000, country=self.tun, result_date='2020-01-01',
                                       source='MANUAL')
        restamp_result_nationalities(self.swimmer)
        manual.refresh_from_db()
        self.assertEqual(manual.country_id, self.tun.id)


class RecordGoesWithItsResultTests(_Fixture):
    """Deleting a swim removes the record made from it and hands the record
    book back to the fastest swim still on file."""

    def setUp(self):
        self.other = Swimmer.objects.create(name='Other TUNISIAN', sex='M', nationality=self.tun, birth_year=1998)
        self.old = Result.objects.create(swimmer=self.other, championship=self.champ, event=self.e50,
                                         nationality=self.tun, time_centiseconds=2350)
        check_and_update_records(self.old)
        self.wrong = self._result(self.e50, 216, [])          # a typing slip that became the record
        check_and_update_records(self.wrong)
        self.assertEqual(Record.objects.filter(record_type='ARAB', event=self.e50).order_by('time_centiseconds').first().time_centiseconds, 216)

    def test_deleting_the_result_removes_its_records_and_restores_the_book(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.wrong.delete()
        self.assertFalse(Record.objects.filter(time_centiseconds=216).exists())
        self.assertFalse(Record.objects.filter(result__isnull=True, source='AUTO').exists())
        for scope in ('ARAB', 'NATIONAL'):
            best = Record.objects.filter(record_type=scope, event=self.e50).order_by('time_centiseconds').first()
            self.assertEqual((best.swimmer_id, best.time_centiseconds), (self.other.id, 2350))

    def test_hand_entered_records_survive(self):
        manual = Record.objects.create(swimmer=self.swimmer, event=self.e100, record_type='NATIONAL', pool='LCM',
                                       time_centiseconds=5000, country=self.tun, result_date='2020-01-01', source='MANUAL')
        with self.captureOnCommitCallbacks(execute=True):
            self.wrong.delete()
        self.assertTrue(Record.objects.filter(pk=manual.pk).exists())

    def test_command_cleans_records_left_behind_earlier(self):
        from io import StringIO
        from django.core.management import call_command
        # the old behaviour: the result vanished, the record stayed
        Record.objects.filter(result=self.wrong).update(result=None)
        Result.objects.filter(pk=self.wrong.pk)._raw_delete(Result.objects.db)
        out = StringIO()
        call_command('clean_orphan_records', stdout=out)                    # report only
        self.assertTrue(Record.objects.filter(time_centiseconds=216).exists())
        call_command('clean_orphan_records', '--apply', stdout=out)
        self.assertFalse(Record.objects.filter(time_centiseconds=216).exists())
        best = Record.objects.filter(record_type='ARAB', event=self.e50).order_by('time_centiseconds').first()
        self.assertEqual(best.time_centiseconds, 2350)


from datetime import date
from championships.models import ProgramItem
from records.auto import result_swim_date


class ResultSwimDateTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        self.ev = Event.objects.create(name='200 M Freestyle', distance=200, stroke='Freestyle', is_relay=False)
        self.champ = Championship.objects.create(name='Champs', date=date(2026, 11, 19), pool='LCM', country=self.eg)
        self.sw = Swimmer.objects.create(name='A One', sex='M', nationality=self.eg, club='Club A')
        self.result = Result.objects.create(swimmer=self.sw, championship=self.champ, event=self.ev,
                                            round_type='Finals', category='', team='Club A', time_centiseconds=11000)

    def test_uses_program_day(self):
        # event scheduled on day 3 (Finals) -> 19 Nov + 2 days = 21 Nov
        ProgramItem.objects.create(championship=self.champ, day=3, event=self.ev, gender='M', session='FINALS')
        self.assertEqual(result_swim_date(self.result), date(2026, 11, 21))

    def test_prefers_finals_day_over_heats(self):
        ProgramItem.objects.create(championship=self.champ, day=2, event=self.ev, gender='M', session='HEATS')
        ProgramItem.objects.create(championship=self.champ, day=3, event=self.ev, gender='M', session='FINALS')
        self.assertEqual(result_swim_date(self.result), date(2026, 11, 21))

    def test_falls_back_to_start_without_program(self):
        self.assertEqual(result_swim_date(self.result), date(2026, 11, 19))

    def test_mixed_gender_program_matches(self):
        ProgramItem.objects.create(championship=self.champ, day=2, event=self.ev, gender='X', session='FINALS')
        self.assertEqual(result_swim_date(self.result), date(2026, 11, 20))

    def test_new_record_stores_swim_day(self):
        ProgramItem.objects.create(championship=self.champ, day=4, event=self.ev, gender='M', session='FINALS')
        check_and_update_records(self.result)
        rec = Record.objects.filter(swimmer=self.sw, event=self.ev).first()
        self.assertIsNotNone(rec)
        self.assertEqual(rec.result_date, date(2026, 11, 22))

    def test_backfill_command_fixes_auto_not_manual(self):
        from django.core.management import call_command
        from io import StringIO
        ProgramItem.objects.create(championship=self.champ, day=3, event=self.ev, gender='M', session='FINALS')
        auto = Record.objects.create(swimmer=self.sw, event=self.ev, record_type='GCC', pool='LCM',
                                     time_centiseconds=11000, result_date=date(2026, 11, 19),
                                     result=self.result, source='AUTO')
        manual = Record.objects.create(swimmer=self.sw, event=self.ev, record_type='ARAB', pool='LCM',
                                       time_centiseconds=11000, result_date=date(2026, 11, 19),
                                       result=self.result, source='MANUAL')
        call_command('fix_record_dates', '--apply', stdout=StringIO())
        auto.refresh_from_db(); manual.refresh_from_db()
        self.assertEqual(auto.result_date, date(2026, 11, 21))   # corrected to the program day
        self.assertEqual(manual.result_date, date(2026, 11, 19))  # manual untouched


class StandardDistanceGuardTests(_Fixture):
    """Non-standard distances (e.g. 25 m) are never record-eligible."""

    def test_25m_swim_never_produces_a_record(self):
        from core.models import Event
        e25 = Event.objects.create(name='25 M Freestyle', distance=25,
                                   stroke='Freestyle', sort_order=0)
        r = Result.objects.create(
            championship=self.champ, event=e25, swimmer=self.swimmer,
            nationality=self.tun, time_centiseconds=1200, round_type='Finals')
        broken = check_and_update_records(r)
        self.assertEqual(broken, [])
        self.assertFalse(Record.objects.filter(event=e25).exists())

    def test_25m_split_of_50_free_does_not_mint_a_25m_record(self):
        # A 50 free stored with a 25 m split must still set the 50 record but
        # never a 25 m record, even when a 25 M event row exists.
        from core.models import Event
        Event.objects.create(name='25 M Freestyle', distance=25,
                             stroke='Freestyle', sort_order=0)
        r = self._result(self.e50, 2600, [
            {'distance': 25, 'time': '12.50'},
            {'distance': 50, 'time': '13.50'},
        ])
        check_and_update_records(r)
        self.assertTrue(Record.objects.filter(event=self.e50).exists())
        self.assertFalse(Record.objects.filter(event__distance=25).exists())

    def test_is_standard_event_helper(self):
        from records.standards import is_standard_event
        self.assertTrue(is_standard_event(self.e50))         # 50 free
        self.assertFalse(is_standard_event(
            Event.objects.create(name='25 M Backstroke', distance=25,
                                 stroke='Backstroke', sort_order=0)))
        self.assertFalse(is_standard_event(
            Event.objects.create(name='75 M Freestyle', distance=75,
                                 stroke='Freestyle', sort_order=0)))
        # 100 IM is short-course only
        imev = Event.objects.create(name='100 M Individual Medley', distance=100,
                                    stroke='Individual Medley', sort_order=0)
        self.assertFalse(is_standard_event(imev, pool='LCM'))
        self.assertTrue(is_standard_event(imev, pool='SCM'))

    def test_nonstandard_records_qs_finds_bad_rows(self):
        from records.standards import nonstandard_records_qs
        from datetime import date
        e25 = Event.objects.create(name='25 M Freestyle', distance=25,
                                   stroke='Freestyle', sort_order=0)
        bad = Record.objects.create(swimmer=self.swimmer, event=e25,
                                    record_type='ARAB', pool='LCM',
                                    time_centiseconds=1200,
                                    result_date=date(2026, 1, 10), source='AUTO')
        good = Record.objects.create(swimmer=self.swimmer, event=self.e50,
                                     record_type='ARAB', pool='LCM',
                                     time_centiseconds=2600,
                                     result_date=date(2026, 1, 10), source='AUTO')
        ids = set(nonstandard_records_qs().values_list('id', flat=True))
        self.assertIn(bad.id, ids)
        self.assertNotIn(good.id, ids)


class NonStandardEntryPathsBlockedTests(_Fixture):
    """The hand-entry API and the Excel import both refuse a non-standard
    event (25 m etc.) — a 25 m swim can never enter a record book."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        self.admin = get_user_model().objects.create_superuser('boss2', 'b2@example.com', 'pw')
        self.api = APIClient()
        self.api.force_authenticate(self.admin)
        self.e25 = Event.objects.create(name='25 M Freestyle', distance=25,
                                        stroke='Freestyle', sort_order=0)

    def test_hand_entered_25m_record_rejected(self):
        r = self.api.post('/api/v1/records/', {
            'swimmer': self.swimmer.id, 'event': self.e25.id,
            'record_type': 'ARAB', 'pool': 'SCM',
            'time_centiseconds': 1200, 'result_date': '2026-03-01',
        }, format='json')
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn('event', r.json())
        self.assertFalse(Record.objects.filter(event=self.e25).exists())

    def test_excel_import_25m_row_rejected(self):
        import io
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.append(['Swimmer', 'Event', 'Time', 'Scope', 'Pool', 'Date'])
        ws.append([self.swimmer.name, '25 M Freestyle', '12.50', 'Arab', 'SCM', '2026-03-01'])
        ws.append([self.swimmer.name, '50 M Freestyle', '22.50', 'Arab', 'LCM', '2026-03-01'])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = 'records.xlsx'
        r = self.api.post('/api/v1/records/import-excel/', {'file': buf}, format='multipart')
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual(data['created'], 1)
        self.assertEqual(len(data['errors']), 1)
        self.assertIn('standard distances', data['errors'][0]['error'])
        self.assertFalse(Record.objects.filter(event=self.e25).exists())
        self.assertTrue(Record.objects.filter(event=self.e50).exists())
