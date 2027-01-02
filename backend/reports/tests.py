"""Smoke tests for the cross-meet reports endpoints."""
from django.test import TestCase

from core.models import Country, Event
from swimmers.models import Swimmer
from championships.models import (Championship, Classification, Result,
                                  SubClassification)
from medals.models import Medal
from records.models import Record


class ReportsEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.egy = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.event = Event.objects.create(name='100 M Freestyle', distance=100,
                                         stroke='Freestyle', is_relay=False)
        cls.meet = Championship.objects.create(
            name='Arab Champs', date='2026-05-01', pool='LCM', country=cls.egy)
        cls.s1 = Swimmer.objects.create(name='Ali TAMER', sex='M', nationality=cls.egy)
        cls.s2 = Swimmer.objects.create(name='Rami SFAXI', sex='M', nationality=cls.tun)
        cls.r1 = Result.objects.create(
            swimmer=cls.s1, championship=cls.meet, event=cls.event,
            round_type='Finals', time_centiseconds=5000, fina_points=800,
            team='GEZIRA', age_at_competition=19)
        cls.r2 = Result.objects.create(
            swimmer=cls.s2, championship=cls.meet, event=cls.event,
            round_type='Finals', time_centiseconds=5100, fina_points=750,
            team='CNTUN', age_at_competition=20)
        Medal.objects.create(swimmer=cls.s1, championship=cls.meet,
                             event=cls.event, medal_type='GOLD',
                             result=cls.r1, nationality=cls.egy)
        Medal.objects.create(swimmer=cls.s2, championship=cls.meet,
                             event=cls.event, medal_type='SILVER',
                             result=cls.r2, nationality=cls.tun)
        Record.objects.create(swimmer=cls.s1, event=cls.event,
                              record_type='NATIONAL', pool='LCM',
                              time_centiseconds=5000, country=cls.egy,
                              result_date='2026-05-01', result=cls.r1)
        Record.objects.create(swimmer=cls.s1, event=cls.event,
                              record_type='ARAB', pool='LCM',
                              time_centiseconds=5000,
                              result_date='2026-05-01', result=cls.r1)

    def test_overview(self):
        res = self.client.get('/api/v1/reports/overview/')
        self.assertEqual(res.status_code, 200)
        d = res.json()
        self.assertEqual(d['results'], 2)
        self.assertEqual(d['swimmers'], 2)
        self.assertEqual(d['meets'], 1)
        self.assertEqual(d['clubs'], 2)
        self.assertEqual(d['medals'], 2)
        self.assertEqual(d['best_fina'], 800)

    def test_overview_country_filter(self):
        res = self.client.get('/api/v1/reports/overview/?country=EGY')
        self.assertEqual(res.json()['results'], 1)

    def test_medal_table_by_country(self):
        res = self.client.get('/api/v1/reports/medal-table/?group=country')
        rows = res.json()
        self.assertEqual(rows[0]['name'], 'Egypt')
        self.assertEqual(rows[0]['gold'], 1)
        self.assertEqual(rows[1]['silver'], 1)

    def test_medal_table_by_club(self):
        res = self.client.get('/api/v1/reports/medal-table/?group=club')
        names = {r['name'] for r in res.json()}
        self.assertEqual(names, {'GEZIRA', 'CNTUN'})

    def test_medal_table_by_swimmer(self):
        res = self.client.get('/api/v1/reports/medal-table/?group=swimmer')
        self.assertEqual(res.json()[0]['name'], 'Ali TAMER')

    def test_top_times_by_event(self):
        res = self.client.get(f'/api/v1/reports/top-times/?event={self.event.id}')
        rows = res.json()
        self.assertEqual(rows[0]['swimmer_name'], 'Ali TAMER')
        self.assertEqual(rows[0]['time_centiseconds'], 5000)

    def test_top_times_no_event_orders_by_fina(self):
        res = self.client.get('/api/v1/reports/top-times/')
        self.assertEqual(res.json()[0]['fina_points'], 800)

    def test_top_times_non_numeric_event_is_ignored(self):
        res = self.client.get('/api/v1/reports/top-times/?event=notanum')
        self.assertEqual(res.status_code, 200)

    def test_participation_by_club(self):
        res = self.client.get('/api/v1/reports/participation/?group=club')
        rows = {r['name']: r for r in res.json()}
        self.assertEqual(rows['GEZIRA']['swimmers'], 1)

    def test_participation_by_meet(self):
        res = self.client.get('/api/v1/reports/participation/?group=meet')
        self.assertEqual(res.json()[0]['swimmers'], 2)

    def test_participation_by_swimmer(self):
        res = self.client.get('/api/v1/reports/participation/?group=swimmer')
        rows = res.json()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['results'], 1)
        self.assertEqual(rows[0]['meets'], 1)

    def test_records_by_swimmer(self):
        res = self.client.get('/api/v1/reports/records/?group=swimmer')
        rows = res.json()
        self.assertEqual(rows[0]['name'], 'Ali TAMER')
        self.assertEqual(rows[0]['records'], 2)

    def test_records_type_filter(self):
        res = self.client.get('/api/v1/reports/records/?group=type&record_type=ARAB')
        rows = res.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['name'], 'ARAB')

    def test_records_country_filter(self):
        res = self.client.get('/api/v1/reports/records/?group=swimmer&country=EGY')
        self.assertEqual(res.json()[0]['records'], 2)

    def test_overview_gender_split(self):
        d = self.client.get('/api/v1/reports/overview/').json()
        self.assertEqual(d['men'], 2)
        self.assertEqual(d['women'], 0)

    def test_date_filter_excludes(self):
        res = self.client.get('/api/v1/reports/overview/?date_from=2026-06-01')
        self.assertEqual(res.json()['results'], 0)

    def test_top_times_per_event(self):
        back = Event.objects.create(name='100 M Backstroke', distance=100,
                                    stroke='Backstroke', is_relay=False)
        Result.objects.create(
            swimmer=self.s1, championship=self.meet, event=back,
            round_type='Finals', time_centiseconds=6000, fina_points=700,
            team='GEZIRA', age_at_competition=19)
        res = self.client.get('/api/v1/reports/top-times/?per_event=1&limit=1')
        rows = res.json()
        # one row (the fastest) per event
        self.assertEqual(len(rows), 2)
        self.assertEqual({r['event_name'] for r in rows},
                         {'100 M Freestyle', '100 M Backstroke'})
        free = next(r for r in rows if r['event_name'] == '100 M Freestyle')
        self.assertEqual(free['time_centiseconds'], 5000)

    def test_medal_table_by_championship(self):
        res = self.client.get('/api/v1/reports/medal-table/?group=championship')
        rows = res.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['name'], 'Arab Champs')
        self.assertEqual(rows[0]['championship_id'], self.meet.id)
        self.assertEqual(rows[0]['total'], 2)

    def test_swimmer_report(self):
        res = self.client.get(f'/api/v1/reports/swimmer/?swimmer={self.s1.id}')
        self.assertEqual(res.status_code, 200)
        d = res.json()
        self.assertEqual(d['swimmer']['name'], 'Ali TAMER')
        self.assertEqual(d['quick_stats']['results'], 1)
        self.assertEqual(d['quick_stats']['gold'], 1)
        self.assertEqual(len(d['best_times']), 1)
        self.assertEqual(d['best_times'][0]['time_centiseconds'], 5000)
        self.assertEqual(len(d['championships']), 1)
        # no championship param → empty results_in_championship
        self.assertEqual(d['results_in_championship'], [])

    def test_swimmer_report_in_championship(self):
        res = self.client.get(
            f'/api/v1/reports/swimmer/?swimmer={self.s1.id}'
            f'&championship={self.meet.id}')
        rows = res.json()['results_in_championship']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['time_centiseconds'], 5000)

    def test_swimmer_report_requires_swimmer(self):
        res = self.client.get('/api/v1/reports/swimmer/')
        self.assertEqual(res.status_code, 400)

    def test_age_report(self):
        d = self.client.get('/api/v1/reports/age/').json()
        ages = {row['age']: row for row in d['distribution']}
        self.assertEqual(ages[19]['swimmers'], 1)
        self.assertEqual(ages[20]['swimmers'], 1)
        self.assertEqual(len(d['roster']), 2)

    def test_high_performance_by_swimmer(self):
        res = self.client.get(
            '/api/v1/reports/high-performance/?group=swimmer&fina_min=760')
        rows = res.json()
        # only Ali (800) clears 760; Rami (750) is filtered out
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['swimmer_name'], 'Ali TAMER')

    def test_high_performance_by_country(self):
        res = self.client.get(
            '/api/v1/reports/high-performance/?group=country&fina_min=700')
        rows = {r['name']: r for r in res.json()}
        self.assertEqual(rows['Egypt']['best_fina'], 800)
        self.assertEqual(rows['Tunisia']['best_fina'], 750)

    def test_improvement_report(self):
        # A second, later meet where s1 swims the same event faster.
        meet2 = Championship.objects.create(
            name='Arab Champs 2', date='2027-05-01', pool='LCM',
            country=self.egy)
        Result.objects.create(
            swimmer=self.s1, championship=meet2, event=self.event,
            round_type='Finals', time_centiseconds=4800, fina_points=850,
            team='GEZIRA', age_at_competition=20)
        res = self.client.get(
            '/api/v1/reports/improvement/?year_from=2026&year_to=2027')
        rows = res.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['swimmer_name'], 'Ali TAMER')
        self.assertEqual(rows[0]['drop_cs'], 200)

    def test_improvement_requires_years(self):
        res = self.client.get('/api/v1/reports/improvement/')
        self.assertEqual(res.status_code, 400)


