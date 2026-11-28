from datetime import date

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from compliance.extract import parse_alphatango
from compliance.models import Document
from fleet.models import Aircraft

import tempfile

SAMPLE = """REPUBLIQUE FRANCAISE
Direction generale de l'aviation civile - AlphaTango
EXTRAIT DU REGISTRE DES AERONEFS SANS EQUIPAGE A BORD
Numéro d'enregistrement : UAS-FR-778899
Constructeur : DJI
Modèle : Mavic 3 Pro
Numéro de série : 1581F5ABC123
Classe : C2
Masse maximale au décollage : 963 g
Date d'enregistrement : 14/03/2025
Date de fin de validité : 14/03/2030
Exploitant : FRAabcd1234efgh
"""


def make_pdf(lines):
    """Minimal one-page PDF with plain Helvetica text lines (ASCII), enough for pypdf text extraction."""
    content = "BT /F1 11 Tf 50 800 Td 14 TL " + " ".join(
        "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for ln in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return out.encode("latin-1")


class ExtractTests(TestCase):
    def test_parse_text(self):
        d = parse_alphatango(SAMPLE)
        self.assertEqual(d["registration_number"], "UAS-FR-778899")
        self.assertEqual(d["manufacturer"], "DJI")
        self.assertEqual(d["model"], "Mavic 3 Pro")
        self.assertEqual(d["serial_number"], "1581F5ABC123")
        self.assertEqual(d["class_mark"], "C2")
        self.assertEqual(d["mtow_g"], 963)
        self.assertEqual(d["registered_on"], date(2025, 3, 14))
        self.assertEqual(d["expires_on"], date(2030, 3, 14))
        self.assertEqual(d["operator_number"], "FRAABCD1234EFGH")

    def test_not_alphatango(self):
        self.assertEqual(parse_alphatango("Facture n° 12 du 01/02/2026"), {})


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class UploadTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))

    def test_upload_pdf_fills_document_and_aircraft(self):
        existing = Aircraft.objects.create(name="Mon Mavic", serial_number="1581F5ABC123")
        ascii_lines = SAMPLE.replace("é", "e").replace("è", "e").splitlines()
        pdf = SimpleUploadedFile("extrait.pdf", make_pdf(ascii_lines), content_type="application/pdf")
        r = self.client.post(reverse("compliance:document_create"), {"file": pdf, "category": "other"}, follow=True)
        self.assertEqual(r.status_code, 200)
        doc = Document.objects.get()
        self.assertEqual(doc.category, "aircraft_reg")
        self.assertEqual(doc.reference, "UAS-FR-778899")
        self.assertEqual(doc.issued_on, date(2025, 3, 14))
        self.assertEqual(doc.expires_on, date(2030, 3, 14))
        self.assertIn("Mavic 3 Pro", doc.title)
        existing.refresh_from_db()
        self.assertEqual(existing.name, "Mon Mavic")
        self.assertEqual(existing.registration_number, "UAS-FR-778899")
        self.assertEqual(existing.model, "Mavic 3 Pro")
        self.assertEqual(existing.alphatango_expires_on, date(2030, 3, 14))
        self.assertIn(existing, doc.aircraft.all())
        self.assertContains(r, "lié")
