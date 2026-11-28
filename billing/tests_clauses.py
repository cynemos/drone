from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Clause, Client, Quote


class ClauseTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        self.cust = Client.objects.create(name="Domaine Exemple")

    def test_default_clauses_checked_saved_and_shown(self):
        page = self.client.get(reverse("billing:quote_create"))
        defaults = Clause.objects.filter(default=True)
        self.assertTrue(defaults.exists())
        for cl in defaults:
            self.assertContains(page, f'value="{cl.pk}"')
        self.assertContains(page, 'type="checkbox" name="clauses"')
        self.assertContains(page, "checked", count=defaults.count())
        today = timezone.localdate().isoformat()
        self.client.post(reverse("billing:quote_create"), {
            "client": self.cust.pk, "subject": "Film", "date": today, "valid_until": today, "status": "draft",
            "deposit_pct": 30, "clauses": [c.pk for c in defaults],
            "lines-TOTAL_FORMS": 1, "lines-INITIAL_FORMS": 0,
            "lines-0-description": "Captation", "lines-0-quantity": 1, "lines-0-unit": "flat", "lines-0-unit_price": 500})
        q = Quote.objects.get()
        self.assertEqual(q.clauses.count(), defaults.count())
        self.client.logout()
        public = self.client.get(q.get_public_url())
        self.assertContains(public, "Conditions particulières")
        self.assertContains(public, "Cession des droits d&#x27;auteur")
