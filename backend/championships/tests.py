"""Tests for TC-file category inference (championships.categories).

Mirrors the real-world case that motivated the feature: a Tunisian national
meet where most events are categorized (Minimes/Cadets/Seniors...) but a few
events come from a "toutes catégories" file — no category, and a single
merged 1..N ranking across all age groups.
"""
from django.test import TestCase

from core.models import Country, Event
from swimmers.models import Swimmer
from championships.models import Championship, Classification, Result
from championships.categories import infer_blank_categories
from medals.models import Medal
from medals.utils import recompute_medals


class TCMeetTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.country = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.national = Classification.objects.create(name='National')
        cls.fly = Event.objects.create(name='50 M Butterfly', distance=50,
                                       stroke='Butterfly', is_relay=False)
        cls.free = Event.objects.create(name='50 M Freestyle', distance=50,
                                        stroke='Freestyle', is_relay=False)
        cls.champ = Championship.objects.create(
            name='Championnat National', date='2026-07-27', pool='LCM',
            country=cls.country, classification=cls.national)

    def _swimmer(self, name, sex='F'):
        return Swimmer.objects.create(name=name, sex=sex, nationality=self.country)

    def _result(self, swimmer, event, time_cs, category='', round_type='Finals',
                rank=None, age=None):
        return Result.objects.create(
            swimmer=swimmer, championship=self.champ, event=event,
            round_type=round_type, category=category, time_centiseconds=time_cs,
            original_rank=rank, age_at_competition=age)

    def _tc_meet(self):
        """Categorized 50 fly + TC 50 free with a merged 1..6 Finale A.

        Free final by time: senior1, minime1, senior2, cadet1, minime2, cadet2
        — so per-category podiums differ from the merged top 3.
        """
        self.sr1, self.sr2 = self._swimmer('SR One'), self._swimmer('SR Two')
        self.cd1, self.cd2 = self._swimmer('CD One'), self._swimmer('CD Two')
        self.mn1, self.mn2 = self._swimmer('MN One'), self._swimmer('MN Two')
        # Categorized event: establishes swimmer→category for most swimmers
        # and the meet's (sex, age)→category map.
        for sw, cat, t, rk, age in [
                (self.sr1, 'Seniors/Juniors', 2900, 1, 19),
                (self.cd1, 'Cadets', 3000, 1, 16),
                (self.cd2, 'Cadets', 3050, 2, 16),
                (self.mn1, 'Minimes', 3100, 1, 14)]:
            self._result(sw, self.fly, t, category=cat, rank=rk, age=age)
        # TC event: blank categories, merged open ranking 1..6.
        for sw, t, rk, age in [
                (self.sr1, 2700, 1, 19), (self.mn1, 2750, 2, 14),
                (self.sr2, 2800, 3, 19), (self.cd1, 2850, 4, 16),
                (self.mn2, 2900, 5, 14), (self.cd2, 2950, 6, 16)]:
            self._result(sw, self.free, t, rank=rk, age=age)

