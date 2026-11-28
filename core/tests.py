from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from compliance.models import Certificate
from core.alerts import collect_alerts
from fleet.models import Aircraft, Battery, Component, FirmwareRecord
from ops.models import Flight, MaintenancePlan, MaintenanceRecord


class SmokeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("pilot", password="x" * 14)
        cls.ac = Aircraft.objects.create(name="Mavic 3 Pro", kind="dji", mtow_g=958, initial_flight_minutes=120)
        cls.quad = Aircraft.objects.create(name='Quad 5"', kind="fpv_diy", mtow_g=650)
        Component.objects.create(aircraft=cls.quad, category="fc", reference="F405 V4", price=50)
        FirmwareRecord.objects.create(aircraft=cls.quad, target="betaflight", version="4.4.3", date=date(2025, 1, 1),
                                      config_dump="set a = 1\nset b = 2")
        cls.fw = FirmwareRecord.objects.create(aircraft=cls.quad, target="betaflight", version="4.5.1",
                                               date=date(2026, 3, 1), config_dump="set a = 1\nset b = 3")
        cls.bat = Battery.objects.create(label="6S-01", cells=6, initial_cycles=199)
        f = Flight.objects.create(aircraft=cls.ac, duration_min=30, location="Lyon")
        f.batteries.add(cls.bat)
        Certificate.objects.create(kind="A2", expires_on=timezone.localdate() + timedelta(days=10))
        cls.plan = MaintenancePlan.objects.create(aircraft=cls.ac, title="Contrôle hélices", interval_hours=0.4)

    def setUp(self):
        self.client.force_login(self.user)

    def test_login_required(self):
        self.client.logout()
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse("healthz")).status_code, 200)

    def test_all_pages_render(self):
        names = ["fleet:aircraft", "fleet:component", "fleet:firmware", "fleet:battery", "fleet:equipment",
                 "ops:flight", "ops:plan", "ops:maintenance", "compliance:certificate", "compliance:document"]
        for n in names:
            for suffix in ("list", "create"):
                r = self.client.get(reverse(f"{n}_{suffix}"))
                self.assertEqual(r.status_code, 200, f"{n}_{suffix}")
        for url in [reverse("dashboard"), reverse("alerts"), self.ac.get_absolute_url(),
                    reverse("fleet:firmware_detail", args=[self.fw.pk]),
                    reverse("fleet:aircraft_edit", args=[self.ac.pk]),
                    reverse("fleet:aircraft_list") + "?q=mavic&kind=dji"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_counters_and_maintenance(self):
        self.assertEqual(self.ac.total_flight_minutes, 150)
        self.assertEqual(self.bat.cycles, 200)
        st = self.plan.status()
        self.assertTrue(st["overdue"])  # 0.5 h flown since tracking began vs 0.4 h interval
        MaintenanceRecord.objects.create(aircraft=self.ac, plan=self.plan, description="ok")
        self.assertFalse(self.plan.status()["overdue"])
        self.assertEqual(self.plan.status()["ratio"], 0)

    def test_firmware_diff(self):
        r = self.client.get(reverse("fleet:firmware_detail", args=[self.fw.pk]))
        self.assertContains(r, "+set b = 3")
        self.assertContains(r, "-set b = 2")

    def test_alerts(self):
        msgs = " ".join(a["message"] for a in collect_alerts())
        self.assertIn("expire dans 10 j", msgs)
        self.assertIn("sans n° d'enregistrement", msgs)
        self.assertIn("200 cycles", msgs)
        self.assertIn("Contrôle hélices", msgs)

    def test_create_flight_via_form(self):
        r = self.client.post(reverse("ops:flight_create"), {
            "date": "2026-11-28T10:00", "aircraft": self.quad.pk, "batteries": [self.bat.pk], "duration_min": 4,
            "location": "Spot", "category": "A3", "purpose": "training",
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.quad.flights.count(), 1)

    def test_delete_protected(self):
        r = self.client.post(reverse("fleet:aircraft_delete", args=[self.ac.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Aircraft.objects.filter(pk=self.ac.pk).exists())


class PhotoTests(TestCase):
    def test_upload_cover_delete(self):
        import io
        import tempfile

        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image

        def img(name):
            buf = io.BytesIO()
            Image.new("RGB", (40, 30), "teal").save(buf, "JPEG")
            return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")

        with override_settings(MEDIA_ROOT=tempfile.mkdtemp()):
            self.client.force_login(User.objects.create_user("p", password="x" * 14))
            ac = Aircraft.objects.create(name="Quad")
            r = self.client.post(reverse("fleet:photo_upload", args=[ac.pk]), {"photos": [img("a.jpg"), img("b.jpg")]})
            self.assertEqual(r.status_code, 302)
            self.assertEqual(ac.photos.count(), 2)
            first, second = ac.photos.order_by("pk")
            self.assertTrue(first.is_cover)
            self.client.post(reverse("fleet:photo_action", args=[second.pk]), {"action": "cover"})
            self.assertEqual(ac.photos.get(is_cover=True), second)
            self.assertEqual(ac.cover, second.image)
            self.assertContains(self.client.get(reverse("fleet:aircraft_list")), second.image.url)
            self.client.post(reverse("fleet:photo_action", args=[first.pk]), {"action": "delete"})
            self.assertEqual(ac.photos.count(), 1)
