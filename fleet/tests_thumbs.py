import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image, ImageDraw

from .models import Aircraft, AircraftPhoto
from .thumbs import H, W, render


def _png(bg, size=(600, 400)):
    im = Image.new("RGB", size, bg)
    ImageDraw.Draw(im).rectangle((200, 150, 400, 250), fill=(200, 30, 30))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


@override_settings(MEDIA_ROOT=tempfile.mkdtemp())
class CardPictureTests(TestCase):
    def test_white_backdrop_becomes_black_and_centred(self):
        out = Image.open(io.BytesIO(render(io.BytesIO(_png("white"))))).convert("RGB")
        self.assertEqual(out.size, (W, H))
        self.assertTrue(all(max(out.getpixel(p)) < 20 for p in [(0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1)]))
        r, g, b = out.getpixel((W // 2, H // 2))
        self.assertGreater(r, 150)

    def test_scene_photo_fades_to_black_and_is_cached(self):
        out = Image.open(io.BytesIO(render(io.BytesIO(_png((120, 160, 90)))))).convert("RGB")
        self.assertLess(max(out.getpixel((0, 0))), 20)
        ac = Aircraft.objects.create(name="Test")
        AircraftPhoto.objects.create(aircraft=ac, image=SimpleUploadedFile("a.png", _png((120, 160, 90))), is_cover=True)
        url = ac.card_url()
        self.assertIn("aircraft/cards/", url)
        self.assertEqual(ac.card_url(), url)
