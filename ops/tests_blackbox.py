import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from fleet.models import Aircraft

from . import logs
from .models import Flight


def _vb(v):
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)


def session(seconds, date="0000-01-01T00:00:00.000+00:00", step=0.5):
    """Minimal raw Betaflight log: header + I frames (loopIteration, time µs, one signed field) + P filler."""
    head = (b"H Product:Blackbox flight data recorder by Nicholas Sherlock\n"
            b"H Field I name:loopIteration,time,axisP[0]\nH Field I encoding:1,1,0\n"
            b"H Firmware revision:Betaflight 4.2.4 (fbcaf8c50) STM32F7X2\n"
            b"H Log start datetime:" + date.encode() + b"\nH I interval:32\n")
    body = bytearray()
    t, it = 1_000_000, 0
    while t <= 1_000_000 + seconds * 1e6:
        body += b"I" + _vb(it) + _vb(int(t)) + _vb(7) + b"P\x02\x04\x49\x01"  # P payload holds a stray 'I'
        it += 32
        t += step * 1e6
    return head + bytes(body) + b"E\xffEnd of log\x00"


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class BlackboxTests(TestCase):
    def test_sessions_and_duration(self):
        data = session(3) + session(125) + session(64)
        entries = logs.parse_all("btfl_all.bbl", data)
        self.assertEqual(len(entries), 3)
        self.assertIsNone(entries[0][0])  # 3 s bench arm skipped
        self.assertEqual(entries[1][0]["seconds"], 125)
        self.assertEqual((entries[1][0]["duration_min"], entries[2][0]["duration_min"]), (2, 1))
        self.assertIsNone(entries[1][0]["start"])
        self.assertIn("Betaflight 4.2.4", entries[1][0]["source"])
        dated = logs.parse_all("LOG00001.TXT", session(60, "2026-06-01T10:00:00.000+00:00"))[0][0]
        self.assertEqual((dated["start"].year, dated["seconds"]), (2026, 60))

    def test_import_needs_date_then_dedupes_sessions(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        ac = Aircraft.objects.create(name="Nazgul", kind="fpv_rtf")
        form = {"aircraft": ac.pk, "category": "A3", "purpose": "training"}
        data = session(2) + session(125) + session(64)
        r = self.client.post(reverse("ops:log_import"), {**form, "logs": [SimpleUploadedFile("btfl_all.bbl", data)]})
        self.assertContains(r, "date des vols si absente")
        self.assertEqual(Flight.objects.count(), 0)
        r = self.client.post(reverse("ops:log_import"), {**form, "log_date": "2026-06-01",
                                                         "logs": [SimpleUploadedFile("btfl_all.bbl", data)]})
        self.assertContains(r, "armement au banc")
        flights = list(Flight.objects.order_by("date"))
        self.assertEqual([f.duration_min for f in flights], [2, 1])
        self.assertEqual((timezone.localtime(flights[0].date).hour, flights[1].date.minute), (12, 3))
        self.assertTrue(flights[0].log_file.name.endswith(".bbl"))
        self.client.post(reverse("ops:log_import"), {**form, "log_date": "2026-06-01",
                                                     "logs": [SimpleUploadedFile("btfl_002.bbl", session(125))]})
        self.assertEqual(Flight.objects.count(), 2)  # same session in another file: not imported twice


def _svb(v):
    return _vb((v << 1) ^ (v >> 31))


def gps_session(seconds=60):
    """Raw log with home (H) and GPS (G) frames: flies 0.001° north (~111 m) while climbing to 40 m."""
    head = (b"H Product:Blackbox flight data recorder by Nicholas Sherlock\n"
            b"H Field I name:loopIteration,time\nH Field I encoding:1,1\nH I interval:1\n"
            b"H Field H name:GPS_home[0],GPS_home[1]\nH Field H encoding:0,0\n"
            b"H Field G name:time,GPS_numSat,GPS_coord[0],GPS_coord[1],GPS_altitude,GPS_speed,GPS_ground_course\n"
            b"H Field G encoding:1,1,0,0,1,1,1\n")
    home_lat, home_lon = 450_000_000, 15_000_000
    body = bytearray(b"H" + _svb(home_lat) + _svb(home_lon))
    for k in range(seconds + 1):
        body += b"I" + _vb(k) + _vb(1_000_000 + k * 1_000_000)
        body += b"G" + _vb(0) + _vb(9) + _svb(10_000 * k // seconds) + _svb(0) + _vb(500 + 400 * k // seconds) + _vb(1000) + _vb(0)
    return head + bytes(body) + b"E\xff"


class BlackboxGpsTests(TestCase):
    def test_track_from_gps_frames(self):
        r = logs.parse_all("btfl_001.bbl", gps_session())[0][0]
        self.assertEqual((r["latitude"], r["longitude"]), (45.0, 1.5))
        self.assertAlmostEqual(r["max_distance_m"], 111, delta=2)
        self.assertAlmostEqual(r["max_height_m"], 38, delta=3)
        self.assertEqual(r["max_speed_kmh"], 36)
        self.assertEqual(len(r["track"][0]), 4)
        self.assertGreater(len(r["track"]), 50)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp())
    def test_track_stored_and_mapped(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        ac = Aircraft.objects.create(name="Croco", kind="fpv_rtf")
        self.client.post(reverse("ops:log_import"), {"aircraft": ac.pk, "category": "A3", "purpose": "training",
                                                     "log_date": "2026-06-01",
                                                     "logs": [SimpleUploadedFile("btfl_001.bbl", gps_session())]})
        f = Flight.objects.get()
        self.assertEqual((f.max_speed_kmh, f.latitude), (36, 45.0))
        page = self.client.get(reverse("ops:flight_edit", args=[f.pk]))
        self.assertContains(page, "trackmap")
        self.assertContains(page, 'id="track-data"')
