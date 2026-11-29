from django.db import IntegrityError
from django.test import TestCase

from core.models import Country
from zones.models import Zone, ZoneBoardMember, ZoneTrophy


class ZoneModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.eg = Country.objects.create(name='Egypt', code='EG')

    def test_unique_together_country_name(self):
        Zone.objects.create(country=self.eg, name='Cairo')
        with self.assertRaises(IntegrityError):
            Zone.objects.create(country=self.eg, name='Cairo')

    def test_board_and_trophy_relate_to_zone(self):
        z = Zone.objects.create(country=self.eg, name='Alexandria')
        ZoneBoardMember.objects.create(zone=z, name='A. Hassan', role='President')
        ZoneTrophy.objects.create(zone=z, name='Regional Cup', year=2024)
        self.assertEqual(z.board_members.count(), 1)
        self.assertEqual(z.trophies.count(), 1)


from django.contrib.auth import get_user_model

User = get_user_model()


class ZoneApiTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EG')
        self.admin = User.objects.create_user(username='adm', password='x', role='ADMIN')

    def test_list_filter_by_country_empty_ok(self):
        other = Country.objects.create(name='Qatar', code='QA')
        Zone.objects.create(country=self.eg, name='Cairo')
        res = self.client.get(f'/api/v1/zones/?country={other.id}')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), [])

    def test_anonymous_cannot_create(self):
        res = self.client.post('/api/v1/zones/', {'name': 'X', 'country': self.eg.id})
        self.assertIn(res.status_code, (401, 403))

    def test_admin_creates_zone(self):
        self.client.force_login(self.admin)
        res = self.client.post('/api/v1/zones/', {'name': 'Giza', 'country': self.eg.id})
        self.assertEqual(res.status_code, 201)

    def test_zone_board_crud_filtered_by_zone(self):
        z = Zone.objects.create(country=self.eg, name='Suez')
        self.client.force_login(self.admin)
        self.client.post('/api/v1/zone-board-members/', {'zone': z.id, 'name': 'N', 'role': 'President'})
        res = self.client.get(f'/api/v1/zone-board-members/?zone={z.id}')
        self.assertEqual(len(res.json()), 1)


from championships.models import Championship, Result


class ChampionshipZoneTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EG')

    def test_championship_zone_set_null_on_zone_delete(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        c = Championship.objects.create(name='M', date='2025-01-01', pool='LCM', country=self.eg, zone=z)
        z.delete()
        c.refresh_from_db()
        self.assertIsNone(c.zone_id)

    def test_list_serializer_exposes_zone_name(self):
        z = Zone.objects.create(country=self.eg, name='Giza')
        Championship.objects.create(name='M2', date='2025-01-02', pool='LCM', country=self.eg, zone=z)
        res = self.client.get('/api/v1/championships/')
        body = res.json()
        rows = body.get('results', body) if isinstance(body, dict) else body
        row = [r for r in rows if r['name'] == 'M2'][0]
        self.assertEqual(row['zone_name'], 'Giza')


from core.models import Event
from medals.models import Medal
from swimmers.models import Swimmer
from teams.models import Team


class ZoneProfileTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EG')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False)

    def test_profile_rolls_up_member_clubs_and_is_empty_safe(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        empty = self.client.get(f'/api/v1/zones/{z.id}/profile/')
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json()['roster'], [])
        self.assertEqual(empty.json()['medal_counts']['total'], 0)

        champ = Championship.objects.create(name='Cairo Open', date='2025-03-01',
                                            pool='LCM', country=self.eg, zone=z)
        total = 0
        for i, cname in enumerate(['Club A', 'Club B']):
            Team.objects.create(name=cname, country=self.eg, zone=z)
            sw = Swimmer.objects.create(name=f'S {cname}', sex='M',
                                        nationality=self.eg, club=cname)
            r = Result.objects.create(swimmer=sw, championship=champ, event=self.ev,
                                      round_type='Finals', category='', team=cname,
                                      time_centiseconds=5500 + i)
            if i == 0:
                Medal.objects.create(swimmer=sw, championship=champ, event=self.ev,
                                     medal_type='GOLD', result=r)
                total += 1
        res = self.client.get(f'/api/v1/zones/{z.id}/profile/').json()
        self.assertEqual(len(res['clubs']), 2)
        self.assertEqual(len(res['roster']), 2)
        self.assertEqual(res['medal_counts']['total'], total)

    def test_meets_are_zone_classified_only(self):
        z = Zone.objects.create(country=self.eg, name='Giza')
        Championship.objects.create(name='In', date='2025-04-01', pool='LCM', country=self.eg, zone=z)
        Championship.objects.create(name='Out', date='2025-04-02', pool='LCM', country=self.eg)
        res = self.client.get(f'/api/v1/zones/{z.id}/profile/').json()
        names = [m['name'] for m in res['meets']]
        self.assertIn('In', names)
        self.assertNotIn('Out', names)


from championships.models import Classification
from core.models import SiteFeature


class ZoneSeedTests(TestCase):
    def test_seed_creates_regional_and_flag_but_no_zones(self):
        from zones.seed import seed_divisions
        Country.objects.create(name='Egypt', code='EGY')
        seed_divisions()
        seed_divisions()  # idempotent
        self.assertEqual(Zone.objects.count(), 0)  # zones are admin-created, not pre-seeded
        self.assertTrue(Classification.objects.filter(name='Regional').exists())
        self.assertFalse(SiteFeature.objects.get(key='zones').enabled)

    def test_seed_skips_absent_country(self):
        from zones.seed import seed_divisions
        seed_divisions()  # no countries exist -> no crash, no zones
        self.assertEqual(Zone.objects.count(), 0)


class ImporterZoneTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')

    def _preview(self, name):
        return {
            'meet': {'name': name, 'date': '2025-05-01', 'pool': 'LCM'},
            'events': [{
                'event_name': '100 M Freestyle', 'distance': 100, 'stroke': 'Freestyle',
                'gender': 'M', 'is_relay': False, 'round_type': 'Finals',
                'results': [{'swimmer_name': 'Zee ZONE', 'gender': 'M', 'category': '',
                             'time_centiseconds': 5600, 'birth_year': 0, 'nationality_code': 'EGY'}],
            }],
        }

    def test_confirm_creates_meet_with_zone(self):
        from importer.services import confirm_import
        from championships.models import Classification
        reg = Classification.objects.get_or_create(name='Regional')[0]
        z = Zone.objects.create(country=self.eg, name='Cairo')
        confirm_import(self._preview('Zoned Meet'), {}, championship_details={
            'name': 'Zoned Meet', 'date': '2025-05-01', 'pool': 'LCM',
            'country': self.eg.id, 'classification': reg.id, 'zone': z.id})
        c = Championship.objects.get(name__iexact='Zoned Meet')
        self.assertEqual(c.zone_id, z.id)

    def test_confirm_without_zone_is_null(self):
        from importer.services import confirm_import
        confirm_import(self._preview('Plain Meet'), {}, championship_details={
            'name': 'Plain Meet', 'date': '2025-05-01', 'pool': 'LCM', 'country': self.eg.id})
        c = Championship.objects.get(name__iexact='Plain Meet')
        self.assertIsNone(c.zone_id)


class ZoneReviewFixTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.qa = Country.objects.create(name='Qatar', code='QAT')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False)

    def _preview(self, name):
        return {
            'meet': {'name': name, 'date': '2025-02-01', 'pool': 'LCM'},
            'events': [{
                'event_name': '100 M Freestyle', 'distance': 100, 'stroke': 'Freestyle',
                'gender': 'M', 'is_relay': False, 'round_type': 'Finals',
                'results': [{'swimmer_name': 'Zed ZEE', 'gender': 'M', 'category': '',
                             'time_centiseconds': 5600, 'birth_year': 0, 'nationality_code': 'EGY'}],
            }],
        }

    def test_roster_is_current_club_case_insensitive(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        Team.objects.create(name='Cairo Club', country=self.eg, zone=z)
        champ = Championship.objects.create(name='M', date='2025-01-01', pool='LCM', country=self.eg)
        s_in = Swimmer.objects.create(name='Keep', sex='M', nationality=self.eg, club='cairo club')
        s_moved = Swimmer.objects.create(name='Moved', sex='M', nationality=self.eg, club='Other Club')
        Result.objects.create(swimmer=s_moved, championship=champ, event=self.ev,
                              round_type='Finals', category='', team='Cairo Club', time_centiseconds=5600)
        res = self.client.get(f'/api/v1/zones/{z.id}/profile/').json()
        names = [r['name'] for r in res['roster']]
        self.assertIn('Keep', names)
        self.assertNotIn('Moved', names)

    def test_country_filter_non_numeric_safe(self):
        res = self.client.get('/api/v1/zones/?country=abc')
        self.assertEqual(res.status_code, 200)

    def _confirm(self, name, **details):
        from importer.services import confirm_import
        d = {'name': name, 'date': '2025-02-01', 'pool': 'LCM', 'country': self.eg.id}
        d.update(details)
        confirm_import(self._preview(name), {}, championship_details=d)
        return Championship.objects.get(name__iexact=name)

    def test_import_zone_ignored_when_not_regional(self):
        from championships.models import Classification
        nat = Classification.objects.create(name='National')
        z = Zone.objects.create(country=self.eg, name='Cairo')
        c = self._confirm('Nat Meet', classification=nat.id, zone=z.id)
        self.assertIsNone(c.zone_id)

    def test_import_zone_bad_value_safe(self):
        from championships.models import Classification
        reg = Classification.objects.get_or_create(name='Regional')[0]
        c = self._confirm('Bad Meet', classification=reg.id, zone='abc')
        self.assertIsNone(c.zone_id)

    def test_import_zone_cross_country_rejected(self):
        from championships.models import Classification
        reg = Classification.objects.get_or_create(name='Regional')[0]
        zq = Zone.objects.create(country=self.qa, name='Doha')
        c = self._confirm('XC Meet', classification=reg.id, zone=zq.id)
        self.assertIsNone(c.zone_id)

    def test_import_zone_valid_regional_saved(self):
        from championships.models import Classification
        reg = Classification.objects.get_or_create(name='Regional')[0]
        z = Zone.objects.create(country=self.eg, name='Cairo')
        c = self._confirm('Good Meet', classification=reg.id, zone=z.id)
        self.assertEqual(c.zone_id, z.id)


class TeamZoneAssignTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.admin = User.objects.create_user(username='adm2', password='x', role='ADMIN')

    def test_admin_can_assign_zone_to_club_via_api(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        t = Team.objects.create(name='Cairo Club', country=self.eg)
        self.client.force_login(self.admin)
        res = self.client.patch(f'/api/v1/teams/{t.id}/', {'zone': z.id},
                                content_type='application/json')
        self.assertEqual(res.status_code, 200)
        t.refresh_from_db()
        self.assertEqual(t.zone_id, z.id)


class ZoneClubAssignmentTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.admin = User.objects.create_user(username='adm3', password='x', role='ADMIN')
        self.c1 = Team.objects.create(name='Club One', country=self.eg)
        self.c2 = Team.objects.create(name='Club Two', country=self.eg)

    def test_create_zone_assigns_clubs(self):
        self.client.force_login(self.admin)
        res = self.client.post('/api/v1/zones/',
                               {'name': 'Cairo', 'country': self.eg.id, 'club_ids': [self.c1.id, self.c2.id]},
                               content_type='application/json')
        self.assertEqual(res.status_code, 201)
        zid = res.json()['id']
        self.c1.refresh_from_db(); self.c2.refresh_from_db()
        self.assertEqual(self.c1.zone_id, zid)
        self.assertEqual(self.c2.zone_id, zid)

    def test_update_zone_reassigns_clubs(self):
        from zones.models import Zone
        z = Zone.objects.create(country=self.eg, name='Giza')
        self.c1.zone = z; self.c1.save()
        self.client.force_login(self.admin)
        # replace membership: drop c1, add c2
        res = self.client.patch(f'/api/v1/zones/{z.id}/',
                                {'club_ids': [self.c2.id]}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.c1.refresh_from_db(); self.c2.refresh_from_db()
        self.assertIsNone(self.c1.zone_id)
        self.assertEqual(self.c2.zone_id, z.id)

    def test_detail_exposes_member_club_ids(self):
        from zones.models import Zone
        z = Zone.objects.create(country=self.eg, name='Luxor')
        self.c1.zone = z; self.c1.save()
        res = self.client.get(f'/api/v1/zones/{z.id}/')
        self.assertIn(self.c1.id, res.json()['member_club_ids'])

    def test_clubs_csv_sets_and_clears(self):
        # The edit modal uploads a logo (multipart), where an empty list can't
        # be expressed; clubs_csv carries the selection as a string so an
        # empty value clears every club.
        from zones.models import Zone
        z = Zone.objects.create(country=self.eg, name='Minya')
        self.client.force_login(self.admin)
        res = self.client.patch(f'/api/v1/zones/{z.id}/',
                                {'clubs_csv': f'{self.c1.id},{self.c2.id}'}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.c1.refresh_from_db(); self.c2.refresh_from_db()
        self.assertEqual(self.c1.zone_id, z.id)
        self.assertEqual(self.c2.zone_id, z.id)
        # empty string clears all
        res = self.client.patch(f'/api/v1/zones/{z.id}/',
                                {'clubs_csv': ''}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.c1.refresh_from_db(); self.c2.refresh_from_db()
        self.assertIsNone(self.c1.zone_id)
        self.assertIsNone(self.c2.zone_id)


from zones import aggregates


class ZoneAggregateTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False)

    def _champ(self, name='Meet', zone=None):
        return Championship.objects.create(name=name, date='2025-03-01', pool='LCM',
                                           country=self.eg, zone=zone)

    def _swim_for(self, club, champ, name=None, cs=5500):
        sw = Swimmer.objects.create(name=name or f'S {club}', sex='M',
                                    nationality=self.eg, club=club)
        r = Result.objects.create(swimmer=sw, championship=champ, event=self.ev,
                                  round_type='Finals', category='', team=club,
                                  time_centiseconds=cs)
        return sw, r

    def test_single_club_zone_roster_matches_club(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        Team.objects.create(name='Club A', country=self.eg, zone=z)
        champ = self._champ(zone=z)
        sw, _ = self._swim_for('Club A', champ)
        oracle = set(Result.objects.filter(team__iexact='Club A', swimmer__is_relay_team=False)
                     .values_list('swimmer_id', flat=True).distinct())
        self.assertEqual(set(aggregates.roster_ids(z)), oracle)
        self.assertEqual(set(aggregates.roster_ids(z)), {sw.id})

    def test_two_club_zone_roster_is_union(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        for c in ('Club A', 'Club B'):
            Team.objects.create(name=c, country=self.eg, zone=z)
        champ = self._champ(zone=z)
        s1, _ = self._swim_for('Club A', champ, name='Shared', cs=5500)
        # same swimmer also raced for Club B
        Result.objects.create(swimmer=s1, championship=champ, event=self.ev,
                              round_type='Finals', category='', team='Club B', time_centiseconds=5600)
        s2, _ = self._swim_for('Club B', champ, name='Only B', cs=5700)
        self.assertEqual(sorted(aggregates.roster_ids(z)), sorted({s1.id, s2.id}))
        # s1 appears once despite two member-club swims
        self.assertEqual(list(aggregates.roster_ids(z)).count(s1.id), 1)

    def test_non_member_swim_excluded(self):
        z = Zone.objects.create(country=self.eg, name='Cairo')
        Team.objects.create(name='Club A', country=self.eg, zone=z)
        Team.objects.create(name='Outsider FC', country=self.eg)  # non-member, non-national
        champ = self._champ(zone=z)
        sw, member_r = self._swim_for('Club A', champ)
        outside_r = Result.objects.create(swimmer=sw, championship=champ, event=self.ev,
                                          round_type='Finals', category='', team='Outsider FC',
                                          time_centiseconds=5400)
        Medal.objects.create(swimmer=sw, championship=champ, event=self.ev,
                             medal_type='GOLD', result=outside_r)
        result_ids = set(aggregates.full_report_results(z).values_list('id', flat=True))
        self.assertIn(member_r.id, result_ids)
        self.assertNotIn(outside_r.id, result_ids)
        medal_result_ids = set(aggregates.full_report_medals(z).values_list('result_id', flat=True))
        self.assertNotIn(outside_r.id, medal_result_ids)

    def test_zero_member_zone_is_empty(self):
        z = Zone.objects.create(country=self.eg, name='Empty')
        self.assertEqual(aggregates.roster_ids(z), [])
        self.assertEqual(aggregates.full_report_results(z).count(), 0)
        self.assertEqual(aggregates.full_report_medals(z).count(), 0)


from records.models import Record


class ZoneReportEndpointTests(TestCase):
    """Parity oracle: a one-club zone's endpoint == that club's team endpoint."""
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False, sort_order=1)
        self.champ = Championship.objects.create(name='Open', date='2025-03-01', pool='LCM', country=self.eg)

    def _club(self, name, zone=None):
        return Team.objects.create(name=name, country=self.eg, zone=zone)

    def _seed(self, club_name, sname, cs, medal=None, record=None):
        sw = Swimmer.objects.create(name=sname, sex='M', nationality=self.eg, club=club_name)
        r = Result.objects.create(swimmer=sw, championship=self.champ, event=self.ev,
                                  round_type='Finals', category='', team=club_name,
                                  time_centiseconds=cs, fina_points=600)
        if medal:
            Medal.objects.create(swimmer=sw, championship=self.champ, event=self.ev, medal_type=medal, result=r)
        if record:
            Record.objects.create(swimmer=sw, event=self.ev, record_type=record, pool='LCM',
                                  time_centiseconds=cs, result_date='2025-03-01')
        return sw, r

    def test_records_single_club_zone_matches_team(self):
        club = self._club('Club A')
        z = Zone.objects.create(country=self.eg, name='Z'); club.zone = z; club.save()
        self._seed('Club A', 'A One', 5500, medal='GOLD', record='NATIONAL')
        zone_json = self.client.get(f'/api/v1/zones/{z.id}/records/').json()
        team_json = self.client.get(f'/api/v1/teams/{club.id}/records/').json()
        self.assertEqual(zone_json, team_json)
        self.assertEqual(len(zone_json), 1)

    def test_stats_single_club_zone_matches_team(self):
        club = self._club('Club A')
        z = Zone.objects.create(country=self.eg, name='Z'); club.zone = z; club.save()
        self._seed('Club A', 'A One', 5500, medal='GOLD', record='NATIONAL')
        zone_json = self.client.get(f'/api/v1/zones/{z.id}/stats/').json()
        team_json = self.client.get(f'/api/v1/teams/{club.id}/stats/').json()
        self.assertEqual(zone_json, team_json)

    def test_times_single_club_zone_matches_team(self):
        club = self._club('Club A')
        z = Zone.objects.create(country=self.eg, name='Z'); club.zone = z; club.save()
        self._seed('Club A', 'A One', 5500)
        zone_json = self.client.get(f'/api/v1/zones/{z.id}/times/').json()
        team_json = self.client.get(f'/api/v1/teams/{club.id}/times/').json()
        self.assertEqual(zone_json, team_json)

    def test_two_club_zone_records_is_union(self):
        z = Zone.objects.create(country=self.eg, name='Z')
        ca = self._club('Club A', zone=z); cb = self._club('Club B', zone=z)
        self._seed('Club A', 'A One', 5500, record='NATIONAL')
        self._seed('Club B', 'B One', 5600, record='ARAB')
        zone_ids = {row['id'] for row in self.client.get(f'/api/v1/zones/{z.id}/records/').json()}
        a_ids = {row['id'] for row in self.client.get(f'/api/v1/teams/{ca.id}/records/').json()}
        b_ids = {row['id'] for row in self.client.get(f'/api/v1/teams/{cb.id}/records/').json()}
        self.assertEqual(zone_ids, a_ids | b_ids)

    def test_same_swimmer_two_clubs_counted_once(self):
        z = Zone.objects.create(country=self.eg, name='Z')
        self._club('Club A', zone=z); self._club('Club B', zone=z)
        sw, _ = self._seed('Club A', 'Shared', 5500)
        Result.objects.create(swimmer=sw, championship=self.champ, event=self.ev,
                              round_type='Finals', category='', team='Club B', time_centiseconds=5600)
        stats = self.client.get(f'/api/v1/zones/{z.id}/stats/').json()
        self.assertEqual(stats['swimmers'], 1)

    def test_zero_member_zone_records_empty_200(self):
        z = Zone.objects.create(country=self.eg, name='Empty')
        res = self.client.get(f'/api/v1/zones/{z.id}/records/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), [])


class ZoneOutlookEndpointTests(TestCase):
    """Parity oracle for progression / season-progression / depth."""
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False, sort_order=1)

    def _club(self, name, zone=None):
        return Team.objects.create(name=name, country=self.eg, zone=zone)

    def _swim(self, club, sw, date, cs, fina=600):
        champ = Championship.objects.create(name=f'M {date}', date=date, pool='LCM', country=self.eg)
        return Result.objects.create(swimmer=sw, championship=champ, event=self.ev,
                                     round_type='Finals', category='', team=club,
                                     time_centiseconds=cs, fina_points=fina)

    def _one_club_zone_with_data(self):
        club = self._club('Club A')
        z = Zone.objects.create(country=self.eg, name='Z'); club.zone = z; club.save()
        sw = Swimmer.objects.create(name='A One', sex='M', nationality=self.eg, club='Club A')
        self._swim('Club A', sw, '2024-03-01', 5600)
        self._swim('Club A', sw, '2025-03-01', 5500)
        return club, z

    def test_progression_matches_team(self):
        club, z = self._one_club_zone_with_data()
        zj = self.client.get(f'/api/v1/zones/{z.id}/progression/?stroke=Freestyle&pool=LCM').json()
        tj = self.client.get(f'/api/v1/teams/{club.id}/progression/?stroke=Freestyle&pool=LCM').json()
        self.assertEqual(zj, tj)
        self.assertTrue(zj)  # non-empty

    def test_season_progression_matches_team(self):
        club, z = self._one_club_zone_with_data()
        zj = self.client.get(f'/api/v1/zones/{z.id}/season-progression/?pool=LCM&gender=M').json()
        tj = self.client.get(f'/api/v1/teams/{club.id}/season-progression/?pool=LCM&gender=M').json()
        self.assertEqual(zj, tj)

    def test_depth_matches_team(self):
        club, z = self._one_club_zone_with_data()
        zj = self.client.get(f'/api/v1/zones/{z.id}/depth/?pool=LCM').json()
        tj = self.client.get(f'/api/v1/teams/{club.id}/depth/?pool=LCM').json()
        self.assertEqual(zj, tj)

    def test_depth_two_club_zone_runs_200(self):
        z = Zone.objects.create(country=self.eg, name='Z')
        for c in ('Club A', 'Club B'):
            club = self._club(c, zone=z)
            sw = Swimmer.objects.create(name=f'S {c}', sex='M', nationality=self.eg, club=c)
            self._swim(c, sw, '2025-03-01', 5500)
        res = self.client.get(f'/api/v1/zones/{z.id}/depth/?pool=LCM')
        self.assertEqual(res.status_code, 200)


class ZonePredictionEndpointTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False, sort_order=1)

    def _swim(self, club, sw, date, cs):
        champ = Championship.objects.create(name=f'M {date}', date=date, pool='LCM', country=self.eg)
        Result.objects.create(swimmer=sw, championship=champ, event=self.ev, round_type='Finals',
                              category='', team=club, time_centiseconds=cs, fina_points=600)

    def test_prediction_single_club_zone_matches_team(self):
        club = Team.objects.create(name='Club A', country=self.eg)
        z = Zone.objects.create(country=self.eg, name='Z'); club.zone = z; club.save()
        sw = Swimmer.objects.create(name='A One', sex='M', nationality=self.eg, club='Club A', birth_year=2008)
        self._swim('Club A', sw, '2025-03-01', 5600)
        self._swim('Club A', sw, '2026-03-01', 5500)
        zj = self.client.get(f'/api/v1/zones/{z.id}/prediction/?pool=LCM').json()
        tj = self.client.get(f'/api/v1/teams/{club.id}/prediction/?pool=LCM').json()
        self.assertEqual(zj, tj)
        self.assertTrue(zj['items'])  # at least one projection

    def test_prediction_zero_member_zone_200(self):
        z = Zone.objects.create(country=self.eg, name='Empty')
        res = self.client.get(f'/api/v1/zones/{z.id}/prediction/?pool=LCM')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['items'], [])


class ZoneRankingEndpointTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.tn = Country.objects.create(name='Tunisia', code='TUN')
        self.ev = Event.objects.create(name='100 M Freestyle', distance=100,
                                       stroke='Freestyle', is_relay=False, sort_order=1)

    def _zone_with_medals(self, country, name, club_name, medals):
        z = Zone.objects.create(country=country, name=name)
        Team.objects.create(name=club_name, country=country, zone=z)
        champ = Championship.objects.create(name=f'M {name}', date='2025-03-01', pool='LCM', country=country)
        for i, mt in enumerate(medals):
            sw = Swimmer.objects.create(name=f'{name} {i}', sex='M', nationality=country, club=club_name)
            r = Result.objects.create(swimmer=sw, championship=champ, event=self.ev, round_type='Finals',
                                      category='', team=club_name, time_centiseconds=5500 + i)
            Medal.objects.create(swimmer=sw, championship=champ, event=self.ev, medal_type=mt, result=r)
        return z

    def test_ranking_lists_country_zones_by_total(self):
        big = self._zone_with_medals(self.eg, 'Cairo', 'Club A', ['GOLD', 'GOLD', 'SILVER'])
        small = self._zone_with_medals(self.eg, 'Giza', 'Club B', ['BRONZE'])
        rows = self.client.get(f'/api/v1/zones/{big.id}/ranking/').json()
        by_id = {r['zone_id']: r for r in rows}
        self.assertIn(big.id, by_id); self.assertIn(small.id, by_id)
        self.assertEqual(by_id[big.id]['gold'], 2)
        self.assertEqual(by_id[big.id]['silver'], 1)
        self.assertEqual(by_id[big.id]['total'], 3)
        self.assertEqual(by_id[small.id]['bronze'], 1)
        self.assertEqual(by_id[small.id]['total'], 1)
        # ordered by total desc
        self.assertEqual([r['zone_id'] for r in rows][:2], [big.id, small.id])

    def test_ranking_excludes_other_country_zones(self):
        eg_zone = self._zone_with_medals(self.eg, 'Cairo', 'Club A', ['GOLD'])
        tn_zone = self._zone_with_medals(self.tn, 'Tunis', 'Club T', ['GOLD'])
        rows = self.client.get(f'/api/v1/zones/{eg_zone.id}/ranking/').json()
        ids = {r['zone_id'] for r in rows}
        self.assertIn(eg_zone.id, ids)
        self.assertNotIn(tn_zone.id, ids)


from unittest.mock import patch
from types import SimpleNamespace
from teams.views import TeamViewSet
from zones.views import ZoneViewSet
from championships.models import Classification


class ZoneMeetOutlookParityTests(TestCase):
    """The zone meet-outlook must filter upcoming meets exactly like the team
    version: keep National/Other-classified meets in the zone's own country,
    match member-club names."""
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.natl = Classification.objects.get_or_create(name='National')[0]
        self.club = Team.objects.create(name='Club A', country=self.eg)
        self.zone = Zone.objects.create(country=self.eg, name='Z')
        self.club.zone = self.zone; self.club.save()
        self.champ = Championship.objects.create(name='Nationals', date='2099-06-01',
                                                 end_date='2099-06-02', pool='LCM',
                                                 country=self.eg, classification=self.natl)

    def test_meet_outlook_matches_team(self):
        field = {'club': 'Club A', 'country_name': 'Egypt', 'swimmer_id': 1, 'name': 'A One',
                 'p_gold': 60, 'p_silver': 10, 'p_bronze': 5, 'p_medal': 75,
                 'seed': '1:00.00', 'status': 'Q', 'place_range': '1-2'}
        data = SimpleNamespace(data={'events': [{'event': '100 Free', 'gender': 'M',
                                                 'age_group': 'Open', 'field': [field]}]})
        with patch('predictions.views._upcoming_qs', return_value=[self.champ]), \
             patch('predictions.views._get_or_compute', return_value=data):
            team_out = TeamViewSet()._meet_outlook(self.club)
            zone_out = ZoneViewSet()._meet_outlook(self.zone)
        self.assertTrue(team_out)  # the team endpoint surfaces this meet
        self.assertEqual(zone_out, team_out)


def _rows(res):
    body = res.json()
    return body['results'] if isinstance(body, dict) and 'results' in body else body


class ZoneContentFilterTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.z = Zone.objects.create(country=self.eg, name='Cairo')
        self.member = Team.objects.create(name='Club A', country=self.eg, zone=self.z)
        self.outsider = Team.objects.create(name='Club X', country=self.eg)  # no zone

    def test_news_zone_filter(self):
        from news.models import Article
        a_in = Article.objects.create(title='In', team=self.member, status='PUBLISHED', published_at='2025-01-01')
        Article.objects.create(title='Out', team=self.outsider, status='PUBLISHED', published_at='2025-01-01')
        ids = {r['id'] for r in _rows(self.client.get(f'/api/v1/news/?zone={self.z.id}'))}
        self.assertEqual(ids, {a_in.id})
        bad = self.client.get('/api/v1/news/?zone=abc')
        self.assertEqual(_rows(bad), [])

    def test_media_zone_filter(self):
        from media_app.models import Album
        al_in = Album.objects.create(title='In', team=self.member)
        Album.objects.create(title='Out', team=self.outsider)
        ids = {r['id'] for r in _rows(self.client.get(f'/api/v1/media/albums/?zone={self.z.id}'))}
        self.assertEqual(ids, {al_in.id})
        bad = self.client.get('/api/v1/media/albums/?zone=abc')
        self.assertEqual(_rows(bad), [])

    def test_training_zone_filter(self):
        from teams.models import TrainingSession
        t_in = TrainingSession.objects.create(team=self.member, date='2025-05-01', start_time='17:00')
        TrainingSession.objects.create(team=self.outsider, date='2025-05-01', start_time='17:00')
        ids = {r['id'] for r in _rows(self.client.get(f'/api/v1/training-sessions/?zone={self.z.id}'))}
        self.assertEqual(ids, {t_in.id})
        bad = self.client.get('/api/v1/training-sessions/?zone=abc')
        self.assertEqual(_rows(bad), [])
