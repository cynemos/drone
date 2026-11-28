import tempfile
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from billing.models import Client, Interaction, Invoice
from missions.models import Mission

from .models import Deliverable, TimeEntry


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(), EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class StudioTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        self.cust = Client.objects.create(name="Domaine Exemple", email="c@example.com")
        self.m = Mission.objects.create(title="Film vendanges", client="Domaine Exemple", start_date=timezone.localdate())

    def test_deliverable_flow(self):
        r = self.client.post(reverse("studio:deliverable_create", args=[self.m.pk]), {
            "title": "Film 90 s", "kind": "edit", "version": 1, "status": "progress",
            "delivery_url": "https://example.com/film", "due_date": (timezone.localdate() - timedelta(days=1)).isoformat()})
        d = Deliverable.objects.get()
        self.assertEqual(r.status_code, 302)
        from core.alerts import collect_alerts
        self.assertIn("livraison en retard", " ".join(a["message"] for a in collect_alerts()))
        self.client.post(reverse("studio:deliverable_send", args=[d.pk]), {"to": "c@example.com", "subject": "Film", "body": "Lien"})
        d.refresh_from_db()
        self.assertEqual((d.status, len(mail.outbox)), ("sent", 1))
        self.client.logout()
        url = d.get_public_url()
        self.assertContains(self.client.get(url), "Valider la livraison")
        self.client.post(url, {"action": "changes", "name": "Marie", "comment": "0:42 couper"})
        d.refresh_from_db()
        self.assertEqual(d.status, "changes")
        self.assertIn("0:42 couper", d.client_feedback)
        self.client.force_login(User.objects.get(username="p"))
        self.client.post(reverse("studio:deliverable_status", args=[d.pk]), {"new_version": "1"})
        d.refresh_from_db()
        self.assertEqual((d.version, d.status), (2, "progress"))
        d.status = "sent"
        d.save()
        self.client.logout()
        self.client.post(url, {"action": "approve", "name": "Marie"})
        d.refresh_from_db()
        self.assertEqual((d.status, d.approved_by), ("approved", "Marie"))
        self.assertEqual(Interaction.objects.filter(client=self.cust).count(), 2)

    def test_time_tracking_and_invoice(self):
        self.client.post(reverse("studio:time_add", args=[self.m.pk]), {"task": "edit", "minutes": "90", "date": timezone.localdate().isoformat(), "billable": "on"})
        self.client.post(reverse("studio:time_add", args=[self.m.pk]), {"task": "grade", "start": "1", "date": timezone.localdate().isoformat(), "billable": "on"})
        running = TimeEntry.objects.get(task="grade")
        self.assertTrue(running.running)
        TimeEntry.objects.filter(pk=running.pk).update(started_at=timezone.now() - timedelta(minutes=30))
        self.client.post(reverse("studio:time_stop", args=[running.pk]))
        running.refresh_from_db()
        self.assertEqual(running.minutes, 30)
        page = self.client.get(reverse("missions:mission_detail", args=[self.m.pk]))
        self.assertContains(page, "Production vidéo")
        self.client.post(reverse("studio:time_invoice", args=[self.m.pk]))
        inv = Invoice.objects.get()
        self.assertEqual(inv.total, Decimal("120.00"))  # 2 h x 60 €/h
        self.assertEqual(TimeEntry.objects.filter(invoice=inv).count(), 2)
        self.assertContains(self.client.get(reverse("studio:board")), "Production vidéo")
        from billing import compta
        rows = compta.profitability(timezone.localdate().year)["missions"]
        self.assertEqual(rows[0]["hours"], 2.0)
