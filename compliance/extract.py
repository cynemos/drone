"""Read French drone-operation PDFs and turn them into CYNEPROD records.

Recognised documents (tested against real 2026 DGAC / URSSAF exports):
- AlphaTango "Extrait du registre des aéronefs civils circulant sans personne à bord"
- AlphaTango "Relevé de situation d'exploitant d'UAS" (n° FRA…, validity, STS declarations)
- DGAC "Attestation de réussite à l'examen en ligne … A1 et A3" (FRA-RP-…)
- DGAC "Formation des télépilotes … à des fins de loisir" (attestation de suivi de formation)
- Other pilot titles (A2, CATT, STS practical) by keywords
- URSSAF auto-entrepreneur "Mes informations personnelles" (SIRET, NAF, address)

DGAC PDFs are bilingual: each French label is followed by its English translation, sometimes
glued to the value. normalize() removes those English labels before reading "label : value".
Sensitive data (social security number, birth date/place) is never returned.
"""

import re
import unicodedata
from datetime import date, datetime

from django.utils import timezone

from fleet.models import Aircraft

REG_RE = re.compile(r"\bUAS-?FR-?\d{3,}\b", re.I)
OPERATOR_RE = re.compile(r"\bFRA[0-9a-z]{13}(?![0-9a-z])")  # EU operator n°: FRA + 13 chars (case kept)
PILOT_RE = re.compile(r"\bFRA-?RP-?\d{6,}\b", re.I)
DATE_RE = r"(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LIASSE_RE = re.compile(r"\bJ\d{11}\b")
PHONE_RE = re.compile(r"(?:\+33\s?|\b0)[1-9](?:[\s.]?\d{2}){4}\b")

# English labels of DGAC bilingual PDFs, sometimes glued to the value ("…DUPONTName")
EN_GLUED = ["Registration number", "Registration date", "Expiration date", "Identification number",
            "Operator registered in France", "Birth date", "Name", "Data valid on"]


def normalize(text):
    t = (text or "").replace("’", "'").replace("‘", "'").replace(" ", " ").replace("\t", " ")
    t = re.sub(r"(?<=[A-Za-z0-9)])(" + "|".join(map(re.escape, EN_GLUED)) + r")\b", "\n", t)
    # "Nom / Last name DUPONT" -> "Nom DUPONT" (English label after a slash: capitalised then lowercase words)
    t = re.sub(r"\s/\s[A-Z][a-z]+(?: [a-z]+)*", " ", t)
    t = re.sub(r"[ ]{2,}", " ", t)
    return t