class InferBlankCategoriesTests(TCMeetTestCase):
    def test_categories_inferred_from_own_swims_and_age_map(self):
        self._tc_meet()
        updated = infer_blank_categories(self.champ)
        self.assertEqual(updated, 6)
        cats = {r.swimmer.name: r.category
                for r in Result.objects.filter(event=self.free)}
        self.assertEqual(cats, {
            'SR One': 'Seniors/Juniors',   # own categorized swim
            'CD One': 'Cadets', 'CD Two': 'Cadets',
            'MN One': 'Minimes',
            'SR Two': 'Seniors/Juniors',   # age-map fallback (19 → S/J)
            'MN Two': 'Minimes',           # age-map fallback (14 → Minimes)
        })

    def test_merged_open_ranks_become_per_category_ranks(self):
        self._tc_meet()
        infer_blank_categories(self.champ)
        ranks = {r.swimmer.name: r.original_rank
                 for r in Result.objects.filter(event=self.free)}
        self.assertEqual(ranks, {
            'SR One': 1, 'SR Two': 2,   # was 1, 3
            'MN One': 1, 'MN Two': 2,   # was 2, 5
            'CD One': 1, 'CD Two': 2,   # was 4, 6
        })

    def test_every_category_gets_its_own_podium(self):
        self._tc_meet()
        infer_blank_categories(self.champ)
        recompute_medals(self.champ)
        free_golds = {m.swimmer.name
                      for m in Medal.objects.filter(championship=self.champ,
                                                    result__event=self.free,
                                                    medal_type='GOLD')}
        self.assertEqual(free_golds, {'SR One', 'MN One', 'CD One'})

    def test_ambiguous_age_is_never_guessed(self):
        self._tc_meet()
        # Same age appears in two categories elsewhere in the meet → the age
        # map must refuse to categorize an unknown 16-year-old.
        self._result(self._swimmer('Edge Girl'), self.fly, 3200,
                     category='Minimes', rank=2, age=16)
        stray = self._result(self._swimmer('Unknown'), self.free, 3000,
                             rank=7, age=16)
        infer_blank_categories(self.champ)
        stray.refresh_from_db()
        self.assertEqual(stray.category, '')

    def test_untouched_on_international_meets(self):
        self.champ.classification = Classification.objects.create(name='International')
        self.champ.save()
        self._tc_meet()
        self.assertEqual(infer_blank_categories(self.champ), 0)
        self.assertEqual(
            Result.objects.filter(event=self.free).exclude(category='').count(), 0)

    def test_noop_when_meet_has_no_categorized_results(self):
        sw = self._swimmer('Solo')
        self._result(sw, self.free, 2700, rank=1, age=19)
        self.assertEqual(infer_blank_categories(self.champ), 0)

    def test_relay_placeholders_are_ignored(self):
        self._tc_meet()
        relay = Event.objects.create(name='4x100 M Freestyle Relay', distance=400,
                                     stroke='Freestyle', is_relay=True)
        club = Swimmer.objects.create(name='EST', sex='F', nationality=self.country,
                                      is_relay_team=True)
        r = self._result(club, relay, 24000, rank=1)
        infer_blank_categories(self.champ)
        r.refresh_from_db()
        self.assertEqual(r.category, '')

    def test_idempotent(self):
        self._tc_meet()
        self.assertEqual(infer_blank_categories(self.champ), 6)
        self.assertEqual(infer_blank_categories(self.champ), 0)

    def test_tc_signature_sets_open_podium_flag(self):
        self._tc_meet()
        self.assertFalse(self.champ.has_open_podium)
        infer_blank_categories(self.champ)
        self.champ.refresh_from_db()
        self.assertTrue(self.champ.has_open_podium)

    def test_non_tunisian_meet_does_not_auto_set_open_podium(self):
        """Non-Tunisian meets with mixed blank/categorized results should
        still infer categories but NOT auto-set has_open_podium."""
        uae = Country.objects.create(name='UAE', code='UAE', region='ARAB')
        other_cls = Classification.objects.create(name='Other')
        champ = Championship.objects.create(
            name='Hamilton Aquatics SC', date='2026-01-15', pool='SCM',
            country=uae, classification=other_cls)
        sw = Swimmer.objects.create(name='Test Swimmer', sex='F', nationality=uae)
        # Categorized result
        Result.objects.create(
            swimmer=sw, championship=champ, event=self.free,
            round_type='Finals', category='15-16', time_centiseconds=3000,
            original_rank=1, age_at_competition=15)
        # Blank-category result (same swimmer, different event)
        Result.objects.create(
            swimmer=sw, championship=champ, event=self.fly,
            round_type='Finals', category='', time_centiseconds=3200,
            original_rank=1, age_at_competition=15)
        infer_blank_categories(champ)
        champ.refresh_from_db()
        self.assertFalse(champ.has_open_podium)
        # But category should still be inferred
        blank_result = Result.objects.get(championship=champ, event=self.fly)
        self.assertEqual(blank_result.category, '15-16')


