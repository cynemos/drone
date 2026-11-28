import tempfile
from datetime import date, timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from compliance.models import Certificate
from fleet.models import Aircraft
from missions.models import Mission

from . import logs
from .models import Flight, Occurrence

AIRDATA = """time(millisecond),datetime(utc),latitude,longitude,height_above_takeoff(feet),speed(mph)
0,2026-05-01 08:00:00,43.6000,3.8800,0,0
60000,2026-05-01 08:01:00,43.6010,3.8800,164,10
480000,2026-05-01 08:08:00,43.6000,3.8800,10,0
"""
PHANTOMHELP = """CUSTOM.date [local],CUSTOM.updateTime [local],OSD.flyTime [s],OSD.latitude,OSD.longitude,OSD.height [m]
5/2/2026,10:00:00.1,0,43.6,3.88,0
5/2/2026,10:05:00.1,300,43.602,3.88,95.5
"""
EDGETX = """Date,Time,1RSS(dB),RQly(%),GPS,Alt(m),TxBat(V)
2026-05-03,14:00:00.000,-60,100,43.600000 3.880000,10,7.9
2026-05-03,14:04:30.000,-70,98,43.600900 3.880000,60,7.8
"""
BBL_HEADER_ONLY = b"H Product:Blackbox flight data recorder\nH Log start datetime:2026-05-04T09:10:11.000+00:00\n"
BLACKBOX = """loopIteration,time (us),axisP[0]
0,1000000,1
1,181000000,2
"""


class LogParseTests(TestCase):
    def test_formats(self):
        r = logs.parse_csv(AIRDATA)
        self.assertEqual((r["duration_min"], r["max_height_m"], r["source"]), (8, 50, "AirData / Litchi"))
        self.assertAlmostEqual(r["max_distance_m"], 111, delta=2)
        self.assertEqual(r["start"].year, 2026)
        r = logs.parse_csv(PHANTOMHELP)
        self.assertEqual((r["duration_min"], r["max_height_m"]), (5, 96))
        r = logs.parse_csv(EDGETX)
        self.assertEqual((r["duration_min"], r["max_height_m"], r["source"]), (4, 50, "EdgeTX / OpenTX"))
        self.assertEqual(logs.parse_csv(BLACKBOX)["duration_min"], 3)
        r, _ = logs.parse("x.bbl", b"H Product:Blackbox flight data recorder\nH Log start datetime:2026-05-04T09:10:11.000+00:00\n")
        self.assertIsNone(r["duration_min"])
        with self.assertRaises(logs.LogError):
            logs.parse("DJIFlightRecord_2026.txt", b"\x00\x01binary")
        with self.assertRaises(logs.LogError):
            logs.parse_csv("a,b\n1,2\n")


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class FieldOpsTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        self.ac = Aircraft.objects.create(name="Avata", kind="fpv_rtf", max_wind_kmh=30)

    def test_log_import_dedupe_and_default_duration(self):
        files = [SimpleUploadedFile("a.csv", AIRDATA.encode()), SimpleUploadedFile("b.bbl", BBL_HEADER_ONLY)]
        r = self.client.post(reverse("ops:log_import"), {"logs": files, "aircraft": self.ac.pk, "category": "A3", "purpose": "training"})
        self.assertContains(r, "durée absente")
        self.assertEqual(Flight.objects.count(), 1)
        f = Flight.objects.get()
        self.assertEqual((f.duration_min, f.max_height_m), (8, 50))
        self.assertTrue(f.log_file)
        self.client.post(reverse("ops:log_import"), {"logs": [SimpleUploadedFile("a2.csv", AIRDATA.encode()),
                                                              SimpleUploadedFile("b.bbl", BBL_HEADER_ONLY)],
                                                     "aircraft": self.ac.pk, "category": "A3", "purpose": "training",
                                                     "default_minutes": 6})
        self.assertEqual(Flight.objects.count(), 2)  # AirData file deduplicated, .bbl created with 6 min

    def test_recency_and_occurrence(self):
        from core.alerts import collect_alerts

        Certificate.objects.create(kind="A2", expires_on=date(2030, 1, 1))
        Flight.objects.create(aircraft=self.ac, duration_min=5, location="x", category="A3",
                              date=timezone.now() - timedelta(days=200))
        msgs = " ".join(a["message"] for a in collect_alerts())
        self.assertIn("Aucun vol Ouverte A2 depuis 90 jours", msgs)
        self.assertContains(self.client.get(reverse("ops:recency")), "Ouverte A2")
        occ = Occurrence.objects.create(aircraft=self.ac, kind="nearmiss", description="ULM à 50 m", ground_aircraft=True)
        self.assertTrue(occ.mandatory)
        self.ac.refresh_from_db()
        self.assertEqual(self.ac.status, "grounded")
        self.assertIn("déclaration obligatoire", " ".join(a["message"] for a in collect_alerts()))
        occ.reported = True
        occ.save()
        self.assertNotIn("déclaration obligatoire", " ".join(a["message"] for a in collect_alerts()))
        self.assertFalse(Occurrence(aircraft=self.ac, kind="crash", severity="minor", description="x").mandatory)
        self.assertEqual(self.client.get(reverse("ops:occurrence_list")).status_code, 200)

    def test_flight_incident_offers_report(self):
        r = self.client.post(reverse("ops:flight_create"), {
            "date": "2026-11-28T10:00", "aircraft": self.ac.pk, "duration_min": 4, "location": "Spot", "category": "A3",
            "purpose": "training", "incident": "on"}, follow=True)
        self.assertContains(r, "rédiger le compte rendu")

    def test_weather_and_offline(self):
        m = Mission.objects.create(title="Vignes", start_date=timezone.localdate() + timedelta(days=2),
                                   latitude=43.6, longitude=3.88)
        m.aircraft.add(self.ac)
        day = m.start_date.isoformat()
        fake = {"hourly": {"time": [f"{day}T{h:02d}:00" for h in range(24)],
                           "temperature_2m": [15] * 24, "precipitation_probability": [0] * 24, "precipitation": [0] * 24,
                           "wind_speed_10m": [10] * 12 + [28] * 12, "wind_gusts_10m": [15] * 12 + [45] * 12,
                           "wind_direction_10m": [270] * 24, "visibility": [20000] * 24, "cloud_cover": [10] * 24},
                "daily": {"sunrise": [f"{day}T07:30"], "sunset": [f"{day}T17:30"]}}
        with mock.patch("missions.weather.fetch", return_value=fake):
            r = self.client.get(reverse("missions:mission_weather", args=[m.pk]))
        self.assertContains(r, "rafales")
        self.assertContains(r, "limite vent 30 km/h")
        far = Mission.objects.create(title="Loin", start_date=timezone.localdate() + timedelta(days=40), latitude=43.6, longitude=3.88)
        self.assertContains(self.client.get(reverse("missions:mission_weather", args=[far.pk])), "Prévision disponible")
        page = self.client.get(m.get_absolute_url() if hasattr(m, "get_absolute_url") else reverse("missions:mission_detail", args=[m.pk]))
        self.assertContains(page, "data-offline")
        self.assertContains(page, "Préparer hors ligne")
        self.client.logout()
        sw = self.client.get("/sw.js")
        self.assertEqual((sw.status_code, sw["Content-Type"]), (200, "application/javascript"))
        self.assertContains(sw, "cyneprod-" + settings.APP_VERSION)
        self.assertNotContains(sw, "__APP_VERSION__")
