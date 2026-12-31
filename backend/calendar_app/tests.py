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
