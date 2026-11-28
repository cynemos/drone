"""PDF reading tests. Texts reproduce the exact layout of real 2026 DGAC / URSSAF PDFs (bilingual labels,
typographic apostrophes, English labels glued to values) with fictitious identities and numbers."""

import tempfile
from datetime import date

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from compliance import extract
from compliance.models import Certificate, Document, OperatorProfile
from fleet.models import Aircraft

AIRCRAFT_EXTRACT = """EXTRAIT DU REGISTRE DES AÉRONEFS CIVILS
CIRCULANT SANS PERSONNE A BORD
EXTRACT OF THE CIVIL UNMANNED AICRAFT REGISTER
Données valables à la date du: 28/11/2026 à 17:58
Data valid on
Statut : Valide
Status
N° D’ENREGISTREMENT : UAS-FR-111222
REGISTRATION NO
AÉRONEF :
AIRCRAFT
Type d’aéronef: Multirotors
Aircraft type
Constructeur : DJI
Manufacturer
Modèle : Avata
Model
Numéro de série : 1581F4TEST0001
Serial number
Plage de masse : 0 < M < 800 g
Mass range
Dispositif de signalement électronique : Non
Electronic reporting device
Pilote automatique : Non
Autopilot
\t(CO-)PROPRIÉTAIRE :
Monsieur Jean DUPONT né(e) le 01/01/1980 à 75000 Paris, FRANCE
Nom commercial : DRONEXEMPLE
\tDATE D’ENREGISTREMENT : 02/01/2026
REGISTRATION DATE
\tDATE DE FIN DE VALIDITÉ : 01/01/2031
END OF VALIDITY
"""

OPERATOR_STATEMENT = """RELEVÉ DE SITUATION D’EXPLOITANT D’UAS
UAS OPERATOR STATEMENT OF SITUATION
Données valables à la date du: 28/11/2026
\tEXPLOITANTOPERATOR Nom : Monsieur Jean DUPONTName
Date de naissance : 01/01/1980Birth date
Numéro d'identification : 123456789Identification number
Exploitant enregistré en France : OUI (YES)Operator registered in France
Numéro d'enregistrement : FRAtest1234abcdeRegistration number
Date d’enregistrement : 28/11/2026Registration date
Date de fin de validité : 27/11/2031Expiration date
\tPas de déclaration d'exploitation en France valide (no valid
operational declaration in France)
Pas de LUC valide émis par la DGAC (no valid LUC issued by
"""

A1A3_EXAM = """Direction générale de l’Aviation civile
Attestation de réussite à l’examen en ligne pour exercer les fonctions de télépilote dans les sous-catégories A1 et A3
Nom / Last name                   DUPONT
Prénom / First name              Jean
Numéro de télépilote / Remote pilot identifier             FRA-RP-000000012345
Date de fin de validité / Expiration date                     06/05/2029
Attestation générée le / Printed on       28/11/2026 à 18:06
"""

LOISIR_TRAINING = """FORMATION DES TÉLÉPILOTES D’AÉRONEFS CIVILS CIRCULANT
SANS PERSONNE A BORD UTILISÉS A DES FINS DE LOISIR
\tAttestation générée le: 28/11/2026 à 18:06
\tStatut : VALIDE
TITULAIRE:
Nom: DUPONT
Prénom: Jean
Date de naissance : 01/01/1980
Organisme formateur : DGAC
Référence : 375
\tDATE DE FORMATION : 07/05/2024
\tDATE DE FIN DE VALIDITE : 06/05/2029
"""

URSSAF = """Mes informations personnelles
Nom d'usage Dupont
Prénom Jean
Date de naissance 01/01/1980
N° de Sécurité sociale 1800175000000
SIRET (système d'identification du répertoire des établissements) 12345678900011
NAF (Nomenclature d'Activités Française) 5912Z POST-PRODUC. FILMS, VIDEO, PROGRAMMES TV
Date d'immatriculation 01/01/2024
Adresse professionnelle 1 RUE DES DRONES 75000 PARIS
N° de compte auto-entrepreneur 917000000000000000 (Profession Libérale Non Réglementée)
"""


