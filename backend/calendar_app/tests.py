from datetime import date

from django.test import TestCase

from core.models import Country
from championships.models import Championship
from .models import CalendarEvent


class CalendarCountryFilterTests(TestCase):
    """The ?country= filter decides which events reach a federation's page:
    meets it hosts, meets it participates in, and custom entries pinned to it.
    Everything else must stay off that page."""

    @classmethod
    def setUpTestData(cls):
        cls.egy = Country.objects.create(name='Egypt', code='EGY')
        cls.alg = Country.objects.create(name='Algeria', code='ALG')
        cls.mar = Country.objects.create(name='Morocco', code='MAR')

        # Egypt hosts an Arab championship; Algeria participates, Morocco does not.
        cls.arab = Championship.objects.create(
            name='Arab Championship', date=date(2027, 6, 1), pool='LCM',
            country=cls.egy, is_calendar_only=True)
        cls.arab.participating_countries.add(cls.alg)
        cls.ev_arab = CalendarEvent.objects.create(
            title='Arab Championship', date=date(2027, 6, 1),
            event_type='MEET', championship=cls.arab)

        # Moroccan nationals: host only.
        nats = Championship.objects.create(
            name='Moroccan Nationals', date=date(2027, 7, 1), pool='LCM',
            country=cls.mar, is_calendar_only=True)
        cls.ev_nats = CalendarEvent.objects.create(
            title='Moroccan Nationals', date=date(2027, 7, 1),
            event_type='MEET', championship=nats)

        # Custom entry pinned to Algeria, and one pinned to nobody.
        cls.ev_congress = CalendarEvent.objects.create(
            title='Federation Congress', date=date(2027, 8, 1),
            event_type='CUSTOM', country=cls.alg)
        cls.ev_floating = CalendarEvent.objects.create(
            title='Birthday', date=date(2027, 8, 2), event_type='CUSTOM')

    def titles(self, params=''):
        res = self.client.get(f'/api/v1/calendar/events/{params}')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        rows = data if isinstance(data, list) else data['results']
        return {r['title'] for r in rows}

    def test_host_sees_only_its_meets(self):
        self.assertEqual(self.titles('?country=%d' % self.mar.id), {'Moroccan Nationals'})

    def test_participant_sees_meet_and_pinned_custom(self):
        self.assertEqual(self.titles('?country=%d' % self.alg.id),
                         {'Arab Championship', 'Federation Congress'})

    def test_no_filter_returns_everything(self):
        self.assertEqual(self.titles(), {
            'Arab Championship', 'Moroccan Nationals',
            'Federation Congress', 'Birthday'})

    def test_malformed_country_is_ignored(self):
        self.assertEqual(self.titles('?country=abc'), {
            'Arab Championship', 'Moroccan Nationals',
            'Federation Congress', 'Birthday'})

    def test_serializer_exposes_meet_identity(self):
        res = self.client.get('/api/v1/calendar/events/?country=%d' % self.alg.id)
        row = next(r for r in (res.json() if isinstance(res.json(), list) else res.json()['results'])
                   if r['title'] == 'Arab Championship')
        self.assertEqual(row['host_country'], self.egy.id)
        self.assertEqual([p['id'] for p in row['participants']], [self.alg.id])


class CalendarTeamPinTests(TestCase):
    """CUSTOM entries can be pinned to a club or academy; ?team= returns
    only that organiser's entries and the serializer names it."""

    @classmethod
    def setUpTestData(cls):
        from teams.models import Team
        from academies.models import Academy
        cls.egy = Country.objects.create(name='Egypt', code='EGY')
        cls.club = Team.objects.create(name='Al Ahly', country=cls.egy)
        cls.academy = Team.objects.create(name='Sharks Academy', country=cls.egy,
                                          is_academy=True)
        cls.standalone = Academy.objects.create(name='Dolphins Academy', country=cls.egy)
        cls.ev_club = CalendarEvent.objects.create(
            title='Club Open Day', date=date(2027, 9, 1),
            event_type='CUSTOM', country=cls.egy, team=cls.club)
        cls.ev_academy = CalendarEvent.objects.create(
            title='Academy Clinic', date=date(2027, 9, 2),
            event_type='CUSTOM', country=cls.egy, team=cls.academy)
        cls.ev_standalone = CalendarEvent.objects.create(
            title='Dolphins Camp', date=date(2027, 9, 4),
            event_type='CUSTOM', country=cls.egy, academy=cls.standalone)
        CalendarEvent.objects.create(
            title='Federation Congress', date=date(2027, 9, 3),
            event_type='CUSTOM', country=cls.egy)

    def rows(self, params=''):
        res = self.client.get(f'/api/v1/calendar/events/{params}')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        return data if isinstance(data, list) else data['results']

    def test_team_filter_returns_only_that_teams_entries(self):
        rows = self.rows('?team=%d' % self.club.id)
        self.assertEqual({r['title'] for r in rows}, {'Club Open Day'})

    def test_malformed_team_is_ignored(self):
        self.assertEqual(len(self.rows('?team=abc')), 4)

    def test_serializer_names_the_organiser(self):
        row = next(r for r in self.rows() if r['title'] == 'Academy Clinic')
        self.assertEqual(row['team'], self.academy.id)
        self.assertEqual(row['team_name'], 'Sharks Academy')
        self.assertTrue(row['team_is_academy'])

    def test_academy_filter_and_serializer(self):
        rows = self.rows('?academy=%d' % self.standalone.id)
        self.assertEqual({r['title'] for r in rows}, {'Dolphins Camp'})
        self.assertEqual(rows[0]['academy_name'], 'Dolphins Academy')

    def test_create_accepts_academy_pin(self):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser('b', 'b@x.com', 'pw')
        self.client.force_login(admin)
        res = self.client.post('/api/v1/calendar/events/', {
            'title': 'Dolphins Gala', 'date': '2027-10-02',
            'event_type': 'CUSTOM', 'country': self.egy.id,
            'academy': self.standalone.id,
        }, content_type='application/json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['academy_name'], 'Dolphins Academy')

    def test_create_accepts_team_pin(self):
        from django.contrib.auth import get_user_model
        admin = get_user_model().objects.create_superuser('a', 'a@x.com', 'pw')
        self.client.force_login(admin)
        res = self.client.post('/api/v1/calendar/events/', {
            'title': 'Sharks Gala', 'date': '2027-10-01',
            'event_type': 'CUSTOM', 'country': self.egy.id,
            'team': self.academy.id,
        }, content_type='application/json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()['team_name'], 'Sharks Academy')
