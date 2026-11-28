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


CERT_A2 = """Direction generale de l'aviation civile
CERTIFICAT DE COMPETENCE DE PILOTE A DISTANCE - SOUS-CATEGORIE A2
Titulaire : DUPONT Jean
Numero du certificat : FRA-RP-0001234567
Delivre le : 02/04/2024
Date d'expiration : 02/04/2029
"""

CERT_STS = """Attestation de formation pratique STS-01
Organisme de formation : AeroFormation SAS
Delivree le 10/06/2025
"""

OPERATOR = """AlphaTango - Extrait du registre des exploitants UAS
Numero d'enregistrement exploitant : FRAzx81k2m3n4p5
Raison sociale : CYNEPROD EI
SIRET : 123 456 789 00012
Adresse : 12 rue des Pilotes
69000 Lyon
Courriel : contact@example.org
"""


class CertificateAndProfileTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))

    def test_parse_certificates(self):
        from compliance.extract import parse_certificate
        a2 = parse_certificate(CERT_A2)
        self.assertEqual(a2["kind"], "A2")
        self.assertEqual(a2["number"], "FRA-RP-0001234567")
        self.assertEqual(a2["issuer"], "DGAC")
        self.assertEqual(a2["expires_on"], date(2029, 4, 2))
        self.assertEqual(a2["holder"], "DUPONT Jean")
        sts = parse_certificate(CERT_STS)
        self.assertEqual(sts["kind"], "STS-01")
        self.assertEqual(sts["issuer"], "AeroFormation SAS")
        self.assertEqual(sts["issued_on"], date(2025, 6, 10))
        self.assertTrue(sts["expiry_computed"])
        self.assertEqual(sts["expires_on"], date(2030, 6, 10))

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_certificate_upload_without_kind(self):
        from compliance.models import Certificate, OperatorProfile
        pdf = SimpleUploadedFile("a2.pdf", make_pdf(CERT_A2.splitlines()), content_type="application/pdf")
        r = self.client.post(reverse("compliance:certificate_create"), {"file": pdf}, follow=True)
        self.assertContains(r, "FRA-RP-0001234567")
        c = Certificate.objects.get()
        self.assertEqual((c.kind, c.issued_on, c.expires_on), ("A2", date(2024, 4, 2), date(2029, 4, 2)))
        self.assertEqual(OperatorProfile.get().pilot_name, "DUPONT Jean")

    def test_certificate_requires_kind_or_file(self):
        r = self.client.post(reverse("compliance:certificate_create"), {"number": "x"})
        self.assertContains(r, "joins le PDF")

    def test_parse_operator(self):
        from compliance.extract import parse_operator
        d = parse_operator(OPERATOR)
        self.assertEqual(d["operator_number"], "FRAZX81K2M3N4P5")
        self.assertEqual(d["legal_name"], "CYNEPROD EI")
        self.assertEqual(d["siret"], "12345678900012")
        self.assertIn("69000 Lyon", d["address"])
        self.assertEqual(d["email"], "contact@example.org")

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_profile_pdf_upload(self):
        from compliance.models import OperatorProfile
        pdf = SimpleUploadedFile("exploitant.pdf", make_pdf(OPERATOR.splitlines()), content_type="application/pdf")
        r = self.client.post(reverse("compliance:profile"), {"pdf": pdf}, follow=True)
        self.assertContains(r, "SIRET")
        op = OperatorProfile.get()
        self.assertEqual((op.operator_number, op.siret), ("FRAZX81K2M3N4P5", "12345678900012"))
        self.assertTrue(Document.objects.filter(category="operator").exists())
