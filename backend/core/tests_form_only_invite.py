from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Country, Invite
from teams.models import Team

User = get_user_model()


class FormOnlyInviteTests(TestCase):
    def setUp(self):
        self.eg = Country.objects.create(name='Egypt', code='EGY')
        self.team = Team.objects.create(name='Cairo Club', country=self.eg)
        self.admin = User.objects.create_user(username='adm', password='x', role='ADMIN')

    def _create_invite(self, show_tabs):
        self.client.force_login(self.admin)
        res = self.client.post('/api/v1/auth/invites/',
                               {'kind': 'CLUB', 'target': self.team.id, 'show_tabs': show_tabs},
                               content_type='application/json')
        self.client.logout()
        return res

    def test_form_only_invite_creates_form_only_account(self):
        res = self._create_invite(False)
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()['show_tabs'], False)
        token = Invite.objects.get(team=self.team).token
        acc = self.client.post(f'/api/v1/auth/invites/open/{token}/',
                               {'email': 'owner@x.com', 'password': 'Sw1mZone!pass'},
                               content_type='application/json')
        self.assertEqual(acc.status_code, 201)
        self.assertTrue(acc.json()['user']['form_only'])
        self.assertTrue(User.objects.get(email='owner@x.com').form_only)

    def test_default_invite_is_with_tabs(self):
        res = self._create_invite(True)
        self.assertEqual(res.json()['show_tabs'], True)
        token = Invite.objects.get(team=self.team).token
        acc = self.client.post(f'/api/v1/auth/invites/open/{token}/',
                               {'email': 'owner2@x.com', 'password': 'Sw1mZone!pass'},
                               content_type='application/json')
        self.assertFalse(acc.json()['user']['form_only'])
