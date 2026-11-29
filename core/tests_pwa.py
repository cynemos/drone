import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from PIL import Image

STATIC = Path(settings.BASE_DIR) / "static"


class InstallableAppTests(TestCase):
    def test_manifest_icons_and_head_tags(self):
        m = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual((m["display"], m["start_url"], m["scope"]), ("standalone", "/", "/"))
        sizes = {(i["sizes"], i["purpose"]) for i in m["icons"]}
        for need in [("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")]:
            self.assertIn(need, sizes)
        for icon in m["icons"]:
            im = Image.open(STATIC / icon["src"].removeprefix("/static/"))
            self.assertEqual(f"{im.width}x{im.height}", icon["sizes"])
        self.assertEqual(Image.open(STATIC / "icons/apple-touch-icon.png").size, (180, 180))
        page = self.client.get("/connexion/")
        for tag in ("manifest.webmanifest", "apple-touch-icon", "apple-mobile-web-app-capable"):
            self.assertContains(page, tag)
        self.client.force_login(User.objects.create_user("p", password="x" * 14))
        self.assertContains(self.client.get("/"), "install-app")
