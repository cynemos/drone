"""Flight log import: CSV exports of DJI logs (AirData, Phantomhelp / DJI Flight Log Viewer, Litchi), EdgeTX / OpenTX
radio logs, Betaflight / INAV blackbox (decoded CSV, or raw .bbl / .bfl: one flight per armed session).

Encrypted DJI .txt / .DAT files cannot be read without DJI's key: export them as CSV first (airdata.com or
phantomhelp.com/LogViewer)."""

import csv
import hashlib
import io
import math
import re
import statistics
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


TRACK_POINTS = 600


def _downsample(seq, n=TRACK_POINTS):
    if len(seq) <= n:
        return list(seq)
    step = (len(seq) - 1) / (n - 1)
    return [seq[round(i * step)] for i in range(n)]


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
        "track": [[round(la, 6), round(lo, 6)] for la, lo in _downsample(points)],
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


BB_MAGIC = b"H Product:Blackbox flight data recorder"
BB_MARKERS = b"PIESGH"  # frame types that may follow an intra frame
BB_MIN_SECONDS = 10  # shorter sessions are bench arms, not flights


def _vb(buf, i):
    """Blackbox unsigned variable-byte integer: (value, next index) or None."""
    v = shift = 0
    for _ in range(5):
        if i >= len(buf):
            return None
        b = buf[i]
        i += 1
        v |= (b & 0x7F) << shift
        if b < 0x80:
            return v, i
        shift += 7
    return None


def _bb_header(seg, name):
    m = re.search(rb"^H " + re.escape(name.encode()) + rb":([^\n]*)$", seg[:60_000], re.M)
    return m.group(1).decode("latin-1").strip() if m else None


def _bb_seconds(seg):
    """Session length from the intra (I) frames of a raw Betaflight / INAV log.

    I frames store loopIteration and time (µs) as their first fields with no predictor; with the usual
    variable-byte encodings (0, 1, 3) every field can be skipped, and a real frame is followed by another
    frame marker. The longest chain of increasing (iteration, time) pairs gives the duration."""
    enc = [int(x) for x in (_bb_header(seg, "Field I encoding") or "").split(",") if x.strip().isdigit()]
    if len(enc) < 2 or any(e not in (0, 1, 3) for e in enc):
        return None
    interval = int(_bb_header(seg, "I interval") or 0) or 1
    last = seg.rfind(b"\nH ", 0, 200_000)
    i = seg.find(b"\n", last + 1) + 1 if last >= 0 else 0
    chain = []
    pos = seg.find(b"I", i)
    while pos != -1:
        j, vals = pos + 1, []
        for _ in enc:
            r = _vb(seg, j)
            if r is None:
                break
            vals.append(r[0])
            j = r[1]
        if len(vals) == len(enc) and j < len(seg) and seg[j] in BB_MARKERS and vals[0] % interval == 0:
            it, t = vals[0], vals[1]
            if not chain or (it > chain[-1][0] and 0 < t - chain[-1][1] < 10_000_000):
                chain.append((it, t))
        pos = seg.find(b"I", pos + 1)
    return (chain[-1][1] - chain[0][1]) / 1e6 if len(chain) > 1 else None


def _zz(v):
    """Zig-zag decoded signed variable-byte value."""
    return (v >> 1) ^ -(v & 1)


def _bb_body(seg):
    last = seg.rfind(b"\nH ", 0, 200_000)
    return seg.find(b"\n", last + 1) + 1 if last >= 0 else 0


def _bb_fields(seg, kind):
    names = (_bb_header(seg, f"Field {kind} name") or "").split(",")
    enc = [int(x) for x in (_bb_header(seg, f"Field {kind} encoding") or "").split(",") if x.strip().isdigit()]
    return (names, enc) if names and len(names) == len(enc) and all(e in (0, 1) for e in enc) else (None, None)


def _bb_frames(seg, marker, enc):
    """(offset, decoded values) of every plausible frame of one type (variable-byte fields only)."""
    pos = seg.find(marker, _bb_body(seg))
    while pos != -1:
        j, vals = pos + 1, []
        for e in enc:
            r = _vb(seg, j)
            if r is None:
                break
            vals.append(_zz(r[0]) if e == 0 else r[0])
            j = r[1]
        if len(vals) == len(enc) and j < len(seg) and seg[j] in BB_MARKERS:
            yield pos, vals
        pos = seg.find(marker, pos + 1)