class CatalogueTests(TestCase):
    """The deterministic catalogue + generic run dispatcher (no AI)."""
    @classmethod
    def setUpTestData(cls):
        cls.egy = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        cls.tun = Country.objects.create(name='Tunisia', code='TUN', region='ARAB')
        cls.event = Event.objects.create(name='100 M Freestyle', distance=100,
                                         stroke='Freestyle', is_relay=False)
        cls.cls_arab = Classification.objects.create(name='Arab Championships')
        cls.cls_natl = Classification.objects.create(name='National')
        cls.sub_senior = SubClassification.objects.create(
            name='Senior', classification=cls.cls_arab)
        cls.sub_junior = SubClassification.objects.create(
            name='Junior', classification=cls.cls_arab)
        cls.meet = Championship.objects.create(
            name='Arab Champs', date='2026-05-01', pool='LCM', country=cls.egy,
            classification=cls.cls_arab, sub_classification=cls.sub_senior)
        cls.s1 = Swimmer.objects.create(name='Ali TAMER', sex='M', nationality=cls.egy)
        cls.s2 = Swimmer.objects.create(name='Rami SFAXI', sex='M', nationality=cls.tun)
        cls.r1 = Result.objects.create(
            swimmer=cls.s1, championship=cls.meet, event=cls.event,
            round_type='Finals', time_centiseconds=5000, fina_points=800,
            team='GEZIRA', age_at_competition=19)
        cls.r2 = Result.objects.create(
            swimmer=cls.s2, championship=cls.meet, event=cls.event,
            round_type='Finals', time_centiseconds=5100, fina_points=750,
            team='CNTUN', age_at_competition=25)
        Medal.objects.create(swimmer=cls.s1, championship=cls.meet,
                             event=cls.event, medal_type='GOLD',
                             result=cls.r1, nationality=cls.egy)
        Record.objects.create(swimmer=cls.s1, event=cls.event,
                              record_type='ARAB', pool='LCM',
                              time_centiseconds=5000,
                              result_date='2026-05-01', result=cls.r1)
        # A National-classified meet with a faster swim, medal and newer
        # record: classification filters must cleanly split the two meets.
        cls.meet_natl = Championship.objects.create(
            name='Egyptian Nationals', date='2026-06-01', pool='LCM',
            country=cls.egy, classification=cls.cls_natl)
        cls.r3 = Result.objects.create(
            swimmer=cls.s2, championship=cls.meet_natl, event=cls.event,
            round_type='Finals', time_centiseconds=4900, fina_points=850,
            team='CNTUN', age_at_competition=26)
        Medal.objects.create(swimmer=cls.s2, championship=cls.meet_natl,
                             event=cls.event, medal_type='GOLD',
                             result=cls.r3, nationality=cls.tun)
        Record.objects.create(swimmer=cls.s2, event=cls.event,
                              record_type='ARAB', pool='LCM',
                              time_centiseconds=4900,
                              result_date='2026-06-01', result=cls.r3)

    def test_catalogue_lists_ten_sections(self):
        d = self.client.get('/api/v1/reports/catalogue/').json()
        self.assertEqual(len(d['sections']), 10)
        ranking = next(s for s in d['sections'] if s['id'] == 'ranking')
        self.assertTrue(ranking['reports'])
        rpt = ranking['reports'][0]
        self.assertIn('filters', rpt)
        self.assertNotIn('runner', rpt)  # runner never serialised

    def test_run_unknown_report_404(self):
        res = self.client.get('/api/v1/reports/run/ranking/nope/')
        self.assertEqual(res.status_code, 404)

    def test_run_missing_required_filter_400(self):
        # swimmers profile requires a swimmer
        res = self.client.get('/api/v1/reports/run/swimmers/profile/')
        self.assertEqual(res.status_code, 400)

    def test_run_ranking_without_event_ranks_by_fina(self):
        # no event picked: strongest swims overall, by FINA points, with an
        # Event column so rows from different events stay readable
        res = self.client.get('/api/v1/reports/run/ranking/fastest_in_event/')
        self.assertEqual(res.status_code, 200)
        cols = [c['key'] for c in res.json()['columns']]
        self.assertIn('event', cols)
        finas = [r['fina'] for r in res.json()['rows']]
        self.assertEqual(finas, sorted(finas, reverse=True))

    def test_run_ranking_returns_rows_columns_meta(self):
        res = self.client.get(
            f'/api/v1/reports/run/ranking/fastest_in_event/?event={self.event.id}')
        self.assertEqual(res.status_code, 200)
        d = res.json()
        self.assertEqual(d['rows'][0]['swimmer'], 'Rami SFAXI')
        self.assertEqual(d['rows'][0]['time'], '49.00')
        self.assertTrue(d['columns'])

    def test_run_without_country_is_arab_only(self):
        # A foreign guest at a hosted meet never appears unless their country
        # is picked explicitly: "all countries" means all Arab countries.
        ger = Country.objects.create(name='Germany', code='GER', region='OTHER')
        guest = Swimmer.objects.create(name='Max WEBER', sex='M', nationality=ger)
        Result.objects.create(
            swimmer=guest, championship=self.meet, event=self.event,
            round_type='Finals', time_centiseconds=4800, fina_points=900,
            team='SGF', age_at_competition=22)
        base = f'/api/v1/reports/run/ranking/fastest_in_event/?event={self.event.id}'
        names = [r['swimmer'] for r in self.client.get(base).json()['rows']]
        self.assertNotIn('Max WEBER', names)
        with_country = self.client.get(base + '&country=GER').json()['rows']
        self.assertEqual([r['swimmer'] for r in with_country], ['Max WEBER'])

    def test_run_medals_without_country_is_arab_only(self):
        ger = Country.objects.create(name='Germany', code='GER', region='OTHER')
        guest = Swimmer.objects.create(name='Max WEBER', sex='M', nationality=ger)
        r = Result.objects.create(
            swimmer=guest, championship=self.meet, event=self.event,
            round_type='Finals', time_centiseconds=4800, fina_points=900,
            team='SGF', age_at_competition=22)
        Medal.objects.create(swimmer=guest, championship=self.meet,
                             event=self.event, medal_type='BRONZE',
                             result=r, nationality=ger)
        d = self.client.get('/api/v1/reports/run/medals/table_by_country/').json()
        self.assertNotIn('Germany', [row['country'] for row in d['rows']])
        for key in ('source', 'coverage', 'updated'):
            self.assertIn(key, d['meta'])
        self.assertEqual(d['meta']['updated'], '2026-06-01')

    def test_run_medals_decorated(self):
        d = self.client.get(
            '/api/v1/reports/run/medals/most_decorated/').json()
        rows = {r['swimmer']: r for r in d['rows']}
        self.assertEqual(rows['Ali TAMER']['gold'], 1)
        self.assertEqual(rows['Rami SFAXI']['gold'], 1)

    def test_run_records_standing(self):
        d = self.client.get(
            '/api/v1/reports/run/records/standing_on_date/').json()
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows'][0]['time'], '49.00')
        self.assertEqual(d['rows'][0]['type'], 'Arab')
        # as_of before the Nationals: the older mark is the standing one
        d = self.client.get(
            '/api/v1/reports/run/records/standing_on_date/?as_of=2026-05-15').json()
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows'][0]['time'], '50.00')

    def test_every_report_offers_classification_pair(self):
        d = self.client.get('/api/v1/reports/catalogue/').json()
        for sec in d['sections']:
            for rpt in sec['reports']:
                keys = [f['key'] for f in rpt['filters']]
                self.assertIn('classification', keys,
                              f"{rpt['id']} missing classification")
                self.assertIn('sub_classification', keys,
                              f"{rpt['id']} missing sub_classification")

    def test_classification_filters_results_reports(self):
        base = f'/api/v1/reports/run/ranking/fastest_in_event/?event={self.event.id}'
        d = self.client.get(f'{base}&classification={self.cls_arab.id}').json()
        self.assertEqual([r['swimmer'] for r in d['rows']],
                         ['Ali TAMER', 'Rami SFAXI'])  # Arab meet swims only
        d = self.client.get(f'{base}&classification={self.cls_natl.id}').json()
        self.assertEqual([r['swimmer'] for r in d['rows']], ['Rami SFAXI'])
        self.assertEqual(d['rows'][0]['time'], '49.00')

    def test_sub_classification_filters_results_reports(self):
        base = f'/api/v1/reports/run/ranking/fastest_in_event/?event={self.event.id}'
        d = self.client.get(f'{base}&sub_classification={self.sub_senior.id}').json()
        self.assertEqual(len(d['rows']), 2)  # both Arab-meet swims are Senior
        d = self.client.get(f'{base}&sub_classification={self.sub_junior.id}').json()
        self.assertEqual(d['rows'], [])

    def test_classification_filters_medals_reports(self):
        d = self.client.get('/api/v1/reports/run/medals/most_decorated/'
                            f'?classification={self.cls_arab.id}').json()
        self.assertEqual([r['swimmer'] for r in d['rows']], ['Ali TAMER'])
        d = self.client.get('/api/v1/reports/run/medals/table_by_country/'
                            f'?classification={self.cls_natl.id}').json()
        self.assertEqual([r['country'] for r in d['rows']], ['Tunisia'])

    def test_classification_filters_records_standing(self):
        # scope to the Arab meet: its (older) record is the standing one
        d = self.client.get('/api/v1/reports/run/records/standing_on_date/'
                            f'?classification={self.cls_arab.id}').json()
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows'][0]['time'], '50.00')
        d = self.client.get('/api/v1/reports/run/records/standing_on_date/'
                            f'?sub_classification={self.sub_junior.id}').json()
        self.assertEqual(d['rows'], [])

    def test_classification_filters_barrier_reports(self):
        base = (f'/api/v1/reports/run/most/swims_under_barrier/'
                f'?event={self.event.id}&barrier=51.00')
        d = self.client.get(f'{base}&classification={self.cls_natl.id}').json()
        rows = {r['swimmer']: r for r in d['rows']}
        self.assertEqual(list(rows), ['Rami SFAXI'])

    def test_run_age_extremes(self):
        d = self.client.get(
            '/api/v1/reports/run/age/youngest_oldest/').json()
        bands = {r['band'] for r in d['rows']}
        self.assertEqual(bands, {'Youngest', 'Oldest'})

    def test_run_most_under_barrier(self):
        d = self.client.get(
            f'/api/v1/reports/run/most/swims_under_barrier/'
            f'?event={self.event.id}&barrier=51.00').json()
        rows = {r['swimmer']: r for r in d['rows']}
        # both are at or under 51.00; Ali (50.00) and Rami (51.00)
        self.assertEqual(rows['Ali TAMER']['swims'], 1)

    def test_run_first_under_barrier(self):
        d = self.client.get(
            f'/api/v1/reports/run/first/first_under_barrier/'
            f'?event={self.event.id}&barrier=50.50').json()
        # Ali (50.00, May) and Rami (49.00, June) are under 50.50
        self.assertEqual(len(d['rows']), 2)
        self.assertIn('Ali TAMER', {r['swimmer'] for r in d['rows']})

    def test_run_swimmer_profile(self):
        d = self.client.get(
            f'/api/v1/reports/run/swimmers/profile/?swimmer={self.s1.id}').json()
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows'][0]['event'], '100 M Freestyle')