class OpenPodiumTests(TCMeetTestCase):
    """TC meets award an open podium per event on top of category podiums,
    so the same swim can earn two medals (e.g. category gold + open gold)."""

    def _medals(self, event, scope):
        return {(m.swimmer.name, m.medal_type)
                for m in Medal.objects.filter(championship=self.champ,
                                              result__event=event, scope=scope)}

    def test_open_podium_awarded_across_categories(self):
        self._tc_meet()
        infer_blank_categories(self.champ)
        recompute_medals(self.champ)
        # Open podium = top 3 by time across all categories.
        self.assertEqual(self._medals(self.free, 'OPEN'), {
            ('SR One', 'GOLD'), ('MN One', 'SILVER'), ('SR Two', 'BRONZE')})
        self.assertEqual(self._medals(self.fly, 'OPEN'), {
            ('SR One', 'GOLD'), ('CD One', 'SILVER'), ('CD Two', 'BRONZE')})
        # Category podiums are untouched — SR One holds both golds in free.
        self.assertIn(('SR One', 'GOLD'), self._medals(self.free, 'CATEGORY'))
        self.assertEqual(
            Medal.objects.filter(championship=self.champ, swimmer=self.sr1,
                                 result__event=self.free,
                                 medal_type='GOLD').count(), 2)

    def test_no_open_podium_without_flag(self):
        # A plain categorized national meet (no TC file) keeps single podiums.
        self._tc_meet()
        for r in Result.objects.filter(event=self.free):
            r.category = 'Seniors/Juniors'
            r.save(update_fields=['category'])
        recompute_medals(self.champ)
        self.assertFalse(
            Medal.objects.filter(championship=self.champ, scope='OPEN').exists())

    def test_heats_only_category_with_merged_ranks_gets_reranked(self):
        # Real-world Benjamins case: rows created from the TC file first, then
        # categorized by the dedupe when the per-category file merged in.
        # No blanks remain, but the small category swam Séries only and kept
        # merged open ranks (32, 38...) — its Séries classement IS its podium.
        self._tc_meet()
        infer_blank_categories(self.champ)  # sets has_open_podium
        bj1, bj2 = self._swimmer('BJ One'), self._swimmer('BJ Two')
        r1 = self._result(bj1, self.free, 3400, category='Benjamins',
                          round_type='Heats', rank=32, age=11)
        r2 = self._result(bj2, self.free, 3500, category='Benjamins',
                          round_type='Heats', rank=38, age=11)
        # Prelims below a final must keep their rank untouched.
        pre = self._result(self.sr2, self.free, 2810, category='Seniors/Juniors',
                           round_type='Heats', rank=3, age=19)
        self.assertEqual(infer_blank_categories(self.champ), 0)
        r1.refresh_from_db(); r2.refresh_from_db(); pre.refresh_from_db()
        self.assertEqual((r1.original_rank, r2.original_rank), (1, 2))
        self.assertEqual(pre.original_rank, 3)
        recompute_medals(self.champ)
        cat_medals = self._medals(self.free, 'CATEGORY')
        self.assertIn(('BJ One', 'GOLD'), cat_medals)
        self.assertIn(('BJ Two', 'SILVER'), cat_medals)

    def test_relay_legs_get_open_medals_too(self):
        self._tc_meet()
        infer_blank_categories(self.champ)
        relay = Event.objects.create(name='4x50 M Freestyle Relay', distance=200,
                                     stroke='Freestyle', is_relay=True)
        club_a = Swimmer.objects.create(name='ASCNS', sex='F', is_relay_team=True,
                                        nationality=self.country)
        club_b = Swimmer.objects.create(name='EST', sex='F', is_relay_team=True,
                                        nationality=self.country)
        # Two category podiums (each squad wins its category)...
        Result.objects.create(
            swimmer=club_a, championship=self.champ, event=relay,
            round_type='Finals', category='Seniors/Juniors',
            time_centiseconds=11000, original_rank=1,
            relay_swimmers=[{'name': 'SR One'}])
        Result.objects.create(
            swimmer=club_b, championship=self.champ, event=relay,
            round_type='Finals', category='Cadets',
            time_centiseconds=11500, original_rank=1,
            relay_swimmers=[{'name': 'CD One'}])
        recompute_medals(self.champ)
        # ...plus one open podium across categories, by time.
        open_medals = {(m.swimmer.name, m.medal_type)
                       for m in Medal.objects.filter(
                           championship=self.champ, result__event=relay,
                           scope='OPEN')}
        self.assertEqual(open_medals, {
            ('ASCNS', 'GOLD'), ('SR One', 'GOLD'),
            ('EST', 'SILVER'), ('CD One', 'SILVER')})


