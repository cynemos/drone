"""Import of the AlphaTango "Mes aéronefs" CSV export.

AlphaTango (DGAC) has no public API. The portal lets the operator export the list of registered
aircraft as CSV. Column names are not documented and may change, so columns are recognised by
keywords and every column is kept verbatim in Aircraft.alphatango_data.
"""

import csv
import io
import re
import unicodedata
from datetime import datetime

from django.utils import timezone

from .models import Aircraft

REG_RE = re.compile(r"UAS-?FR-?[0-9A-Z]+", re.I)

# field -> list of keyword groups; a header matches if it contains every keyword of one group
FIELD_RULES = {
    "registration_number": [["numero", "enregistrement"], ["immatriculation"], ["uas", "fr"], ["n", "enregistrement"]],
    "serial_number": [["serie"], ["serial"]],
    "mass_range": [["plage", "masse"]],
    "manufacturer": [["constructeur"], ["fabricant"], ["marque"]],
    "model": [["modele"], ["model"]],
    "mtow_g": [["masse", "max"], ["mtow"], ["masse"], ["poids"]],
    "class_mark": [["classe"]],
    "alphatango_registered_on": [["date", "enregistrement"], ["date", "creation"], ["date", "declaration"]],
    "alphatango_expires_on": [["validite"], ["expiration"], ["date", "fin"], ["echeance"]],
    "alphatango_status": [["statut"], ["etat"]],
    "remote_id": [["identifiant", "signalement"], ["numero", "signalement"]],
    "electronic_signal": [["dispositif", "signalement"], ["signalement"], ["remote", "id"]],
    "aircraft_type": [["type"], ["categorie"]],
}


def _norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def detect_mapping(headers):
    mapping = {}
    for field, groups in FIELD_RULES.items():
        for h in headers:
            words = set(_norm(h).split())
            nh = _norm(h)
            if any(all(k in words or (len(k) > 3 and k in nh) for k in g) for g in groups):
                if h not in mapping.values():
                    mapping[field] = h
                    break
    return mapping


def parse_date(v):
    v = (v or "").strip()[:10]  # drop any time part
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None


def parse_mass_g(v):
    raw = (v or "").lower().replace(" ", "").replace(" ", "")
    m = re.search(r"(\d+(?:[.,]\d+)?)", raw)
    if not m:
        return None
    num = float(m.group(1).replace(",", "."))
    if "kg" in raw or num < 30:  # "0,963 kg" or "0.963"
        num *= 1000
    return int(round(num))


def parse_class(v):
    m = re.search(r"\bC\s?([0-6])\b", (v or "").upper())
    if m:
        return f"C{m.group(1)}"
    n = _norm(v)
    if "privee" in n or "prive" in n:
        return Aircraft.ClassMark.PRIVATE
    if "sans" in n or "legacy" in n or "aucun" in n:
        return Aircraft.ClassMark.LEGACY
    return ""


def parse_bool(v):
    n = _norm(v)
    return n in ("oui", "yes", "true", "1", "o", "x") or n.startswith("oui") or "conforme" in n


def read_csv(raw: bytes):
    text = _decode(raw)
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items() if k} for r in reader]
    rows = [r for r in rows if any(r.values())]
    return reader.fieldnames or [], rows


def row_values(row, mapping):
    """Convert one CSV row into Aircraft field values."""
    get = lambda f: row.get(mapping.get(f, ""), "")  # noqa: E731
    reg = get("registration_number")
    if not reg:  # fall back to any cell that looks like UAS-FR-xxxx
        for v in row.values():
            if REG_RE.search(v or ""):
                reg = REG_RE.search(v).group(0)
                break
    vals = {
        "registration_number": reg.upper(),
        "serial_number": get("serial_number"),
        "manufacturer": get("manufacturer"),
        "model": get("model"),
        "mtow_g": parse_mass_g(get("mtow_g")) if "<" not in get("mtow_g") else None,
        "mass_range": get("mass_range") or (get("mtow_g") if "<" in get("mtow_g") else ""),
        "aircraft_type": get("aircraft_type")[:50],
        "class_mark": parse_class(get("class_mark")),
        "alphatango_registered_on": parse_date(get("alphatango_registered_on")),
        "alphatango_expires_on": parse_date(get("alphatango_expires_on")),
        "alphatango_status": get("alphatango_status")[:100],
        "remote_id": get("remote_id"),
    }
    if mapping.get("electronic_signal"):
        vals["electronic_signal"] = parse_bool(get("electronic_signal"))
    if vals.get("remote_id"):
        vals["electronic_signal"] = True
    return {k: v for k, v in vals.items() if v not in ("", None)}


def find_match(vals):
    if vals.get("registration_number"):
        ac = Aircraft.objects.filter(registration_number__iexact=vals["registration_number"]).first()
        if ac:
            return ac
    if vals.get("serial_number"):
        return Aircraft.objects.filter(serial_number__iexact=vals["serial_number"]).first()
    return None


def preview(raw: bytes):
    headers, rows = read_csv(raw)
    mapping = detect_mapping(headers)
    items = []
    for row in rows:
        vals = row_values(row, mapping)
        ac = find_match(vals)
        changes = {}
        if ac:
            for k, v in vals.items():
                if getattr(ac, k) != v:
                    changes[k] = (getattr(ac, k), v)
        items.append({"row": row, "vals": vals, "aircraft": ac, "changes": changes,
                      "action": "update" if ac else "create"})
    return {"headers": headers, "mapping": mapping, "items": items}


def apply(raw: bytes, create_missing=True):
    result = preview(raw)
    created = updated = 0
    now = timezone.now()
    for it in result["items"]:
        vals = it["vals"]
        ac = it["aircraft"]
        if not ac:
            if not create_missing or not (vals.get("registration_number") or vals.get("serial_number")):
                continue
            name = " ".join(x for x in [vals.get("manufacturer"), vals.get("model")] if x) or vals.get("registration_number")
            from compliance.extract import guess_kind
            ac = Aircraft(name=name[:100], kind=guess_kind(vals.get("manufacturer"), vals.get("model")))
            created += 1
        else:
            updated += 1
        for k, v in vals.items():
            setattr(ac, k, v)
        ac.alphatango_data = it["row"]
        ac.alphatango_synced_at = now
        ac.save()
    return created, updated
