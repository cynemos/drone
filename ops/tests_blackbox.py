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
