"""Flight log import: CSV exports of DJI logs (AirData, Phantomhelp / DJI Flight Log Viewer, Litchi), EdgeTX / OpenTX
radio logs, Betaflight / INAV blackbox (decoded CSV, or raw .bbl header for the date only).

Encrypted DJI .txt / .DAT files cannot be read without DJI's key: export them as CSV first (airdata.com or
phantomhelp.com/LogViewer)."""

import csv
import hashlib
import io
import math
import re
from datetime import datetime
from datetime import timezone as dt_timezone

from django.utils import timezone

FT = 0.3048


class LogError(ValueError):
    pass


def _f(v):
    try:
        return float(str(v).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def _dist(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _parse_dt(s):
    s = (s or "").strip().replace("T", " ").split(".")[0].replace("Z", "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S",
                "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _col(header, *keys):
    """Index of the first column whose lower-cased name contains every fragment of one of the keys."""
    low = [h.strip().lower() for h in header]
    for key in keys:
        parts = key if isinstance(key, tuple) else (key,)
        for i, h in enumerate(low):
            if all(p in h for p in parts):
                return i
    return None


def _result(start, seconds, points, heights, source, tz_utc=False):
    if seconds is None or seconds <= 0:
        raise LogError("durée introuvable dans le fichier")
    if start is not None:
        start = timezone.make_aware(start, dt_timezone.utc if tz_utc else timezone.get_current_timezone())
    home = points[0] if points else None
    far = max((_dist(home[0], home[1], la, lo) for la, lo in points), default=None) if home else None
    return {
        "start": start, "duration_min": max(1, round(seconds / 60)), "seconds": round(seconds),
        "latitude": round(home[0], 6) if home else None, "longitude": round(home[1], 6) if home else None,
        "max_height_m": round(max(heights)) if heights else None, "max_distance_m": round(far) if far is not None else None,
        "source": source,
    }


def _rows(text):
    sample = text[:4096]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    # some exports start with a title line: find the header row (most cells)
    hi = max(range(min(5, len(rows))), key=lambda i: len(rows[i])) if rows else 0
    return rows[hi], [r for r in rows[hi + 1:] if len(r) >= len(rows[hi]) - 2]


def parse_csv(text):
    header, rows = _rows(text)
    if not rows:
        raise LogError("fichier CSV vide")
    h = [x.lower() for x in header]
    joined = " ".join(h)

    # --- DJI Flight Log Viewer / Phantomhelp: OSD.flyTime [s], OSD.latitude, OSD.height [ft|m], CUSTOM.date
    if "osd.flytime" in joined or "osd.latitude" in joined:
        t = _col(header, "osd.flytime")
        lat, lon = _col(header, "osd.latitude"), _col(header, "osd.longitude")
        hc = _col(header, ("osd.height", "[m]"), ("osd.height", "[ft]"), "osd.height")
        feet = hc is not None and "ft" in h[hc]
        d, tm = _col(header, ("custom.date",)), _col(header, ("custom.updatetime",))
        start = _parse_dt(f"{rows[0][d]} {rows[0][tm].split('.')[0]}") if d is not None and tm is not None else None
        secs = [_f(r[t]) for r in rows if t is not None] if t is not None else []
        secs = [x for x in secs if x is not None]
        pts = [(_f(r[lat]), _f(r[lon])) for r in rows] if lat is not None else []
        pts = [p for p in pts if p[0] and p[1]]
        hs = [_f(r[hc]) for r in rows] if hc is not None else []
        hs = [x * (FT if feet else 1) for x in hs if x is not None]
        return _result(start, (max(secs) - min(secs)) if secs else None, pts, hs, "DJI Flight Log Viewer")

    # --- AirData / Litchi: time(millisecond), datetime(utc), latitude, longitude, height_above_takeoff(feet|meters)
    if "time(millisecond)" in joined or "datetime(utc)" in joined:
        t = _col(header, "time(millisecond)")
        dt = _col(header, "datetime(utc)")
        lat, lon = _col(header, ("latitude",)), _col(header, ("longitude",))
        hc = _col(header, ("height_above_takeoff",), ("altitude(",))
        feet = hc is not None and "feet" in h[hc]
        start = _parse_dt(rows[0][dt]) if dt is not None else None
        if t is not None:
            ms = [_f(r[t]) for r in rows]
            ms = [x for x in ms if x is not None]
            seconds = (max(ms) - min(ms)) / 1000 if ms else None
        else:
            end = _parse_dt(rows[-1][dt]) if dt is not None else None
            seconds = (end - start).total_seconds() if start and end else None
        pts = [(_f(r[lat]), _f(r[lon])) for r in rows] if lat is not None else []
        pts = [p for p in pts if p[0] and p[1]]
        hs = [_f(r[hc]) for r in rows] if hc is not None else []
        hs = [x * (FT if feet else 1) for x in hs if x is not None]
        return _result(start, seconds, pts, hs, "AirData / Litchi", tz_utc=True)

    # --- EdgeTX / OpenTX radio log: Date, Time, ..., GPS "lat lon", Alt(m)
    if _col(header, "date") is not None and _col(header, "time") is not None and ("rssi" in joined or "1rss" in joined
                                                                                    or "rqly" in joined or "tx" in joined):
        d, tm = _col(header, "date"), _col(header, "time")
        stamps = [_parse_dt(f"{r[d]} {r[tm]}") for r in rows]
        stamps = [s for s in stamps if s]
        g = _col(header, "gps")
        pts = []
        if g is not None:
            for r in rows:
                parts = r[g].split()
                if len(parts) == 2 and _f(parts[0]) and _f(parts[1]):
                    pts.append((_f(parts[0]), _f(parts[1])))
        a = _col(header, ("alt(m)",), ("alt",))
        hs = [x for x in (_f(r[a]) for r in rows) if x is not None] if a is not None else []
        if hs:
            hs = [x - hs[0] for x in hs]
        seconds = (stamps[-1] - stamps[0]).total_seconds() if len(stamps) > 1 else None
        return _result(stamps[0] if stamps else None, seconds, pts, hs, "EdgeTX / OpenTX")

    # --- Betaflight / INAV blackbox decoded CSV: time (us)
    t = _col(header, "time (us)", "time(us)")
    if t is not None:
        us = [x for x in (_f(r[t]) for r in rows) if x is not None]
        lat, lon = _col(header, ("gps_coord[0]",)), _col(header, ("gps_coord[1]",))
        pts = []
        if lat is not None and lon is not None:
            pts = [(_f(r[lat]) / 1e7, _f(r[lon]) / 1e7) for r in rows if _f(r[lat]) and _f(r[lon])]
        return _result(None, (max(us) - min(us)) / 1e6 if us else None, pts, [], "Blackbox (CSV)")
    raise LogError("format CSV non reconnu (AirData, DJI Flight Log Viewer, Litchi, EdgeTX, blackbox CSV)")


def parse_bbl(data):
    """Raw Betaflight blackbox: only the header is readable without decoding; gives the start date."""
    head = data[:200_000].decode("latin-1", "ignore")
    m = re.search(r"H Log start datetime:(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", head)
    if not m or m.group(1).startswith("0000"):
        raise LogError("blackbox .bbl : pas de date dans l'en-tête (exporte en CSV avec Blackbox Explorer)")
    start = timezone.make_aware(datetime.fromisoformat(m.group(1)), dt_timezone.utc)
    return {"start": start, "duration_min": None, "seconds": None, "latitude": None, "longitude": None,
            "max_height_m": None, "max_distance_m": None, "source": "Blackbox (.bbl, durée à saisir)"}


def parse(name, data):
    """(result dict, sha256). Raises LogError with a human message."""
    digest = hashlib.sha256(data).hexdigest()
    low = name.lower()
    if low.endswith((".bbl", ".bfl")):
        return parse_bbl(data), digest
    if low.endswith((".txt", ".dat")) and not data[:200].decode("latin-1", "ignore").count(","):
        raise LogError("log DJI chiffré : exporte-le en CSV via airdata.com ou phantomhelp.com/LogViewer")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return parse_csv(text), digest