def fold(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


def extract_text(file):
    from pypdf import PdfReader

    try:
        file.seek(0)
        reader = PdfReader(file)
        return "\n".join((p.extract_text() or "") for p in reader.pages[:5])
    except Exception:
        return ""
    finally:
        try:
            file.seek(0)
        except Exception:
            pass


def to_date(s):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except (ValueError, AttributeError):
            continue
    return None


def field(text, labels, value=r"([^\n]+)"):
    """Value after one of the labels, label at the start of a line or after a space. Case/accents tolerant."""
    for lab in labels:
        m = re.search(r"(?im)(?:^|\s)" + lab + r"\s*:?[ ]*" + value, text)
        if m:
            v = m.group(1).strip(" :.-")
            if v:
                return v
    return ""


def date_field(text, labels):
    v = field(text, labels, value=DATE_RE)
    return to_date(v) if v else None


def yes_no(v):
    f = fold(v)
    return True if f.startswith("oui") or f.startswith("yes") else False if f.startswith("non") or f.startswith("no") else None


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:
        return d.replace(year=d.year + n, day=28)


# ------------------------------------------------------------------ identification

def identify(text):
    f = fold(text)
    if "guichet unique" in f and ("synthese de depot" in f or LIASSE_RE.search(text)):
        return "guichet"
    if "extrait du registre des aeronefs" in f or ("registration no" in f and REG_RE.search(text)):
        return "aircraft_reg"
    if "releve de situation d'exploitant" in f or "operator statement of situation" in f:
        return "operator"
    if "auto-entrepreneur" in f or "autoentrepreneur" in f or ("siret" in f and "urssaf" in f):
        return "urssaf"
    if PILOT_RE.search(text) or "telepilote" in f or "remote pilot" in f or "catt" in f or "attestation de formation pratique" in f:
        return "certificate"
    if REG_RE.search(text):
        return "aircraft_reg"
    if OPERATOR_RE.search(text):
        return "operator"
    return ""


# ------------------------------------------------------------------ parsers

def parse_aircraft(text):
    t = normalize(text)
    d = {}
    m = REG_RE.search(t)
    if m:
        d["registration_number"] = m.group(0).upper()
    d["status"] = field(t, [r"statut"], r"([A-Za-zéÉ ]+)")
    d["aircraft_type"] = field(t, [r"type d'a[ée]ronef"])
    d["manufacturer"] = field(t, [r"constructeur", r"fabricant"])
    d["model"] = field(t, [r"mod[èe]le"])
    d["serial_number"] = field(t, [r"num[ée]ro de s[ée]rie", r"n° de s[ée]rie"], r"([A-Za-z0-9-]{4,40})")
    d["mass_range"] = field(t, [r"plage de masse", r"masse"])
    cls = field(t, [r"classe(?: de l'a[ée]ronef)?"])
    m = re.search(r"\bC\s?([0-6])\b", cls.upper()) if cls else None
    if m:
        d["class_mark"] = f"C{m.group(1)}"
    sig = field(t, [r"dispositif de signalement [ée]lectronique", r"signalement [ée]lectronique"])
    if sig:
        d["electronic_signal"] = bool(yes_no(sig))
    d["remote_id"] = field(t, [r"identifiant de signalement [ée]lectronique"])
    for key, lab in [("image_sensor", r"capteur d'image[^:\n]*"), ("live_video", r"cam[ée]ra permettant[^:\n]*"),
                     ("autopilot", r"pilote automatique")]:
        v = field(t, [lab])
        if v:
            d[key] = yes_no(v)
    d["trade_name"] = field(t, [r"nom commercial"])
    d["registered_on"] = date_field(t, [r"date d'enregistrement"])
    d["expires_on"] = date_field(t, [r"date de fin de validit[ée]"])
    d["data_date"] = date_field(t, [r"donn[ée]es valables [àa] la date du"])
    return {k: v for k, v in d.items() if v not in ("", None)}


def parse_operator(text):
    """AlphaTango operator statement: FRA n°, SIREN, validity, declarations."""
    t = normalize(text)
    d = {}
    m = OPERATOR_RE.search(t)
    if m:
        d["operator_number"] = m.group(0)
    name = field(t, [r"nom(?! commercial| d'usage)"])
    if name:
        d["pilot_name"] = re.sub(r"^(monsieur|madame|m\.|mme)\s+", "", name, flags=re.I).strip()
    siren = field(t, [r"num[ée]ro d'identification", r"siren"], r"(\d{9})")
    if siren:
        d["siren"] = siren
    d["registered_on"] = date_field(t, [r"date d'enregistrement"])
    d["expires_on"] = date_field(t, [r"date de fin de validit[ée]"])
    f = fold(t)
    d["sts_declaration"] = not ("pas de declaration d'exploitation en france valide" in f)
    d["luc"] = not ("pas de luc valide" in f)
    d["authorisations"] = not ("aucune autorisation valide" in f)
    d["data_date"] = date_field(t, [r"donn[ée]es valables [àa] la date du"])
    return {k: v for k, v in d.items() if v not in ("", None)}


def parse_urssaf(text):
    """URSSAF auto-entrepreneur profile page. Social security number and birth data are ignored on purpose."""
    t = normalize(text)
    d = {}
    last = field(t, [r"nom d'usage", r"nom de naissance"])
    first = field(t, [r"pr[ée]nom"])
    if last or first:
        d["legal_name"] = f"{first} {last.upper()}".strip()
    m = re.search(r"(?i)siret[^\n\d]*(\d{14})", t)
    if m:
        d["siret"] = m.group(1)
    m = re.search(r"(?i)naf[^\n]*?\b(\d{4}[A-Z])\b\s*([^\n]*)", t)
    if m:
        d["naf"] = f"{m.group(1)} {m.group(2).strip()}".strip()[:120]
    d["activity_start"] = date_field(t, [r"date d'immatriculation", r"date de d[ée]but d'activit[ée]"])
    d["address"] = field(t, [r"adresse professionnelle", r"adresse pour la correspondance"])
    acc = re.search(r"(?i)compte auto-entrepreneur\s*\d+\s*\(([^)]+)\)", t)
    if acc:
        d["urssaf_activity"] = acc.group(1)
    m = EMAIL_RE.search(t)
    if m:
        d["email"] = m.group(0)
    return {k: v for k, v in d.items() if v not in ("", None)}


def parse_certificate(text):
    t = normalize(text)
    f = fold(t)
    kind = ""
    if "pratique" in f and re.search(r"sts\s?-?\s?0?2", f):
        kind = "STS-02"
    elif "pratique" in f and re.search(r"sts\s?-?\s?0?1", f):
        kind = "STS-01"
    elif "catt" in f or "aptitude theorique" in f:
        kind = "CATT"
    elif re.search(r"\ba1 et a3\b|\ba1\s?/\s?a3\b", f):
        kind = "A1A3"
    elif re.search(r"\ba2\b", f) and ("competence" in f or "certificat" in f):
        kind = "A2"
    elif "fins de loisir" in f and "formation" in f:
        kind = "loisir"
    elif "secourisme" in f or "psc1" in f:
        kind = "first_aid"
    d = {"kind": kind}
    m = PILOT_RE.search(t)
    d["number"] = m.group(0).upper() if m else field(
        t, [r"r[ée]f[ée]rence", r"num[ée]ro (?:du |de )?(?:certificat|attestation|dipl[ôo]me)"], r"([A-Za-z0-9/-]{2,40})")
    if "aviation civile" in f or "dgac" in f:
        d["issuer"] = "DGAC"
    else:
        d["issuer"] = field(t, [r"organisme(?: de formation| formateur)?", r"d[ée]livr[ée]e? par"])
    d["issued_on"] = date_field(t, [r"date de formation", r"date de d[ée]livrance", r"d[ée]livr[ée]e? le",
                                    r"date d'obtention", r"date de r[ée]ussite", r"date de l'examen"])
    d["expires_on"] = date_field(t, [r"date de fin de validit[ée]", r"valable jusqu'au", r"date d'expiration"])
    last = field(t, [r"nom(?! commercial| d'usage)"], r"([A-ZÀ-Ü][A-ZÀ-Ü' -]+)\b")
    first = field(t, [r"pr[ée]nom"], r"([A-ZÀ-Ü][a-zà-ÿ'-]+)")
    if last or first:
        d["holder"] = f"{first} {last}".strip()
    if d["expires_on"] and not d["issued_on"] and kind in ("A1A3", "loisir", "A2"):
        d["issued_on"] = add_years(d["expires_on"], -5)
        from datetime import timedelta
        d["issued_on"] += timedelta(days=1)
        d["issued_computed"] = True
    if d["issued_on"] and not d["expires_on"] and kind in ("A1A3", "loisir", "A2", "STS-01", "STS-02"):
        d["expires_on"] = add_years(d["issued_on"], 5)
        d["expiry_computed"] = True
    d = {k: v for k, v in d.items() if v not in ("", None)}
    return d if (d.get("kind") or d.get("number")) else {}


def undouble(text):
    """Guichet unique PDFs print every label twice ("NomNom : :  DUPONT"). Rebuild "Nom : DUPONT"."""
    lines, out = text.splitlines(), []
    dbl = re.compile(r"(.+?)\s*\1")
    for i, ln in enumerate(lines):
        ln = ln.strip()
        if " : :" in ln:
            left, _, right = ln.partition(" : :")
            m = dbl.fullmatch(left.strip())
            ln = f"{m.group(1) if m else left.strip()} : {right.strip()}".strip()
        else:
            m = dbl.fullmatch(ln)
            if m:
                ln = m.group(1)
                if i + 1 < len(lines) and " : :" in lines[i + 1]:  # label wrapped over two lines
                    left, _, right = lines[i + 1].strip().partition(" : :")
                    m2 = dbl.fullmatch(left.strip())
                    lines[i + 1] = f"{ln} {m2.group(1) if m2 else left.strip()} : :{right}"
                    continue
        out.append(ln)
    return "\n".join(out)


def parse_guichet(text):
    """INPI Guichet unique "Synthèse de dépôt" (création, modification, cessation).
    Social security number, birth data and nationality are ignored on purpose."""
    t = normalize(undouble(text))
    d = {}
    m = LIASSE_RE.search(t)
    if m:
        d["liasse"] = m.group(0)
    d["formality"] = field(t, [r"type de formalit[ée]"], r"([A-Za-zÀ-ÿ' -]+)")
    d["filed_on"] = date_field(t, [r"date de d[ée]p[ôo]t"])
    siren = field(t, [r"n° identification", r"siren"], r"(\d{9})\b")
    if siren:
        d["siren"] = siren
    m = re.search(r"(?i)siret[^\n\d]*(\d{14})", t)
    if m:
        d["siret"] = m.group(1)
    ape = field(t, [r"code ape"], r"(\d{4}[A-Z])\b")
    if ape:
        d["naf"] = ape
    d["trade_name"] = field(t, [r"nom commercial[^:\n]*:"])
    d["activity_start"] = date_field(t, [r"date de d[ée]but de l'activit[ée]"])
    d["activity_description"] = field(t, [r"description d[ée]taill[ée]e"])[:250]
    d["ceased_on"] = date_field(t, [r"date de cessation totale d'activit[ée]", r"date d'effet de la fermeture"])
    last = field(t, [r"nom(?! commercial| du d)"], r"([A-ZÀ-Ü][A-ZÀ-Ü' -]+)\b")
    first = field(t, [r"pr[ée]noms?(?! du d)"], r"([A-ZÀ-Ü][a-zà-ÿ'-]+(?: [A-ZÀ-Ü][a-zà-ÿ'-]+)*)")
    if last or first:
        d["legal_name"] = f"{first} {last.strip()}".strip()
    m = re.search(r"(?im)^adresse de l'entreprise[^\n]*:\s*\n([^\n]+)\n([^\n]+)", t)
    if m:
        d["address"] = f"{m.group(1).strip()}\n{m.group(2).strip()}"
    m = EMAIL_RE.search(t)
    if m:
        d["email"] = m.group(0)
    m = PHONE_RE.search(t)
    if m:
        d["phone"] = m.group(0)
    return {k: v for k, v in d.items() if v not in ("", None)}


def read(text):
    """Identify and parse. Returns (doc_type, data)."""
    kind = identify(text)
    parser = {"aircraft_reg": parse_aircraft, "operator": parse_operator, "urssaf": parse_urssaf,
              "certificate": parse_certificate, "guichet": parse_guichet}.get(kind)
    return kind, (parser(text) if parser else {})


# ------------------------------------------------------------------ applying

def _profile():
    from .models import OperatorProfile
    return OperatorProfile.get()


def _fmt(v):
    return v.strftime("%d/%m/%Y") if hasattr(v, "strftime") else v


def jsonable(data):
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in data.items()}


