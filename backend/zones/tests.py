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


from championships.models import Championship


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
