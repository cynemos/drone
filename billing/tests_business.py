import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from facturx import get_facturx_xml_from_pdf

from compliance.models import OperatorProfile

from . import compta, mailer
from .models import (Clause, Client, EmailLog, Expense, FiscalSettings, Interaction, Invoice, Payment, Quote, QuoteLine,
                     Service)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(), EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class BusinessTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        op = OperatorProfile.get()
        op.legal_name, op.siret, op.siren, op.email = "Jean DUPONT", "12345678900011", "123456789", "pilote@example.org"
        op.address = "1 RUE DES DRONES\n75000 PARIS"
        op.save()
        self.cust = Client.objects.create(name="Domaine Exemple", email="compta@example.com", contact="Marie")

    def quote(self, total=1000, deposit=30):
        q = Quote.objects.create(client=self.cust, subject="Film", deposit_pct=deposit)
        QuoteLine.objects.create(quote=q, description="Captation", unit_price=total)
        return q

    def read_xml(self, inv):
        inv.refresh_from_db()
        with inv.pdf.open("rb") as f:
            return get_facturx_xml_from_pdf(f.read(), check_xsd=True)[1]

    def test_default_clauses_and_catalogue_in_editor(self):
        self.assertTrue(Clause.objects.filter(default=True).exists())  # seeded by migration
        Service.objects.create(name="Demi-journée drone", unit="half", unit_price=450)
        r = self.client.get(reverse("billing:quote_create"))
        self.assertContains(r, "Demi-journée drone")
        self.assertContains(r, 'id="services-data"')
        q = self.quote()
        q.clauses.set(Clause.objects.filter(default=True))
        self.assertEqual(self.client.get(reverse("billing:pdf", args=["devis", q.pk])).status_code, 200)

    def test_send_quote_and_public_acceptance(self):
        q = self.quote()
        r = self.client.post(reverse("billing:send_email", args=["devis", q.pk]),
                             {"to": "compta@example.com", "subject": "Devis", "body": "Bonjour"})
        self.assertRedirects(r, q.get_absolute_url())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        q.refresh_from_db()
        self.assertEqual(q.status, "sent")
        # prefilled message carries the public link
        self.assertIn(str(q.token), mailer.default_message(q, EmailLog.Kind.QUOTE)[1])
        self.client.logout()
        url = q.get_public_url()
        self.assertContains(self.client.get(url), "Accepter le devis")
        self.client.post(url, {"action": "accept", "name": "Marie Martin"})  # no checkbox: refused
        q.refresh_from_db()
        self.assertEqual(q.status, "sent")
        self.client.post(url, {"action": "accept", "name": "Marie Martin", "agree": "1", "comment": "OK pour le 12"})
        q.refresh_from_db()
        self.assertEqual((q.status, q.accepted_by), ("accepted", "Marie Martin"))
        self.assertTrue(Interaction.objects.filter(client=self.cust, summary__contains="accepté en ligne").exists())
        self.assertEqual(self.client.get(reverse("public_quote_pdf", args=[q.token]))["Content-Type"], "application/pdf")
        self.assertEqual(self.client.get(reverse("billing:quote_list")).status_code, 302)  # rest stays private

    def test_deposit_then_balance(self):
        q = self.quote(1000, 30)
        self.client.post(reverse("billing:quote_deposit", args=[q.pk]), {"pct": "30"})
        dep = Invoice.objects.get(kind="deposit")
        self.assertEqual(dep.total, Decimal("300.00"))
        self.client.post(reverse("billing:invoice_issue", args=[dep.pk]))
        self.assertIn(b"<ram:TypeCode>386</ram:TypeCode>", self.read_xml(dep))
        self.client.post(reverse("billing:quote_to_invoice", args=[q.pk]))
        final = Invoice.objects.get(kind="invoice")
        self.client.post(reverse("billing:invoice_issue", args=[final.pk]))
        final.refresh_from_db()
        self.assertEqual((final.prepaid, final.due_total), (Decimal("300.00"), Decimal("700.00")))
        xml = self.read_xml(final)
        self.assertIn(b"<ram:TotalPrepaidAmount>300.00</ram:TotalPrepaidAmount>", xml)
        self.assertIn(b"<ram:DuePayableAmount>700.00</ram:DuePayableAmount>", xml)
        today = timezone.localdate()
        Payment.objects.create(invoice=dep, date=today, amount=300)
        Payment.objects.create(invoice=final, date=today, amount=700)
        final.refresh_paid()
        self.assertEqual(final.status, "paid")
        self.assertEqual(compta.summary(today.year)["ca"], Decimal("1000.00"))
        self.assertEqual(compta.summary(today.year)["invoiced"], Decimal("1000.00"))

    def test_vat_regime(self):
        fs = FiscalSettings.get()
        fs.vat_liable, fs.vat_number = True, "FR12123456789"
        fs.save()
        inv = Invoice.objects.create(client=self.cust, subject="Avec TVA")
        inv.lines.create(description="Vol", unit_price=100, vat_rate=20)
        inv.lines.create(description="Livre", unit_price=50, vat_rate="5.5")
        self.assertEqual((inv.total_ht, inv.total_vat, inv.total), (Decimal("150.00"), Decimal("22.75"), Decimal("172.75")))
        self.client.post(reverse("billing:invoice_issue", args=[inv.pk]))
        xml = self.read_xml(inv)
        self.assertIn(b"<ram:CategoryCode>S</ram:CategoryCode>", xml)
        self.assertIn(b'schemeID="VA">FR12123456789', xml)
        self.assertIn(b"<ram:GrandTotalAmount>172.75</ram:GrandTotalAmount>", xml)
        Payment.objects.create(invoice=inv, date=timezone.localdate(), amount=Decimal("172.75"))
        self.assertEqual(compta.receipts(date(2000, 1, 1), date(2100, 1, 1)), Decimal("150.00"))  # CA is HT
        # an old franchise invoice keeps its regime
        old = Invoice.objects.create(client=self.cust, subject="x", vat_regime="franchise")
        self.assertFalse(old.vat_applies)

    def test_automatic_reminders(self):
        fs = FiscalSettings.get()
        fs.auto_reminders, fs.reminder_days = True, "7,21"
        fs.save()
        inv = Invoice.objects.create(client=self.cust, subject="Ancienne", date=timezone.localdate() - timedelta(days=60))
        inv.lines.create(description="x", unit_price=100)
        inv.issue()
        inv.due_date = timezone.localdate() - timedelta(days=25)
        inv.save()
        self.assertEqual(len(mailer.run_reminders()), 1)
        self.assertEqual(len(mailer.run_reminders()), 0)  # same step not sent twice
        log = EmailLog.objects.get(kind="reminder")
        self.assertEqual(log.step, 21)
        self.assertIn("malgré mes relances", mail.outbox[0].body.lower())

    def test_crm_profitability_calendar(self):
        Interaction.objects.create(client=self.cust, summary="Appel", next_action="Envoyer devis",
                                   next_date=timezone.localdate())
        r = self.client.get(self.cust.get_absolute_url())
        self.assertContains(r, "Envoyer devis")
        from core.alerts import collect_alerts
        self.assertIn("Envoyer devis", " ".join(a["message"] for a in collect_alerts()))
        year = timezone.localdate().year
        Expense.objects.create(date=date(year, 1, 10), label="Drone", category="equipment", amount=3000, depreciation_years=3)
        Expense.objects.create(date=date(year, 2, 1), label="Hélices", category="parts", amount=60)
        p = compta.profitability(year)
        self.assertEqual(p["charges"], Decimal("1060.00"))
        self.assertEqual(p["cash_out"], Decimal("3060.00"))
        self.assertContains(self.client.get(reverse("billing:profitability")), "Coût d'une heure de vol")
        labels = [x["label"] for x in compta.tax_calendar(year)]
        self.assertIn("Paiement de la CFE", labels)
        self.assertTrue(any(lab.startswith("Déclaration des revenus") for lab in labels))
        for name in ["service_list", "clause_list", "expense_list", "expense_create", "settings", "compta"]:
            self.assertEqual(self.client.get(reverse(f"billing:{name}")).status_code, 200, name)