def guess_kind(manufacturer, model):
    m, mo = fold(manufacturer), fold(model)
    if "dji" in m and any(k in mo for k in ("fpv", "avata", "neo", "o3", "o4")):
        return Aircraft.Kind.FPV_RTF
    if "dji" in m:
        return Aircraft.Kind.DJI
    return Aircraft.Kind.OTHER


def upsert_aircraft(data):
    """Find (UAS-FR, then serial) or create the aircraft; fill empty fields. Returns (aircraft, created, filled)."""
    ac = None
    if data.get("registration_number"):
        ac = Aircraft.objects.filter(registration_number__iexact=data["registration_number"]).first()
    if not ac and data.get("serial_number"):
        ac = Aircraft.objects.filter(serial_number__iexact=data["serial_number"]).first()
    created = False
    if not ac:
        if not data.get("registration_number"):
            return None, False, []
        label = " ".join(x for x in [data.get("manufacturer"), data.get("model")] if x)
        ac = Aircraft(name=(label or data["registration_number"])[:100],
                      kind=guess_kind(data.get("manufacturer"), data.get("model")))
        created = True
    mapping = {"registration_number": "registration_number", "manufacturer": "manufacturer", "model": "model",
               "serial_number": "serial_number", "class_mark": "class_mark", "aircraft_type": "aircraft_type",
               "mass_range": "mass_range", "remote_id": "remote_id",
               "registered_on": "alphatango_registered_on", "expires_on": "alphatango_expires_on",
               "status": "alphatango_status"}
    filled = []
    for src, dst in mapping.items():
        v = data.get(src)
        if v and (created or not getattr(ac, dst) or dst.startswith("alphatango_")):
            if getattr(ac, dst) != v:
                setattr(ac, dst, v)
                filled.append(dst)
    if "electronic_signal" in data and (created or data["electronic_signal"]):
        ac.electronic_signal = data["electronic_signal"]
    ac.alphatango_data = {**(ac.alphatango_data or {}), **jsonable(data)}
    ac.alphatango_synced_at = timezone.now()
    ac.save()
    return ac, created, filled


