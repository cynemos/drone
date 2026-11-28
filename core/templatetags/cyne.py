from datetime import date, datetime

from django import template
from django.db.models import Manager
from django.db.models.fields.files import FieldFile
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

# Minimal line icon set (24x24, stroke). Paths drawn for CYNEPROD, lucide-like style.
ICONS = {
    "dashboard": '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
    "drone": '<circle cx="5" cy="5" r="2.5"/><circle cx="19" cy="5" r="2.5"/><circle cx="5" cy="19" r="2.5"/><circle cx="19" cy="19" r="2.5"/><path d="M7 7l3 3M17 7l-3 3M7 17l3-3M17 17l-3-3"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/>',
    "map": '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>',
    "plane": '<path d="M2 16l8-3V6a2 2 0 1 1 4 0v7l8 3v2l-8-2v4l3 2v1l-5-1-5 1v-1l3-2v-4l-8 2z"/>',
    "log": '<path d="M4 4h12l4 4v12H4z"/><path d="M8 12h8M8 16h5M8 8h4"/>',
    "wrench": '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-.5-.5-2.5z"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "cpu": '<rect x="6" y="6" width="12" height="12" rx="1"/><rect x="9.5" y="9.5" width="5" height="5"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "chip": '<path d="M4 7h16v10H4z"/><path d="M8 7V4M12 7V4M16 7V4M8 20v-3M12 20v-3M16 20v-3"/>',
    "battery": '<rect x="2" y="7" width="17" height="10" rx="2"/><path d="M22 11v2"/><path d="M6 10v4M10 10v4"/>',
    "radio": '<rect x="4" y="8" width="16" height="13" rx="2"/><path d="M8 8 15 2"/><circle cx="9" cy="14" r="2"/><path d="M14 13h3M14 16h3"/>',
    "badge": '<circle cx="12" cy="9" r="6"/><path d="M8.5 13.5 7 22l5-3 5 3-1.5-8.5"/>',
    "file": '<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4M9 13h6M9 17h6"/>',
    "upload": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v4h16v-4"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "alert": '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.5"/>',
    "euro": '<path d="M17 6.5A7 7 0 1 0 17 17.5"/><path d="M4 10h9M4 14h9"/>',
    "chart": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "send": '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z"/>',
    "film": '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M7 4v16M17 4v16M2 9h5M2 15h5M17 9h5M17 15h5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "download": '<path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 20h16"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.5M3 12h.5M3 18h.5"/>',
    "logout": '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/>',
    "tower": '<path d="M12 22V9M8 22l4-13 4 13M9 15h6"/><path d="M7 6a7 7 0 0 1 10 0M4.5 3.5a10.5 10.5 0 0 1 15 0"/><circle cx="12" cy="9" r="1"/>',
    "menu": '<path d="M3 6h18M3 12h18M3 18h18"/>',
}


@register.simple_tag
def icon(name, size=18, cls=""):
    body = ICONS.get(name, ICONS["list"])
    return mark_safe(
        f'<svg class="ico {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>')


def file_link(f):
    name = f.name.rsplit("/", 1)[-1]
    kind = "PDF" if name.lower().endswith(".pdf") else name.rsplit(".", 1)[-1].upper()
    return format_html('<a class="filechip" href="{}" target="_blank" rel="noopener" hx-boost="false" title="{}">{} {}</a>',
                       f.url, name, mark_safe(icon("file", 14)), kind)


@register.filter
def cell(obj, attr):
    """Resolve a dotted attribute for list display, using choice labels and readable formats."""
    value = obj
    for part in attr.split("."):
        display = getattr(value, f"get_{part}_display", None)
        if display:
            value = display()
            break
        value = getattr(value, part, None)
        if isinstance(value, Manager):
            return ", ".join(str(o) for o in value.all()) or "—"
        if isinstance(value, FieldFile):
            return file_link(value) if value else "—"
        if callable(value):
            value = value()
        if value is None:
            return "—"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, datetime):
        return date_format(timezone.localtime(value), "d/m/Y H:i")
    if isinstance(value, date):
        return date_format(value, "d/m/Y")
    if value in ("", None):
        return "—"
    return value


@register.filter
def fileview(f):
    return file_link(f) if f else "—"


@register.filter
def is_pdf(f):
    return bool(f) and f.name.lower().endswith(".pdf")


@register.filter
def is_image(f):
    return bool(f) and f.name.lower().rsplit(".", 1)[-1] in ("png", "jpg", "jpeg", "webp", "gif")


@register.filter
def basename(f):
    return f.name.rsplit("/", 1)[-1] if f else ""


@register.filter
def minutes_hm(m):
    m = int(m or 0)
    return f"{m // 60} h {m % 60:02d}"


@register.filter
def pct(value, total):
    try:
        return max(0, min(100, int(float(value) * 100 / float(total))))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0


@register.filter
def fmtval(value):
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, datetime):
        return date_format(timezone.localtime(value), "d/m/Y H:i")
    if isinstance(value, date):
        return date_format(value, "d/m/Y")
    return value if value not in ("", None) else "—"


@register.filter
def massshort(ac):
    """Short mass for cards: '963 g', or '< 800 g' from an AlphaTango range like '0 < M < 800 g'."""
    if ac.mtow_g:
        return f"{ac.mtow_g} g"
    if ac.mass_range and "<" in ac.mass_range:
        return "< " + ac.mass_range.rsplit("<", 1)[-1].strip()
    return ac.mass_range or "—"
