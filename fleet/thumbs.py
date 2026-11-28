"""Uniform aircraft card pictures: every photo becomes a 16:10 image on a black background.

Studio shots on a plain light backdrop are keyed out (backdrop turned black, drone cropped and centred).
Scene photos fill the frame and fade into black at the edges. Results are cached in media storage.
"""
import hashlib
import io
import logging

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

log = logging.getLogger(__name__)

W, H = 800, 500
VERSION = "1"
LIGHT = 235  # a channel above this is "backdrop white"
KEY = (255, 0, 255)


def _border(im):
    w, h = im.size
    pts = [(x, y) for x in range(0, w, max(1, w // 40)) for y in (0, h - 1)]
    pts += [(x, y) for y in range(0, h, max(1, h // 40)) for x in (0, w - 1)]
    return pts


def _key_out_backdrop(im):
    """Mask of the subject when the photo has a plain light backdrop, else None."""
    pts = _border(im)
    if sum(1 for p in pts if min(im.getpixel(p)) > LIGHT) / len(pts) < 0.9:
        return None
    key = im.copy()
    for p in pts:
        px = key.getpixel(p)
        if px != KEY and min(px) > LIGHT:
            ImageDraw.floodfill(key, p, KEY, thresh=40)
    r, g, b = key.split()
    backdrop = ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0),
                                                       g.point(lambda v: 255 if v == 0 else 0)),
                                   b.point(lambda v: 255 if v == 255 else 0))
    # Shrink the subject mask a little to drop the light fringe, then soften the edge.
    return ImageChops.invert(backdrop).filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(1.5))


def render(fileobj):
    """Card picture as WebP bytes."""
    im = ImageOps.exif_transpose(Image.open(fileobj)).convert("RGB")
    im.thumbnail((2000, 2000))
    mask = _key_out_backdrop(im)
    if mask is not None:
        bbox = mask.point(lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, *im.size)
        im, mask = im.crop(bbox), mask.crop(bbox)
        scale = min(W * .86 / im.width, H * .82 / im.height)
    else:
        scale = max(W / im.width, H / im.height)
    size = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
    im = im.resize(size, Image.LANCZOS)
    out = Image.new("RGB", (W, H), "black")
    if mask is not None:
        out.paste(im, ((W - im.width) // 2, (H - im.height) // 2), mask.resize(size, Image.LANCZOS))
    else:
        out.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
        fade = Image.new("L", (W, H), 0)
        ImageDraw.Draw(fade).ellipse((W * .1, H * .08, W * .9, H * .92), fill=255)
        out = Image.composite(out, Image.new("RGB", (W, H), "black"), fade.filter(ImageFilter.GaussianBlur(90)))
    buf = io.BytesIO()
    out.save(buf, "WEBP", quality=85)
    return buf.getvalue()


def card_url(fieldfile):
    """URL of the cached card picture for an image field file; original URL if it cannot be processed."""
    if not fieldfile:
        return ""
    name = f"aircraft/cards/{hashlib.sha1(f'{fieldfile.name}:{VERSION}'.encode()).hexdigest()[:16]}.webp"
    try:
        if not default_storage.exists(name):
            with fieldfile.open("rb") as f:
                default_storage.save(name, ContentFile(render(f)))
        return default_storage.url(name)
    except Exception:  # unreadable or exotic image: show the original
        log.exception("card picture failed for %s", fieldfile.name)
        return fieldfile.url