def apply_profile(data, overwrite=False):
    op = _profile()
    labels = {"legal_name": "nom / raison sociale", "pilot_name": "télépilote", "siret": "SIRET", "siren": "SIREN",
              "naf": "code NAF", "activity_start": "début d'activité", "address": "adresse", "email": "e-mail",
              "operator_number": "n° exploitant UAS", "registered_on": "exploitant enregistré le",
              "expires_on": "exploitant valable jusqu'au", "trade_name": "nom commercial",
              "sts_declaration": "déclaration STS", "phone": "téléphone",
              "activity_description": "activité"}
    dst = {"registered_on": "operator_registered_on", "expires_on": "operator_expires_on"}
    filled = []
    for k, lab in labels.items():
        if k not in data:
            continue
        attr = dst.get(k, k)
        if not hasattr(op, attr):
            continue
        if overwrite or getattr(op, attr) in ("", None) or (k == "trade_name" and op.trade_name == "CYNEPROD"):
            if getattr(op, attr) != data[k]:
                setattr(op, attr, data[k])
                filled.append(f"{lab} = {_fmt(data[k]) if not isinstance(data[k], bool) else ('oui' if data[k] else 'non')}")
    if filled:
        op.save()
    return filled


def apply_document(doc, doc_type, data):
    """Fill an uploaded Document from its parsed PDF. Returns human messages."""
    from .models import Document

    msgs = []
    doc.extracted = jsonable(data)
    if doc_type == "aircraft_reg":
        if doc.category in ("", Document.Category.OTHER):
            doc.category = Document.Category.AIRCRAFT_REG
        doc.reference = doc.reference or data.get("registration_number", "")
        label = " ".join(x for x in [data.get("manufacturer"), data.get("model")] if x)
        if not doc.title or doc.title.lower().endswith(".pdf"):
            doc.title = f"Extrait AlphaTango {label} · {data.get('registration_number', '')}".strip(" ·")
        doc.issued_on = doc.issued_on or data.get("registered_on")
        doc.expires_on = doc.expires_on or data.get("expires_on")
        doc.save()
        ac, created, filled = upsert_aircraft(data)
        if ac:
            doc.aircraft.add(ac)
            msgs.append(f"{'Nouvel aéronef' if created else 'Aéronef'} « {ac} » lié"
                        + (f" — mis à jour : {', '.join(filled)}" if filled and not created else "") + ".")
        msgs.insert(0, f"Extrait AlphaTango lu : {data.get('registration_number', '?')}, {label or 'modèle ?'}, "
                       f"enregistré le {_fmt(data.get('registered_on')) or '?'}, valable jusqu'au {_fmt(data.get('expires_on')) or '?'}.")
        if data.get("trade_name"):
            apply_profile({"trade_name": data["trade_name"]})
    elif doc_type == "operator":
        if doc.category in ("", Document.Category.OTHER):
            doc.category = Document.Category.OPERATOR
        doc.reference = doc.reference or data.get("operator_number", "")
        if not doc.title or doc.title.lower().endswith(".pdf"):
            doc.title = f"Relevé de situation exploitant UAS · {data.get('operator_number', '')}".strip(" ·")
        doc.issued_on = doc.issued_on or data.get("registered_on")
        doc.expires_on = doc.expires_on or data.get("expires_on")
        doc.save()
        msgs.append(f"Relevé exploitant lu : {data.get('operator_number', '?')}, valable jusqu'au {_fmt(data.get('expires_on')) or '?'}.")
        filled = apply_profile(data)
        if filled:
            msgs.append("Profil exploitant complété : " + ", ".join(filled) + ".")
    elif doc_type == "urssaf":
        if doc.category in ("", Document.Category.OTHER):
            doc.category = Document.Category.COMPANY
        if not doc.title or doc.title.lower().endswith(".pdf"):
            doc.title = "Informations auto-entrepreneur URSSAF"
        doc.reference = doc.reference or data.get("siret", "")
        doc.save()
        filled = apply_profile(data)
        msgs.append("Fiche URSSAF lue" + (" — profil complété : " + ", ".join(filled) if filled else "") + ".")
    elif doc_type == "guichet":
        if doc.category in ("", Document.Category.OTHER):
            doc.category = Document.Category.COMPANY
        kind = data.get("formality", "formalité")
        if not doc.title or doc.title.lower().endswith(".pdf"):
            doc.title = f"Guichet unique · {kind} · {data.get('liasse', '')}".strip(" ·")
        doc.reference = doc.reference or data.get("liasse", "")
        doc.issued_on = doc.issued_on or data.get("filed_on")
        doc.save()
        msgs.append(f"Synthèse Guichet unique lue : {kind}, déposée le {_fmt(data.get('filed_on')) or '?'}.")
        op = _profile()
        if "cessation" in fold(kind):
            end = data.get("ceased_on") or data.get("filed_on")
            if end and op.activity_end != end:
                op.activity_end = end
                op.save()
            msgs.append(f"Cessation d'activité au {_fmt(end) or '?'} (SIRET {data.get('siret', '?')}) : enregistrée dans "
                        "le profil, alerte activée. Le profil n'est pas complété depuis une formalité de cessation.")
        else:
            if op.activity_end and data.get("activity_start") and data["activity_start"] > op.activity_end:
                op.activity_end = None  # new registration after a closure
                op.save()
                msgs.append("Immatriculation postérieure à la cessation : date de cessation effacée.")
            keys = ["legal_name", "siren", "siret", "naf", "trade_name", "activity_start", "activity_description",
                    "address", "email", "phone"]
            filled = apply_profile({k: data[k] for k in keys if k in data})
            if filled:
                msgs.append("Profil exploitant complété : " + ", ".join(filled) + ".")
    else:
        doc.save()
    return msgs