def make_pdf(text):
    """Minimal one-page PDF with plain Helvetica text lines, enough for pypdf text extraction."""
    lines = [ln.encode("latin-1", "replace").decode("latin-1") for ln in text.replace("’", "'").splitlines()]
    content = "BT /F1 9 Tf 30 810 Td 11 TL " + " ".join(
        "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for ln in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content.encode('latin-1'))} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    return out.encode("latin-1")


class ParseTests(TestCase):
    def test_aircraft_extract(self):
        kind, d = extract.read(AIRCRAFT_EXTRACT)
        self.assertEqual(kind, "aircraft_reg")
        self.assertEqual(d["registration_number"], "UAS-FR-111222")
        self.assertEqual((d["manufacturer"], d["model"]), ("DJI", "Avata"))
        self.assertEqual(d["serial_number"], "1581F4TEST0001")
        self.assertEqual(d["mass_range"], "0 < M < 800 g")
        self.assertEqual(d["aircraft_type"], "Multirotors")
        self.assertFalse(d["electronic_signal"])
        self.assertEqual(d["registered_on"], date(2026, 1, 2))
        self.assertEqual(d["expires_on"], date(2031, 1, 1))
        self.assertEqual(d["trade_name"], "DRONEXEMPLE")
        self.assertNotIn("1980", str(d))  # owner's birth date never kept

    def test_operator_statement(self):
        kind, d = extract.read(OPERATOR_STATEMENT)
        self.assertEqual(kind, "operator")
        self.assertEqual(d["operator_number"], "FRAtest1234abcde")
        self.assertEqual(d["pilot_name"], "Jean DUPONT")
        self.assertEqual(d["siren"], "123456789")
        self.assertEqual((d["registered_on"], d["expires_on"]), (date(2026, 11, 28), date(2031, 11, 27)))
        self.assertFalse(d["sts_declaration"])

    def test_a1a3_exam(self):
        kind, d = extract.read(A1A3_EXAM)
        self.assertEqual(kind, "certificate")
        self.assertEqual(d["kind"], "A1A3")
        self.assertEqual(d["number"], "FRA-RP-000000012345")
        self.assertEqual(d["issuer"], "DGAC")
        self.assertEqual(d["expires_on"], date(2029, 5, 6))
        self.assertEqual(d["issued_on"], date(2024, 5, 7))  # expiry - 5 years + 1 day
        self.assertEqual(d["holder"], "Jean DUPONT")

    def test_loisir_training(self):
        kind, d = extract.read(LOISIR_TRAINING)
        self.assertEqual((kind, d["kind"]), ("certificate", "loisir"))
        self.assertEqual(d["number"], "375")
        self.assertEqual(d["issued_on"], date(2024, 5, 7))  # training date, not birth / printing date
        self.assertEqual(d["expires_on"], date(2029, 5, 6))

    def test_urssaf(self):
        kind, d = extract.read(URSSAF)
        self.assertEqual(kind, "urssaf")
        self.assertEqual(d["legal_name"], "Jean DUPONT")
        self.assertEqual(d["siret"], "12345678900011")
        self.assertTrue(d["naf"].startswith("5912Z"))
        self.assertEqual(d["activity_start"], date(2024, 1, 1))
        self.assertEqual(d["address"], "1 RUE DES DRONES 75000 PARIS")
        self.assertNotIn("1800175000000", str(d))  # social security number never kept

    def test_unknown(self):
        self.assertEqual(extract.read("Facture n° 12 du 01/02/2026")[1], {})


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class UploadTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))

    def pdf(self, text, name="doc.pdf"):
        return SimpleUploadedFile(name, make_pdf(text), content_type="application/pdf")

    def test_smart_import_all_documents(self):
        existing = Aircraft.objects.create(name="Mon Avata", serial_number="1581F4TEST0001")
        files = [self.pdf(t, f"{i}.pdf") for i, t in enumerate([AIRCRAFT_EXTRACT, OPERATOR_STATEMENT, A1A3_EXAM, URSSAF])]
        r = self.client.post(reverse("compliance:import"), {"pdfs": files})
        self.assertEqual(r.status_code, 200)
        existing.refresh_from_db()
        self.assertEqual(existing.name, "Mon Avata")
        self.assertEqual(existing.registration_number, "UAS-FR-111222")
        self.assertEqual(existing.alphatango_expires_on, date(2031, 1, 1))
        self.assertEqual(existing.mass_range, "0 < M < 800 g")
        doc = Document.objects.get(category="aircraft_reg")
        self.assertIn(existing, doc.aircraft.all())
        self.assertEqual(doc.expires_on, date(2031, 1, 1))
        cert = Certificate.objects.get()
        self.assertEqual((cert.kind, cert.number), ("A1A3", "FRA-RP-000000012345"))
        op = OperatorProfile.get()
        self.assertEqual(op.operator_number, "FRAtest1234abcde")
        self.assertEqual(op.operator_expires_on, date(2031, 11, 27))
        self.assertEqual(op.siret, "12345678900011")
        self.assertEqual(op.trade_name, "DRONEXEMPLE")
        # re-import is idempotent: same records updated, no duplicates
        self.client.post(reverse("compliance:import"), {"pdfs": [self.pdf(AIRCRAFT_EXTRACT), self.pdf(A1A3_EXAM)]})
        self.assertEqual(Document.objects.filter(category="aircraft_reg").count(), 1)
        self.assertEqual(Certificate.objects.count(), 1)
        self.assertEqual(Aircraft.objects.count(), 1)

    def test_certificate_form_with_pdf_only(self):
        r = self.client.post(reverse("compliance:certificate_create"), {"file": self.pdf(A1A3_EXAM)}, follow=True)
        self.assertContains(r, "FRA-RP-000000012345")
        c = Certificate.objects.get()
        self.assertEqual((c.kind, c.expires_on), ("A1A3", date(2029, 5, 6)))
        self.assertEqual(OperatorProfile.get().pilot_name, "Jean DUPONT")

    def test_certificate_requires_kind_or_file(self):
        r = self.client.post(reverse("compliance:certificate_create"), {"number": "x"})
        self.assertContains(r, "joins le PDF")

    def test_document_form_and_viewer(self):
        r = self.client.post(reverse("compliance:document_create"), {"file": self.pdf(AIRCRAFT_EXTRACT), "category": "other"}, follow=True)
        doc = Document.objects.get()
        self.assertEqual(doc.category, "aircraft_reg")
        self.assertContains(r, 'class="viewer"')  # lands on detail page with inline PDF viewer
        f = self.client.get(doc.file.url)
        self.assertEqual(f.status_code, 200)
        self.assertEqual(f["Content-Type"], "application/pdf")
        self.assertEqual(f["X-Frame-Options"], "SAMEORIGIN")

    def test_profile_pdf(self):
        r = self.client.post(reverse("compliance:profile"), {"pdf": self.pdf(URSSAF)}, follow=True)
        self.assertEqual(r.status_code, 200)
        op = OperatorProfile.get()
        self.assertEqual((op.siret, op.legal_name), ("12345678900011", "Jean DUPONT"))