class SeasonBestShapesTests(TestCase):
    """Performance → season_best: event over seasons, one season across every
    event, or neither (strongest swim per season by FINA points)."""

    @classmethod
    def setUpTestData(cls):
        cls.egy = Country.objects.create(name='Egypt', code='EGY', region='ARAB')
        cls.e50 = Event.objects.create(name='50 M Freestyle', distance=50,
                                       stroke='Freestyle', is_relay=False, sort_order=1)
        cls.e100 = Event.objects.create(name='100 M Freestyle', distance=100,
                                        stroke='Freestyle', is_relay=False, sort_order=2)
        cls.s = Swimmer.objects.create(name='Ali TAMER', sex='M', nationality=cls.egy)
        m25 = Championship.objects.create(name='Nats 25', date='2025-05-01',
                                          pool='LCM', country=cls.egy)
        m26 = Championship.objects.create(name='Nats 26', date='2026-05-01',
                                          pool='LCM', country=cls.egy)
        mk = lambda meet, event, cs, fina: Result.objects.create(  # noqa: E731
            swimmer=cls.s, championship=meet, event=event, round_type='Finals',
            time_centiseconds=cs, fina_points=fina, age_at_competition=19)
        mk(m25, cls.e50, 2500, 700)
        mk(m25, cls.e100, 5400, 650)
        mk(m26, cls.e50, 2450, 760)
        mk(m26, cls.e100, 5300, 720)

    def run_report(self, params=''):
        res = self.client.get(f'/api/v1/reports/run/performance/season_best/{params}')
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_event_chosen_one_row_per_season(self):
        d = self.run_report(f'?event={self.e50.id}')
        self.assertEqual([r['season'] for r in d['rows']], [2025, 2026])
        self.assertEqual(d['rows'][1]['time'], '24.50')
        self.assertNotIn('event', [c['key'] for c in d['columns']])

    def test_no_event_is_allowed_and_ranks_by_fina(self):
        d = self.run_report()
        self.assertEqual([r['season'] for r in d['rows']], [2025, 2026])
        # strongest swim of each season by FINA points, event named per row
        self.assertEqual(d['rows'][0]['event'], '50 M Freestyle')
        self.assertEqual(d['rows'][0]['fina'], 700)
        self.assertIn('event', [c['key'] for c in d['columns']])

    def test_year_chosen_one_row_per_event(self):
        d = self.run_report('?year=2026')
        self.assertEqual([r['event'] for r in d['rows']],
                         ['50 M Freestyle', '100 M Freestyle'])
        self.assertEqual(d['rows'][0]['time'], '24.50')
        self.assertNotIn('season', [c['key'] for c in d['columns']])

    def test_year_and_event_together(self):
        d = self.run_report(f'?year=2025&event={self.e100.id}')
        self.assertEqual(len(d['rows']), 1)
        self.assertEqual(d['rows'][0]['season'], 2025)
        self.assertEqual(d['rows'][0]['time'], '54.00')