class LiveResultsTests(TestCase):
    """Live-results mode: day tiles, session log, finish button, public list."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model
        cls.country = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        cls.event = Event.objects.create(name='100 M Freestyle', distance=100,
                                         stroke='Freestyle', is_relay=False)
        cls.champ = Championship.objects.create(
            name='Live Meet', date='2026-08-12', end_date='2026-08-14',
            pool='LCM', country=cls.country, is_calendar_only=True, is_live=True)
        cls.admin = get_user_model().objects.create_user(
            username='admin', password='x', role='ADMIN')
        cls.swimmer = Swimmer.objects.create(name='Ali TAMER', sex='M',
                                             nationality=cls.country)
        cls.result = Result.objects.create(
            swimmer=cls.swimmer, championship=cls.champ, event=cls.event,
            round_type='Finals', time_centiseconds=5000, original_rank=1)

    def test_live_endpoint_builds_day_tiles_with_sessions(self):
        from championships.models import LiveSession
        LiveSession.objects.create(championship=self.champ, day=2,
                                   round_summary='Heats', results_added=40)
        res = self.client.get(f'/api/v1/championships/{self.champ.id}/live/')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['is_live'])
        self.assertEqual(len(data['days']), 3)  # 12–14 Aug
        self.assertEqual(data['days'][0]['date'], '2026-08-12')
        self.assertEqual(data['days'][1]['sessions'][0]['round_summary'], 'Heats')
        self.assertEqual(data['total_results'], 1)

    def test_finish_live_finalizes_meet_and_awards_medals(self):
        self.client.force_login(self.admin)
        res = self.client.post(
            f'/api/v1/championships/{self.champ.id}/finish-live/')
        self.assertEqual(res.status_code, 200)
        self.champ.refresh_from_db()
        self.assertFalse(self.champ.is_live)
        self.assertFalse(self.champ.is_calendar_only)  # promoted to real meet
        self.assertTrue(Medal.objects.filter(championship=self.champ,
                                             swimmer=self.swimmer,
                                             medal_type='GOLD').exists())

    def test_finish_live_requires_admin(self):
        res = self.client.post(
            f'/api/v1/championships/{self.champ.id}/finish-live/')
        self.assertIn(res.status_code, (401, 403))
        self.champ.refresh_from_db()
        self.assertTrue(self.champ.is_live)

    def test_live_now_lists_only_live_meets(self):
        Championship.objects.create(name='Old Meet', date='2026-01-01',
                                    pool='LCM', country=self.country)
        res = self.client.get('/api/v1/championships/live-now/')
        self.assertEqual(res.status_code, 200)
        names = [m['name'] for m in res.json()]
        self.assertEqual(names, ['Live Meet'])
        self.assertEqual(res.json()[0]['results_count'], 1)

    def test_record_live_session_logs_upload_and_flips_live(self):
        from importer.views import _record_live_session
        from championships.models import LiveSession
        quiet = Championship.objects.create(
            name='Quiet Meet', date='2026-08-12', pool='LCM',
            country=self.country, is_calendar_only=True)
        _record_live_session(
            result={'championship_id': quiet.id, 'created_results': 25},
            preview={'events': [{'round_type': 'Heats'},
                                {'round_type': 'Finals'},
                                {'round_type': 'Heats'}]},
            live_day='1', live_source='PDF', live_label='day1_heats.pdf')
        quiet.refresh_from_db()
        self.assertTrue(quiet.is_live)
        s = LiveSession.objects.get(championship=quiet)
        self.assertEqual((s.day, s.round_summary, s.results_added, s.label),
                         (1, 'Heats, Finals', 25, 'day1_heats.pdf'))

    def test_record_live_session_ignores_bad_day(self):
        from importer.views import _record_live_session
        from championships.models import LiveSession
        _record_live_session(result={'championship_id': self.champ.id},
                             preview={}, live_day='not-a-day',
                             live_source='PDF', live_label='')
        self.assertFalse(LiveSession.objects.exists())


class QuickStatsMedalScopeTests(TestCase):
    """Overview medals: National/Other meets rank medals by CLUB; any other
    classification (international) keeps the by-country table."""

    @classmethod
    def setUpTestData(cls):
        from rest_framework.test import APIClient
        cls.client_api = APIClient
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.fra = Country.objects.create(name='France', code='FRA', region='OTHER')
        cls.national = Classification.objects.create(name='National')
        cls.arab = Classification.objects.create(name='Arab')
        cls.free = Event.objects.create(name='50 M Freestyle', distance=50,
                                        stroke='Freestyle', is_relay=False)
        cls.champ = Championship.objects.create(
            name='Nationaux', date='2026-07-01', pool='LCM',
            country=cls.tun, classification=cls.national, is_published=True)
        s1 = Swimmer.objects.create(name='A One', sex='M', nationality=cls.tun)
        s2 = Swimmer.objects.create(name='B Two', sex='M', nationality=cls.tun)
        r1 = Result.objects.create(swimmer=s1, championship=cls.champ, event=cls.free,
                                   round_type='Finals', time_centiseconds=2500,
                                   team='CN TUNIS', nationality=cls.tun)
        r2 = Result.objects.create(swimmer=s2, championship=cls.champ, event=cls.free,
                                   round_type='Finals', time_centiseconds=2600,
                                   team='EST', nationality=cls.tun)
        Medal.objects.create(swimmer=s1, championship=cls.champ, event=cls.free,
                             medal_type='GOLD', result=r1, nationality=cls.tun)
        Medal.objects.create(swimmer=s2, championship=cls.champ, event=cls.free,
                             medal_type='SILVER', result=r2, nationality=cls.tun)

    def _stats(self):
        return self.client_api().get(
            f'/api/v1/championships/quick-stats/?championship={self.champ.id}').data

    def test_national_meet_medals_by_club(self):
        medals = self._stats()['medals']
        self.assertEqual(medals['scope'], 'club')
        self.assertEqual([r['name'] for r in medals['table']], ['CN TUNIS', 'EST'])
        self.assertEqual(medals['table'][0]['gold'], 1)
        self.assertEqual(medals['total'], 2)

    def test_international_meet_medals_by_country(self):
        Championship.objects.filter(pk=self.champ.pk).update(classification=self.arab)
        medals = self._stats()['medals']
        self.assertEqual(medals['scope'], 'country')
        self.assertEqual(medals['table'][0]['code'], 'TUN')
        self.assertEqual(medals['table'][0]['total'], 2)


class CalendarLinkedFilterTests(TestCase):
    """?calendar_linked=1 returns only meets manually added on the Calendar
    page (those with a linked CalendarEvent) — the calendar is independent
    of the imported-meets pool."""

    @classmethod
    def setUpTestData(cls):
        from calendar_app.models import CalendarEvent
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.imported = Championship.objects.create(
            name='Imported Nationals', date='2026-05-01', pool='LCM',
            country=cls.tun, is_published=True)
        cls.manual = Championship.objects.create(
            name='Calendar Meet', date='2026-08-01', pool='LCM',
            country=cls.tun, is_published=True, is_calendar_only=True)
        CalendarEvent.objects.create(title='Calendar Meet', date='2026-08-01',
                                     event_type='MEET', championship=cls.manual)
        # Two events on one meet must not duplicate or inflate its row
        CalendarEvent.objects.create(title='Calendar Meet day 2', date='2026-08-02',
                                     event_type='MEET', championship=cls.manual)

    def test_calendar_linked_returns_only_manual_meets(self):
        res = self.client.get('/api/v1/championships/',
                              {'calendar_linked': 1, 'include_calendar_only': 1, 'page_size': 100})
        names = [c['name'] for c in res.data['results']]
        self.assertEqual(names, ['Calendar Meet'])

    def test_without_flag_imported_meets_still_listed(self):
        res = self.client.get('/api/v1/championships/', {'page_size': 100})
        names = [c['name'] for c in res.data['results']]
        self.assertIn('Imported Nationals', names)


class MeetPhotoEditTests(TestCase):
    """Replacing a meet photo through the edit form must save (the change
    log used to crash on image fields)."""

    def test_patch_with_photo_saves_and_is_logged(self):
        import io
        import tempfile
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image
        from rest_framework.test import APIClient
        from championships.models import Championship
        from core.models import ChangeLog
        user = get_user_model().objects.create_superuser('boss', 'b@example.com', 'pw')
        if hasattr(user, 'role'):
            user.role = 'ADMIN'
            user.save()
        meet = Championship.objects.create(name='Meet', date='2026-01-01', pool='LCM')
        api = APIClient()
        api.force_authenticate(user)
        buf = io.BytesIO()
        Image.new('RGB', (1600, 900), (10, 20, 30)).save(buf, format='JPEG')
        with tempfile.TemporaryDirectory() as tmp, override_settings(MEDIA_ROOT=tmp):
            for _ in range(2):   # first upload, then a replacement
                r = api.patch(f'/api/v1/championships/{meet.id}/',
                              {'name': 'Meet', 'meet_photo': SimpleUploadedFile('p.jpg', buf.getvalue(), content_type='image/jpeg')},
                              format='multipart')
                self.assertEqual(r.status_code, 200, r.content[:300])
            meet.refresh_from_db()
            self.assertRegex(meet.meet_photo.name, r'^championships/photos/p-[0-9a-f]{10}\w*\.jpg$')
            log = ChangeLog.objects.filter(model_label='championships.championship', object_id=meet.id).first()
            self.assertIn('meet_photo', log.changes)


class TopPerformersArabWomenTests(TestCase):
    """Top performances: the Arab + Women's filter must have swims to show even
    when 30+ non-Arab women out-point every Arab woman."""

    def test_arab_women_are_in_the_list_at_an_international_meet(self):
        from rest_framework.test import APIClient
        from core.models import Country, Event
        from swimmers.models import Swimmer
        from championships.models import Championship, Result
        jpn = Country.objects.create(name='Japan', code='JPN', region='OTHER')
        egy = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        ev = Event.objects.create(name='50 M Freestyle', distance=50, stroke='Freestyle', sort_order=1)
        meet = Championship.objects.create(name='World Meet', date='2026-11-01', pool='LCM', country=jpn)
        for i in range(35):
            s = Swimmer.objects.create(name=f'Fast WOMAN{i}', sex='F', nationality=jpn, birth_year=2005)
            Result.objects.create(championship=meet, event=ev, swimmer=s, nationality=jpn,
                                  time_centiseconds=2500 + i, fina_points=900 - i, round_type='Finals')
        arab = Swimmer.objects.create(name='Arab WOMAN', sex='F', nationality=egy, birth_year=2005)
        Result.objects.create(championship=meet, event=ev, swimmer=arab, nationality=egy,
                              time_centiseconds=2900, fina_points=600, round_type='Finals')
        r = APIClient().get(f'/api/v1/championships/{meet.id}/stats/')
        self.assertEqual(r.status_code, 200)
        top = r.json()['top_performers']
        self.assertIn('Arab WOMAN', [t['swimmer_name'] for t in top if t['is_arab'] and t['gender'] == 'F'])
        self.assertEqual(sum(1 for t in top if not t['is_arab']), 30)
        self.assertEqual([t['fina_points'] for t in top], sorted((t['fina_points'] for t in top), reverse=True))


class QuickStatsAgreeWithTabsTests(TestCase):
    """The Overview/Home tiles and the meet's Highlights tabs share one
    definition: a personal best beats a time the swimmer had before the
    meet, and a broken record beats an existing pre-meet best."""

    @classmethod
    def setUpTestData(cls):
        from rest_framework.test import APIClient
        cls.client_api = APIClient
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.arab = Classification.objects.create(name='Arab')
        cls.free = Event.objects.create(name='50 M Freestyle', distance=50,
                                        stroke='Freestyle', is_relay=False)
        cls.back = Event.objects.create(name='50 M Backstroke', distance=50,
                                        stroke='Backstroke', is_relay=False)
        old = Championship.objects.create(
            name='Old', date='2025-07-01', pool='LCM', country=cls.tun,
            classification=cls.arab, is_published=True)
        cls.champ = Championship.objects.create(
            name='New', date='2026-07-01', pool='LCM', country=cls.tun,
            classification=cls.arab, is_published=True)
        cls.vet = Swimmer.objects.create(name='Vet ERAN', sex='M', nationality=cls.tun)
        cls.rookie = Swimmer.objects.create(name='New COMER', sex='M', nationality=cls.tun)

        def swim(sw, champ, event, cs):
            Result.objects.create(swimmer=sw, championship=champ, event=event,
                                  round_type='Finals', time_centiseconds=cs,
                                  nationality=cls.tun)
        swim(cls.vet, old, cls.free, 2600)
        swim(cls.vet, cls.champ, cls.free, 2500)      # beats his 26.00: PB + record
        swim(cls.rookie, cls.champ, cls.free, 2700)   # first-ever swim: not a PB
        swim(cls.rookie, cls.champ, cls.back, 3000)   # first-ever time in the event: no record broken

    def _get(self, path):
        return self.client_api().get(f'/api/v1/championships/{path}').data

    def test_personal_best_tile_matches_the_tab_list(self):
        qs = self._get(f'quick-stats/?championship={self.champ.id}')
        listed = self._get(f'{self.champ.id}/stats/')['personal_bests']
        self.assertEqual([p['swimmer_name'] for p in listed], ['Vet ERAN'])
        self.assertEqual(listed[0]['previous_best'], '26.00')
        self.assertEqual(qs['counts']['personal_bests'], len(listed))
        self.assertEqual(qs['performance']['most_pbs']['count'], 1)
        self.assertEqual(qs['performance']['most_pbs']['name'], 'Vet ERAN')

    def test_no_previous_times_means_no_personal_bests(self):
        Result.objects.filter(championship__name='Old').delete()
        qs = self._get(f'quick-stats/?championship={self.champ.id}')
        self.assertEqual(qs['counts']['personal_bests'], 0)
        self.assertIsNone(qs['performance']['most_pbs'])
        self.assertEqual(self._get(f'{self.champ.id}/stats/')['personal_bests'], [])

    def test_records_tile_matches_the_records_tab(self):
        qs = self._get(f'quick-stats/?championship={self.champ.id}')
        tab = self._get(f'{self.champ.id}/records-broken/')
        # 50 Free: Arab + Tunisian national; 50 Back had no previous time
        self.assertEqual(sorted(r['scope'] for r in tab), ['arab', 'national'])
        self.assertEqual(qs['records']['total'], len(tab))
        self.assertEqual(qs['counts']['records'], len(tab))
        self.assertEqual(qs['progress']['records_broken'], len(tab))
        self.assertEqual({t['type']: t['count'] for t in qs['records']['by_type']},
                         {'ARAB': 1, 'NATIONAL': 1})


class ZoneCountryGuardTests(TestCase):
    """A meet's zone must belong to its host country — the calendar and
    importer UIs scope the list, this guards the API itself."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model
        from core.models import Country
        from zones.models import Zone
        cls.egy = Country.objects.create(name='Egypt', code='EGY')
        cls.alg = Country.objects.create(name='Algeria', code='ALG')
        cls.cairo = Zone.objects.create(name='Cairo Zone', country=cls.egy)
        cls.oran = Zone.objects.create(name='Oran Zone', country=cls.alg)
        cls.admin = get_user_model().objects.create_superuser('za', 'za@x.com', 'pw')

    def create(self, zone):
        self.client.force_login(self.admin)
        return self.client.post('/api/v1/championships/', {
            'name': 'Cairo Regional', 'date': '2027-10-01', 'pool': 'LCM',
            'country': self.egy.id, 'zone': zone.id, 'is_calendar_only': True,
        }, content_type='application/json')

    def test_own_countrys_zone_is_accepted(self):
        res = self.create(self.cairo)
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['zone'], self.cairo.id)

    def test_foreign_zone_is_rejected(self):
        res = self.create(self.oran)
        self.assertEqual(res.status_code, 400)
        self.assertIn('zone', res.json())