def apply_certificate(cert, data, overwrite=False):
    from .models import Certificate

    labels = {"kind": "type", "number": "numéro", "issuer": "délivré par", "issued_on": "délivré le",
              "expires_on": "expire le"}
    filled = []
    for k in labels:
        v = data.get(k)
        cur = getattr(cert, k)
        if v and (overwrite or not cur or (k == "kind" and cur == Certificate.Kind.OTHER)) and cur != v:
            setattr(cert, k, v)
            filled.append(k)
    cert.extracted = jsonable(data)
    cert.save()
    msgs = []
    if filled:
        parts = [f"{labels[k]} = {cert.get_kind_display() if k == 'kind' else _fmt(getattr(cert, k))}" for k in filled]
        msg = "Certificat lu : " + ", ".join(parts) + "."
        if data.get("expiry_computed"):
            msg += " Expiration calculée (délivrance + 5 ans) : à vérifier."
        if data.get("issued_computed"):
            msg += " Délivrance déduite de l'expiration (− 5 ans)."
        msgs.append(msg)
    if data.get("holder"):
        filled_p = apply_profile({"pilot_name": data["holder"]})
        if filled_p:
            msgs.append("Profil : " + ", ".join(filled_p) + ".")
    return msgs


def import_pdf(uploaded):
    """Smart import from the drop zone: create the right record from any recognised PDF.
    Returns (record or None, messages)."""
    from .models import Certificate, Document

    text = extract_text(uploaded)
    if not text.strip():
        return None, [f"« {uploaded.name} » : PDF sans texte (scan ?), à saisir à la main."]
    doc_type, data = read(text)
    if not data:
        return None, [f"« {uploaded.name} » : document non reconnu."]
    if doc_type == "certificate":
        number = data.get("number")
        cert = (Certificate.objects.filter(number=number).first() if number else None) or Certificate(kind=data.get("kind") or "other")
        cert.file = uploaded
        msgs = apply_certificate(cert, data, overwrite=not cert.pk)
        return cert, [f"« {uploaded.name} »"] + msgs
    ref = (data.get("registration_number") or data.get("operator_number") or data.get("liasse")
           or data.get("siret") or "")
    doc = (Document.objects.filter(reference=ref).exclude(reference="").first() if ref else None) or Document(category="other")
    doc.file = uploaded
    if doc.pk:
        doc.title = ""  # refreshed from the newer extract
        doc.issued_on = doc.expires_on = None
    msgs = apply_document(doc, doc_type, data)
    return doc, [f"« {uploaded.name} »"] + msgs
