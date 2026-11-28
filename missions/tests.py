from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from compliance.models import Certificate, Document
from fleet import alphatango
from fleet.models import Aircraft
from missions.models import Mission, MissionTask, PreflightItem
from missions.rules import auto_checks, generate_tasks, working_days_before

CSV = (
    "Numéro d'enregistrement;Constructeur;Modèle;Numéro de série;Classe;Masse (g);Date d'enregistrement;"
    "Date de fin de validité;Statut;Signalement électronique\n"
    "UAS-FR-123456;DJI;Mavic 3 Pro;1581F5XXX;C2;963;12/03/2024;12/03/2029;Actif;Oui\n"
    "UAS-FR-654321;DJI;Avata 2;1581F6YYY;C1;0,377 kg;01/02/2025;01/02/2030;Actif;Non\n"
).encode("cp1252")


class AlphaTangoTests(TestCase):
    def test_mapping_and_values(self):
        res = alphatango.preview(CSV)
        m = res["mapping"]
        self.assertEqual(m["registration_number"], "Numéro d'enregistrement")
        self.assertEqual(m["serial_number"], "Numéro de série")
        self.assertEqual(m["alphatango_expires_on"], "Date de fin de validité")
        v = res["items"][1]["vals"]
        self.assertEqual(v["mtow_g"], 377)
        self.assertEqual(v["class_mark"], "C1")
        self.assertFalse(v["electronic_signal"])
        self.assertEqual(res["items"][0]["vals"]["alphatango_registered_on"], date(2024, 3, 12))

    def test_apply_creates_then_updates_by_serial(self):
        Aircraft.objects.create(name="Mon Mavic", serial_number="1581F5XXX")
        created, updated = alphatango.apply(CSV)
        self.assertEqual((created, updated), (1, 1))
        mav = Aircraft.objects.get(serial_number="1581F5XXX")
        self.assertEqual(mav.name, "Mon Mavic")  # user's name kept
        self.assertEqual(mav.registration_number, "UAS-FR-123456")
        self.assertEqual(mav.alphatango_data["Statut"], "Actif")
        self.assertEqual(alphatango.apply(CSV), (0, 2))  # idempotent

    def test_import_view_two_steps(self):
        u = User.objects.create_user("p", password="x" * 14)
        self.client.force_login(u)
        r = self.client.post(reverse("fleet:alphatango_import"), {"csv": SimpleUploadedFile("a.csv", CSV)})
        self.assertContains(r, "UAS-FR-654321")
        self.assertEqual(Aircraft.objects.count(), 0)
        r = self.client.post(reverse("fleet:alphatango_import"), {"confirm": "1", "create_missing": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Aircraft.objects.count(), 2)


class MissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("p", password="x" * 14)
        cls.ac = Aircraft.objects.create(name="Mavic", mtow_g=963, class_mark="C2", registration_number="UAS-FR-1")
        start = timezone.localdate() + timedelta(days=20)
        cls.m = Mission.objects.create(title="Clip", start_date=start, category="STS-01", populated_area=True,
                                       near_aerodrome=True, latitude=45.76, longitude=4.83)
        cls.m.aircraft.add(cls.ac)

    def setUp(self):
        self.client.force_login(self.user)

    def test_reference_and_rules(self):
        self.assertRegex(self.m.reference, r"^M\d{4}-001$")
        generate_tasks(self.m)
        codes = set(self.m.tasks.values_list("code", flat=True))
        self.assertTrue({"prefecture", "aerodrome", "sts_declaration", "landowner", "notam"} <= codes)
        pref = self.m.tasks.get(code="prefecture")
        self.assertEqual(pref.due_date, working_days_before(self.m.start_date, 5))
        # Situation change: rule no longer applies -> N/A, never deleted
        self.m.near_aerodrome = False
        self.m.save()
        generate_tasks(self.m)
        self.assertEqual(self.m.tasks.get(code="aerodrome").status, MissionTask.Status.NA)

    def test_auto_checks(self):
        msgs = " ".join(label for ok, label in auto_checks(self.m))
        self.assertIn("Aucune assurance", msgs)
        self.assertIn("C5", msgs)  # STS needs class C5/C6
        Document.objects.create(title="RC", category="insurance", expires_on=self.m.start_date + timedelta(days=1))
        Certificate.objects.create(kind="CATT")
        Certificate.objects.create(kind="STS-01")
        checks = auto_checks(self.m)
        self.assertTrue(checks[0][0])
        self.assertTrue(checks[1][0])

    def test_pages_and_htmx(self):
        for url in [reverse("missions:mission_list"), reverse("missions:mission_create"),
                    self.m.get_absolute_url(), reverse("missions:mission_print", args=[self.m.pk]),
                    reverse("missions:mission_edit", args=[self.m.pk]), reverse("compliance:profile"),
                    reverse("fleet:alphatango_import"), reverse("dashboard")]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        item = PreflightItem.objects.filter(mission=self.m).first()
        r = self.client.post(reverse("missions:preflight_toggle", args=[item.pk]), HTTP_HX_REQUEST="true")
        self.assertContains(r, "✓")
        task = self.m.tasks.get(code="prefecture")
        r = self.client.post(reverse("missions:task_update", args=[task.pk]),
                             {"status": "obtained", "reference": "PREF-42", "due_date": ""}, HTTP_HX_REQUEST="true")
        self.assertContains(r, "PREF-42")
        task.refresh_from_db()
        self.assertEqual(task.status, "obtained")

    def test_task_alert(self):
        from core.alerts import collect_alerts
        generate_tasks(self.m)
        self.m.tasks.filter(code="aerodrome").update(due_date=timezone.localdate() - timedelta(days=1))
        self.assertTrue(any("en retard" in a["message"] for a in collect_alerts()))
