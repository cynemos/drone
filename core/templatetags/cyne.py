from datetime import date, datetime

from django import template
from django.db.models import Manager
from django.utils import timezone
from django.utils.formats import date_format

register = template.Library()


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
def minutes_hm(m):
    m = int(m or 0)
    return f"{m // 60} h {m % 60:02d}"