class HostOrgGuardTests(TestCase):
    """An Other meet's organising club/academy must belong to the host
    country, and a meet has one organiser: club or academy, never both."""

    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model
        from core.models import Country
        from teams.models import Team
        from academies.models import Academy
        cls.egy = Country.objects.create(name='Egypt', code='EGY')
        cls.alg = Country.objects.create(name='Algeria', code='ALG')
        cls.club = Team.objects.create(name='Al Ahly', country=cls.egy)
        cls.foreign_club = Team.objects.create(name='MC Alger', country=cls.alg)
        cls.academy = Academy.objects.create(name='Dolphins Academy', country=cls.egy)
        cls.admin = get_user_model().objects.create_superuser('ho', 'ho@x.com', 'pw')

    def create(self, extra):
        self.client.force_login(self.admin)
        return self.client.post('/api/v1/championships/', {
            'name': 'Club Invitational', 'date': '2027-10-01', 'pool': 'LCM',
            'country': self.egy.id, 'is_calendar_only': True, **extra,
        }, content_type='application/json')

    def test_own_club_accepted(self):
        res = self.create({'host_team': self.club.id})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['host_team'], self.club.id)

    def test_own_academy_accepted(self):
        res = self.create({'host_academy': self.academy.id})
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['host_academy'], self.academy.id)

    def test_foreign_club_rejected(self):
        res = self.create({'host_team': self.foreign_club.id})
        self.assertEqual(res.status_code, 400)
        self.assertIn('host_team', res.json())

    def test_both_organisers_rejected(self):
        res = self.create({'host_team': self.club.id,
                           'host_academy': self.academy.id})
        self.assertEqual(res.status_code, 400)
