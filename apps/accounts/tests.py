import os
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import User


class EnsureAdminTests(TestCase):
    def test_creates_and_updates_director(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "rahbar", "DJANGO_SUPERUSER_PASSWORD": "parol-12345"}):
            call_command("ensure_admin")
            u = User.objects.get(username="rahbar")
            self.assertEqual(u.role.code, "director")
            self.assertTrue(u.can("settings"))
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "rahbar", "DJANGO_SUPERUSER_PASSWORD": "yangi-parol-9"}):
            call_command("ensure_admin")
        u.refresh_from_db()
        self.assertTrue(u.check_password("yangi-parol-9"))

    def test_noop_without_variables(self):
        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "", "DJANGO_SUPERUSER_PASSWORD": ""}):
            call_command("ensure_admin")
        self.assertFalse(User.objects.exists())
