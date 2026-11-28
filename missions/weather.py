"""Mission weather from Open-Meteo (free, no key): hourly wind, gusts, rain, visibility, cloud base, plus sunrise /
sunset, with a go / no-go hint against the aircraft wind limit. Forecast available up to 16 days ahead."""

import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from django.core.cache import cache

API = "https://api.open-meteo.com/v1/forecast"
DEFAULT_MAX_WIND = 36  # km/h, when no aircraft limit is set
HORIZON_DAYS = 15


def fetch(lat, lon, day):
    key = f"wx:{lat:.3f}:{lon:.3f}:{day:%Y%m%d}"
    data = cache.get(key)
    if data is None:
        params = {
            "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "Europe/Paris", "wind_speed_unit": "kmh",
            "hourly": "temperature_2m,precipitation_probability,precipitation,wind_speed_10m,wind_gusts_10m,"
                      "wind_direction_10m,visibility,cloud_cover",
            "daily": "sunrise,sunset", "start_date": day.isoformat(), "end_date": day.isoformat(),
        }
        with urllib.request.urlopen(f"{API}?{urllib.parse.urlencode(params)}", timeout=8) as r:
            data = json.load(r)
        cache.set(key, data, 3600)
    return data


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SO", "O", "NO"][round((deg or 0) / 45) % 8]


def forecast(mission):
    """{'status': 'ok'|'far'|'past'|'nocoords'|'error', ...} for the mission start date."""
    if mission.latitude is None or mission.longitude is None:
        return {"status": "nocoords"}
    day = mission.start_date
    today = date.today()
    if day < today:
        return {"status": "past"}
    if day > today + timedelta(days=HORIZON_DAYS):
        return {"status": "far", "available": day - timedelta(days=HORIZON_DAYS)}
    try:
        data = fetch(float(mission.latitude), float(mission.longitude), day)
    except Exception as e:  # network, API change
        return {"status": "error", "error": str(e)[:120]}
    limits = [a.max_wind_kmh for a in mission.aircraft.all() if a.max_wind_kmh]
    max_wind = min(limits) if limits else DEFAULT_MAX_WIND
    h = data.get("hourly", {})
    hours = []
    for i, t in enumerate(h.get("time", [])):
        hour = datetime.fromisoformat(t)
        if not 6 <= hour.hour <= 21:
            continue
        wind, gust = h["wind_speed_10m"][i] or 0, h["wind_gusts_10m"][i] or 0
        rain_p, rain = h["precipitation_probability"][i] or 0, h["precipitation"][i] or 0
        vis = h["visibility"][i]
        issues = []
        if gust > max_wind:
            issues.append("rafales")
        elif wind > max_wind * 0.75:
            issues.append("vent")
        if rain > 0.2 or rain_p >= 60:
            issues.append("pluie")
        if vis is not None and vis < 3000:
            issues.append("visibilité")
        level = "danger" if ("rafales" in issues or "pluie" in issues and rain > 1) else ("warn" if issues else "ok")
        hours.append({"hour": hour, "temp": round(h["temperature_2m"][i]), "wind": round(wind), "gust": round(gust),
                      "dir": compass(h["wind_direction_10m"][i]), "rain_p": rain_p, "rain": rain,
                      "vis": round(vis / 1000, 1) if vis is not None else None, "cloud": h["cloud_cover"][i],
                      "issues": issues, "level": level})
    daily = data.get("daily", {})
    sunrise = datetime.fromisoformat(daily["sunrise"][0]) if daily.get("sunrise") else None
    sunset = datetime.fromisoformat(daily["sunset"][0]) if daily.get("sunset") else None
    good = [x for x in hours if x["level"] == "ok" and sunrise and sunset and sunrise <= x["hour"] <= sunset]
    worst = "danger" if any(x["level"] == "danger" for x in hours) else "warn" if any(x["level"] == "warn" for x in hours) else "ok"
    return {"status": "ok", "hours": hours, "sunrise": sunrise, "sunset": sunset, "max_wind": max_wind,
            "limit_from_aircraft": bool(limits), "good_hours": len(good), "worst": worst, "day": day}