# Anonymised copy of an INPI Guichet unique "Synthèse de dépôt" (labels are printed twice, as in the real PDF)
GUICHET_CESSATION = """GUICHET UNIQUE DES ENTREPRISES
Synthèse de dépôtSynthèse de dépôt
Résumé de votre formalitéRésumé de votre formalité
Type de formalitéType de formalité : :  Cessation
Date de dépôtDate de dépôt : :  28/11/2024
N° identificationN° identification : :  123456789
Code APECode APE : :  5912Z
Numéro de liasseNuméro de liasse : :  J00100000001
NomNom : :  DUPONT
PrénomsPrénoms : :  Jean
MailMail : :  jean@example.org
Date de cessation totaleDate de cessation totale
d'activitéd'activité : :  26/09/2024
Date de naissanceDate de naissance : :  01/01/1980
Numéro de sécurité socialeNuméro de sécurité sociale  : :  180017500000000
Adresse de l'entrepriseAdresse de l'entreprise
AdresseAdresse : :
1 RUE DES DRONES
75000 PARIS FRANCE
SIRET de l'établissementSIRET de l'établissement : :  12345678900011
Nom commercial/ NomNom commercial/ Nom
d'exploitationd'exploitation : :  DRONEXEMPLE
Date de début de l'activitéDate de début de l'activité  : :  01/01/2024
Description détailléeDescription détaillée : :  Prise de vue drone
"""


class GuichetTests(TestCase):
    def test_parse_cessation(self):
        kind, d = extract.read(GUICHET_CESSATION)
        self.assertEqual(kind, "guichet")
        self.assertEqual((d["formality"], d["liasse"], d["siren"], d["siret"], d["naf"]),
                         ("Cessation", "J00100000001", "123456789", "12345678900011", "5912Z"))
        self.assertEqual((d["filed_on"], d["ceased_on"], d["activity_start"]),
                         (date(2024, 11, 28), date(2024, 9, 26), date(2024, 1, 1)))
        self.assertEqual((d["trade_name"], d["legal_name"]), ("DRONEXEMPLE", "Jean DUPONT"))
        self.assertEqual(d["address"], "1 RUE DES DRONES\n75000 PARIS FRANCE")
        self.assertNotIn("180017500000000", str(d))
        self.assertNotIn("1980", str(d))

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_import_cessation_sets_alert_not_profile(self):
        from core.alerts import collect_alerts

        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        pdf = SimpleUploadedFile("s.pdf", make_pdf(GUICHET_CESSATION), content_type="application/pdf")
        self.client.post(reverse("compliance:import"), {"pdfs": [pdf]})
        op = OperatorProfile.get()
        self.assertEqual(op.activity_end, date(2024, 9, 26))
        self.assertEqual(op.siret, "")  # a closure never fills the profile
        doc = Document.objects.get()
        self.assertEqual((doc.category, doc.reference, doc.issued_on), ("company", "J00100000001", date(2024, 11, 28)))
        self.assertIn("cessée le 26/09/2024", " ".join(a["message"] for a in collect_alerts()))
        creation = GUICHET_CESSATION.replace(": :  Cessation", ": :  Création").replace("01/01/2024", "01/03/2025")
        pdf = SimpleUploadedFile("c.pdf", make_pdf(creation.replace("J00100000001", "J00100000002")), content_type="application/pdf")
        self.client.post(reverse("compliance:import"), {"pdfs": [pdf]})
        op.refresh_from_db()
        self.assertIsNone(op.activity_end)
        self.assertEqual(op.siret, "12345678900011")
