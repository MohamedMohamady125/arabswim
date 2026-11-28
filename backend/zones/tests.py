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
