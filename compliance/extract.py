"""Read an AlphaTango PDF (extrait d'enregistrement aéronef / exploitant) and pull out its fields.

The PDF layout is not documented, so fields are found by their French labels in the extracted text,
with fallbacks on value patterns (UAS-FR-…, FRA…, dates). Only text PDFs are supported (no OCR).
"""

import re
from datetime import date, datetime

from django.utils import timezone

from fleet.alphatango import parse_class, parse_mass_g
from fleet.models import Aircraft

REG_RE = re.compile(r"\bUAS-?FR-?[0-9A-Z]{3,}\b", re.I)
OPERATOR_RE = re.compile(r"\bFRA[0-9a-z]{8,}\b", re.I)
DATE_RE = r"(\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})"
SEP = r"\s*(?::|\n)?\s*"


def extract_text(file):
    from pypdf import PdfReader

    try:
        file.seek(0)
        reader = PdfReader(file)
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:5])
    except Exception:
        return ""
    finally:
        try:
            file.seek(0)
        except Exception:
            pass
    return text


def _date(s):
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _field(text, labels, value=r"([^\n]{1,80})"):
    for lab in labels:
        m = re.search(lab + SEP + value, text, re.I)
        if m:
            v = m.group(1).strip(" :.-\t")
            if v:
                return v
    return ""


def _date_after(text, labels):
    v = _field(text, labels, value=r"(?:[^\n\d]{0,30})?" + DATE_RE)
    return _date(v) if v else None


def parse_alphatango(text):
    """Return a dict of what could be read; empty dict if the text is not an AlphaTango document."""
    if not text or not (REG_RE.search(text) or OPERATOR_RE.search(text) or "alphatango" in text.lower()):
        return {}
    d = {}
    reg = REG_RE.search(text)
    if reg:
        d["registration_number"] = reg.group(0).upper()
    op = OPERATOR_RE.search(text)
    if op:
        d["operator_number"] = op.group(0).upper()
    d["manufacturer"] = _field(text, [r"constructeur", r"fabricant", r"marque"])
    d["model"] = _field(text, [r"mod[eè]le(?! de)", r"d[ée]signation", r"type d'a[ée]ronef"])
    d["serial_number"] = _field(text, [r"num[ée]ro de s[ée]rie", r"n°\s*de\s*s[ée]rie", r"s[ée]rie"], r"([A-Z0-9-]{4,40})")
    cls = _field(text, [r"classe"])
    d["class_mark"] = parse_class(cls) if cls else ""
    mass = _field(text, [r"masse[^\n:]{0,30}", r"poids"])
    d["mtow_g"] = parse_mass_g(mass) if mass else None
    d["registered_on"] = _date_after(text, [r"date d'enregistrement", r"enregistr[ée]+ le", r"date de cr[ée]ation",
                                            r"date de d[ée]claration", r"d[ée]livr[ée]+ le", r"date"])
    d["expires_on"] = _date_after(text, [r"date de fin de validit[ée]", r"valable jusqu'au", r"valide jusqu'au",
                                         r"fin de validit[ée]", r"date d'expiration", r"expire le", r"[ée]ch[ée]ance"])
    if not d["registered_on"]:
        dates = [x for x in (_date(s) for s in re.findall(DATE_RE, text)) if x]
        if dates:
            d["registered_on"] = min(dates)
            if not d["expires_on"] and len(dates) > 1 and max(dates) > date.today():
                d["expires_on"] = max(dates)
    d["kind"] = "aircraft" if reg else "operator"
    return {k: v for k, v in d.items() if v not in ("", None)}


def apply_to_document(doc, data):
    """Fill empty document fields and link / update the matching aircraft. Returns a list of messages."""
    from .models import Document

    msgs, changed = [], []
    if not data:
        return msgs
    is_aircraft = data.get("kind") == "aircraft"
    if doc.category in ("", Document.Category.OTHER):
        doc.category = Document.Category.AIRCRAFT_REG if is_aircraft else Document.Category.OPERATOR
        changed.append("category")
    ref = data.get("registration_number") or data.get("operator_number")
    if ref and not doc.reference:
        doc.reference = ref
        changed.append("reference")
    label = " ".join(x for x in [data.get("manufacturer"), data.get("model")] if x)
    if not doc.title or doc.title.lower().endswith(".pdf"):
        doc.title = (f"Enregistrement AlphaTango {label} {ref or ''}" if is_aircraft
                     else f"Enregistrement exploitant UAS {ref or ''}").strip()[:200]
        changed.append("title")
    if data.get("registered_on") and not doc.issued_on:
        doc.issued_on = data["registered_on"]
        changed.append("issued_on")
    if data.get("expires_on") and not doc.expires_on:
        doc.expires_on = data["expires_on"]
        changed.append("expires_on")
    doc.extracted = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in data.items()}
    doc.save()
    if changed:
        msgs.append("Lu dans le PDF : " + ", ".join(
            f"{k} = {getattr(doc, k)}" for k in changed if k not in ("title", "category")) + ".")

    if is_aircraft:
        ac = None
        if data.get("registration_number"):
            ac = Aircraft.objects.filter(registration_number__iexact=data["registration_number"]).first()
        if not ac and data.get("serial_number"):
            ac = Aircraft.objects.filter(serial_number__iexact=data["serial_number"]).first()
        created = False
        if not ac and data.get("registration_number"):
            kind = Aircraft.Kind.DJI if "dji" in (data.get("manufacturer") or "").lower() else Aircraft.Kind.OTHER
            ac = Aircraft.objects.create(name=(label or data["registration_number"])[:100], kind=kind)
            created = True
        if ac:
            updates = {
                "registration_number": data.get("registration_number"), "manufacturer": data.get("manufacturer"),
                "model": data.get("model"), "serial_number": data.get("serial_number"),
                "class_mark": data.get("class_mark"), "mtow_g": data.get("mtow_g"),
                "alphatango_registered_on": data.get("registered_on"), "alphatango_expires_on": data.get("expires_on"),
            }
            filled = [k for k, v in updates.items() if v and not getattr(ac, k)]
            for k in filled:
                setattr(ac, k, updates[k])
            if filled:
                ac.alphatango_synced_at = timezone.now()
                ac.save()
            doc.aircraft.add(ac)
            msgs.append(f"Aéronef « {ac} » {'créé' if created else 'lié'}"
                        + (f", complété : {', '.join(filled)}." if filled else "."))
    return msgs