def _bb_gps(seg):
    """GPS points (lat, lon, altitude m, speed km/h) of a raw Betaflight log, home-relative coordinates resolved.

    Home (H) frames hold the reference position, GPS (G) frames the offset from it. Frames are found by scanning,
    so implausible ones (no fix, fewer than 4 satellites, more than 20 km from home) are dropped."""
    hnames, henc = _bb_fields(seg, "H")
    gnames, genc = _bb_fields(seg, "G")
    if not hnames or not gnames or "GPS_coord[0]" not in gnames:
        return []
    homes = []
    for pos, v in _bb_frames(seg, b"H", henc):
        h = dict(zip(hnames, v))
        la, lo = h.get("GPS_home[0]", 0), h.get("GPS_home[1]", 0)
        if 1_000_000 < abs(la) < 900_000_000 and 0 < abs(lo) < 1_800_000_000:
            homes.append((pos, la, lo))
    if not homes:
        return []
    pts, k = [], 0
    for pos, v in _bb_frames(seg, b"G", genc):
        while k + 1 < len(homes) and homes[k + 1][0] < pos:
            k += 1
        if homes[k][0] > pos:
            continue
        g = dict(zip(gnames, v))
        if not 4 <= g.get("GPS_numSat", 0) <= 40:
            continue
        la = (homes[k][1] + g["GPS_coord[0]"]) / 1e7
        lo = (homes[k][2] + g["GPS_coord[1]"]) / 1e7
        if _dist(homes[k][1] / 1e7, homes[k][2] / 1e7, la, lo) > 20_000:
            continue
        pts.append((la, lo, g.get("GPS_altitude", 0) / 10, g.get("GPS_speed", 0) * 0.036))
    return pts


def _bb_track(pts):
    """Home position, max distance, max height and track [lat, lon, height m, speed km/h] from GPS points."""
    if len(pts) < 5:
        return {}
    home = pts[0]
    base = statistics.median(p[2] for p in pts[:10])
    heights = sorted(max(0, p[2] - base) for p in pts)
    return {
        "latitude": round(home[0], 6), "longitude": round(home[1], 6),
        "max_distance_m": round(max(_dist(home[0], home[1], p[0], p[1]) for p in pts)),
        "max_height_m": round(heights[int(len(heights) * .95)]),  # GPS altitude is noisy: 95th percentile
        "max_speed_kmh": round(max(p[3] for p in pts)),
        "track": [[round(p[0], 6), round(p[1], 6), round(max(0, p[2] - base), 1), round(p[3])] for p in _downsample(pts)],
    }


def segments(data):
    """Armed sessions of a raw blackbox file, each with its own header."""
    return [BB_MAGIC + part for part in data.split(BB_MAGIC) if part.strip()]


def segment(data, index):
    return segments(data)[index]


def parse_blackbox(data):
    """Raw Betaflight / INAV blackbox (.bbl, .bfl, SD-card .TXT): one entry per armed session.

    Returns a list of (result, sha256 of the session) ; result is None for sessions too short to be flights.
    The start date comes from the header when the flight controller has a clock, else it is None."""
    out = []
    for seg in segments(data):
        digest = hashlib.sha256(seg).hexdigest()
        seconds = _bb_seconds(seg)
        if seconds is not None and seconds < BB_MIN_SECONDS:
            out.append((None, digest))
            continue
        start = None
        m = re.search(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})", _bb_header(seg, "Log start datetime") or "")
        if m and not m.group(1).startswith("0000"):
            start = timezone.make_aware(datetime.fromisoformat(m.group(1)), dt_timezone.utc)
        fw = (_bb_header(seg, "Firmware revision") or "Blackbox").split(" (")[0]
        r = {"start": start, "duration_min": max(1, round(seconds / 60)) if seconds else None,
             "seconds": round(seconds) if seconds else None, "latitude": None, "longitude": None,
             "max_height_m": None, "max_distance_m": None, "max_speed_kmh": None, "track": [],
             "source": f"Blackbox {fw}"}
        r.update(_bb_track(_bb_gps(seg)))
        out.append((r, digest))
    if not out:
        raise LogError("blackbox vide")
    return out


def parse_all(name, data):
    """List of (result, sha256) for one uploaded file; result None = session skipped (too short).

    Raises LogError with a human message."""
    if data[:4096].find(BB_MAGIC) != -1:
        return parse_blackbox(data)
    low = name.lower()
    if low.endswith((".bbl", ".bfl")):
        raise LogError("fichier blackbox illisible (en-tête absent)")
    if low.endswith((".txt", ".dat")) and not data[:200].decode("latin-1", "ignore").count(","):
        raise LogError("log DJI chiffré : exporte-le en CSV via airdata.com ou phantomhelp.com/LogViewer")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return [(parse_csv(text), hashlib.sha256(data).hexdigest())]


def parse(name, data):
    """First entry of parse_all (single-flight files)."""
    return parse_all(name, data)[0]


