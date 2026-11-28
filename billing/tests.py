import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from compliance.models import OperatorProfile

from . import compta, documents
from .models import Client, FiscalSettings, Invoice, Payment, Quote, QuoteLine


def lines_post(rows, prefix="lines", initial=0):
    data = {f"{prefix}-TOTAL_FORMS": str(len(rows)), f"{prefix}-INITIAL_FORMS": str(initial),
            f"{prefix}-MIN_NUM_FORMS": "0", f"{prefix}-MAX_NUM_FORMS": "1000"}
    for i, (desc, q, unit, price) in enumerate(rows):
        data.update({f"{prefix}-{i}-description": desc, f"{prefix}-{i}-quantity": q, f"{prefix}-{i}-unit": unit,
                     f"{prefix}-{i}-unit_price": price})
    return data


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class BillingFlowTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        op = OperatorProfile.get()
        op.legal_name, op.siret, op.siren = "Jean DUPONT", "12345678900011", "123456789"
        op.address, op.email = "1 RUE DES DRONES\n75000 PARIS FRANCE", "contact@example.org"
        op.save()
        fs = FiscalSettings.get()
        fs.iban = "FR76 3000 6000 0112 3456 7890 189"
        fs.save()
        self.cust = Client.objects.create(name="Domaine Exemple", siret="98765432100019", address="2 chemin des Vignes",
                                          postcode="34000", city="Montpellier", email="compta@example.com")

    def test_full_flow(self):
        today = timezone.localdate()
        # quote through the editor (header + line formset)
        data = {"client": self.cust.pk, "subject": "Vidéo aérienne du domaine", "date": today.isoformat(),
                "status": "draft", "deposit_pct": "0", **lines_post([("Captation drone 4K", "1", "half", "450"), ("Montage", "3", "hour", "60")])}
        r = self.client.post(reverse("billing:quote_create"), data)
        q = Quote.objects.get()
        self.assertRedirects(r, q.get_absolute_url())
        self.assertEqual(q.total, Decimal("630.00"))
        self.assertTrue(q.number.startswith(f"D{today.year}-"))
        self.assertEqual(self.client.get(reverse("billing:pdf", args=["devis", q.pk]))["Content-Type"], "application/pdf")
        self.assertContains(self.client.get(q.get_absolute_url()), "630,00")

        # quote -> draft invoice -> issue
        self.client.post(reverse("billing:quote_to_invoice", args=[q.pk]))
        inv = Invoice.objects.get()
        self.assertTrue(inv.is_draft)
        self.assertEqual(inv.number, "")
        draft_pdf = self.client.get(reverse("billing:pdf", args=["facture", inv.pk]))
        self.assertEqual(draft_pdf.status_code, 200)
        self.client.post(reverse("billing:invoice_issue", args=[inv.pk]))
        inv.refresh_from_db()
        self.assertEqual((inv.status, inv.number), ("issued", f"F{today.year}-0001"))
        self.assertEqual(inv.due_date, today + timedelta(days=30))
        self.assertTrue(inv.pdf)

        # Factur-X: XML embedded, EN 16931 level, VAT exemption
        from facturx import get_facturx_xml_from_pdf, get_level

        with inv.pdf.open("rb") as f:
            _, xml = get_facturx_xml_from_pdf(f.read(), check_xsd=True)
        from lxml import etree
        self.assertEqual(get_level(etree.fromstring(xml)), "en16931")
        self.assertIn(b"VATEX-FR-FRANCHISE", xml)
        self.assertIn(b"FR7630006000011234567890189", xml)
        self.assertIn(b"<ram:GrandTotalAmount>630.00</ram:GrandTotalAmount>", xml)

        # issued invoice is frozen
        r = self.client.get(reverse("billing:invoice_edit", args=[inv.pk]))
        self.assertEqual(r.status_code, 302)
        self.client.post(reverse("billing:invoice_delete", args=[inv.pk]))
        self.assertTrue(Invoice.objects.filter(pk=inv.pk).exists())

        # payment -> paid, receipts book, URSSAF estimate
        self.client.post(reverse("billing:payment_add", args=[inv.pk]),
                         {"date": today.isoformat(), "amount": "630", "method": "transfer"})
        inv.refresh_from_db()
        self.assertEqual(inv.status, "paid")
        s = compta.summary(today.year)
        self.assertEqual(s["ca"], Decimal("630.00"))
        self.assertEqual(s["contributions"], Decimal("162.54"))  # 630 x 25.8 %
        csv = self.client.get(reverse("billing:recettes_csv")).content.decode("utf-8")
        self.assertIn(f"F{today.year}-0001", csv)
        self.assertIn("630,00", csv)
        self.assertContains(self.client.get(reverse("billing:compta")), "Livre des recettes")

        # credit note: new number in the same sequence, refund is negative
        self.client.post(reverse("billing:invoice_credit", args=[inv.pk]))
        cn = Invoice.objects.get(kind="credit")
        self.client.post(reverse("billing:invoice_issue", args=[cn.pk]))
        cn.refresh_from_db()
        self.assertEqual(cn.number, f"F{today.year}-0002")
        with cn.pdf.open("rb") as f:
            _, xml = get_facturx_xml_from_pdf(f.read())
        self.assertIn(b"<ram:TypeCode>381</ram:TypeCode>", xml)
        self.client.post(reverse("billing:payment_add", args=[cn.pk]), {"date": today.isoformat(), "amount": "630", "method": "transfer"})
        self.assertEqual(Payment.objects.get(invoice=cn).amount, Decimal("-630.00"))
        self.assertEqual(compta.summary(today.year)["ca"], Decimal("0.00"))

    def test_issue_blocked_without_siret_or_after_closure(self):
        inv = Invoice.objects.create(client=self.cust, subject="Test")
        inv.lines.create(description="Vol", unit_price=100)
        op = OperatorProfile.get()
        op.activity_end = date(2024, 9, 26)
        op.save()
        r = self.client.post(reverse("billing:invoice_issue", args=[inv.pk]), follow=True)
        self.assertContains(r, "cessée le 26/09/2024")
        inv.refresh_from_db()
        self.assertTrue(inv.is_draft)
        self.assertEqual(inv.number, "")

    def test_numbering_is_continuous(self):
        for i in range(3):
            inv = Invoice.objects.create(client=self.cust, subject=f"P{i}", date=date(2026, 3, 1))
            inv.lines.create(description="x", unit_price=10)
            inv.issue()
        self.assertEqual(sorted(Invoice.objects.values_list("number", flat=True)), ["F2026-0001", "F2026-0002", "F2026-0003"])

    def test_pages_and_alerts(self):
        q = Quote.objects.create(client=self.cust, subject="Devis")
        QuoteLine.objects.create(quote=q, description="x", unit_price=5)
        for url in [reverse("billing:quote_list"), reverse("billing:invoice_list"), reverse("billing:quote_create"),
                    reverse("billing:invoice_create"), reverse("billing:settings"), reverse("billing:client_list"),
                    reverse("billing:compta") + "?annee=2025", q.get_absolute_url()]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        inv = Invoice.objects.create(client=self.cust, subject="Ancienne", date=date(2026, 1, 5))
        inv.lines.create(description="x", unit_price=40000)
        inv.issue()
        Payment.objects.create(invoice=inv, date=timezone.localdate(), amount=Decimal("39000"))
        from core.alerts import collect_alerts
        msgs = " ".join(a["message"] for a in collect_alerts())
        self.assertIn("seuil de franchise de TVA", msgs)
        if timezone.localdate() > inv.due_date:
            self.assertIn("impayée", msgs)

    def test_split_address(self):
        self.assertEqual(documents.split_address("1 RUE DES DRONES\n75000 Paris FRANCE"), ("1 RUE DES DRONES", "75000", "Paris"))
