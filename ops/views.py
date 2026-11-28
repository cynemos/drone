from datetime import datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db.models import Count, Max, Sum
from django.shortcuts import render
from django.utils.html import format_html
from django.utils import timezone

from compliance.models import Certificate
from fleet.models import Aircraft

from . import logs
from .models import Flight

RECENCY_DAYS = 90
RECENCY_FLIGHTS = 3

# certificate kinds -> flight categories they cover, for the recency check
CERT_SCOPES = {
    "A1A3": ("Ouverte A1 / A3", ["A1", "A3"]),
    "A2": ("Ouverte A2", ["A2"]),
    "STS-01": ("STS-01", ["STS-01"]),
    "STS-02": ("STS-02", ["STS-02"]),
}


class LogImportForm(forms.Form):
    aircraft = forms.ModelChoiceField(Aircraft.objects.exclude(status=Aircraft.Status.RETIRED), label="Aéronef")
    category = forms.ChoiceField(choices=Flight.Category.choices, initial=Flight.Category.OPEN_A3, label="Catégorie")
    purpose = forms.ChoiceField(choices=Flight.Purpose.choices, initial=Flight.Purpose.TRAINING, label="Nature")
    location = forms.CharField(max_length=200, required=False, label="Lieu",
                               help_text="Vide = coordonnées GPS du décollage si présentes dans le log.")
    log_date = forms.DateField(required=False, label="Date des vols si absente du log",
                               widget=forms.DateInput(attrs={"type": "date"}),
                               help_text="Blackbox sans horloge (date 0000-01-01) : les sessions sont placées ce jour-là, "
                                         "à la suite, à partir de 12 h.")
    default_minutes = forms.IntegerField(min_value=1, required=False, label="Durée si absente du log (min)",
                                         help_text="Seulement si la durée n'a pas pu être lue.")


def log_import(request):
    form = LogImportForm(request.POST or None, request.FILES or None)
    results = []
    if request.method == "POST" and form.is_valid():
        files = request.FILES.getlist("logs")[:50]
        if not files:
            messages.error(request, "Ajoute au moins un fichier de log.")
        cd = form.cleaned_data
        clock = None  # next start time for blackbox sessions without a date
        for f in files:
            data = f.read()
            try:
                entries = logs.parse_all(f.name, data)
            except logs.LogError as e:
                results.append({"name": f.name, "error": str(e)})
                continue
            multi = len(entries) > 1
            for n, (r, digest) in enumerate(entries, 1):
                label = f"{f.name} · session {n}" if multi else f.name
                if r is None:
                    results.append({"name": label, "skipped": True})
                    continue
                dup = Flight.objects.filter(log_hash=digest).first()
                if dup:
                    results.append({"name": label, "flight": dup, "dup": True})
                    continue
                minutes = r["duration_min"] or cd["default_minutes"]
                if not minutes:
                    results.append({"name": label, "error": "durée absente du log : renseigne « durée si absente »"})
                    continue
                start, note = r["start"], ""
                if start is None and r["source"].startswith("Blackbox"):
                    if not cd["log_date"]:
                        results.append({"name": label, "error": "pas de date dans le log (contrôleur sans horloge) : "
                                                                "renseigne « date des vols si absente »"})
                        continue
                    if clock is None or clock.date() != cd["log_date"]:
                        clock = timezone.make_aware(datetime.combine(cd["log_date"], time(12, 0)))
                    start, note = clock, " Heure estimée (log sans horloge)."
                    clock = clock + timedelta(seconds=(r["seconds"] or minutes * 60) + 60)
                elif start is None:
                    note = " Date du log absente : date d'import utilisée, à corriger."
                loc = cd["location"] or (f"GPS {r['latitude']:.5f}, {r['longitude']:.5f}" if r["latitude"] else f"Import {r['source']}")
                flight = Flight(date=start or timezone.now(), aircraft=cd["aircraft"], duration_min=minutes,
                                location=loc[:200], latitude=r["latitude"], longitude=r["longitude"], category=cd["category"],
                                purpose=cd["purpose"], max_height_m=r["max_height_m"], max_distance_m=r["max_distance_m"],
                                max_speed_kmh=r.get("max_speed_kmh"), track=r.get("track") or [], log_hash=digest, notes=f"Importé depuis {label} ({r['source']}"
                                + (f", {r['seconds']} s" if r.get("seconds") else "") + ")." + note)
                if not multi:
                    f.seek(0)
                    flight.log_file.save(f.name, f, save=False)
                else:
                    seg_name = f"{f.name.rsplit('.', 1)[0]}_s{n}.bbl"
                    flight.log_file.save(seg_name, ContentFile(logs.segment(data, n - 1)), save=False)
                flight.save()
                results.append({"name": label, "flight": flight, "r": r})
        created = sum(1 for x in results if x.get("flight") and not x.get("dup"))
        if created:
            messages.success(request, f"{created} vol(s) ajouté(s) au carnet.")
    return render(request, "ops/log_import.html", {"form": form, "results": results})


def recency(request):
    today = timezone.localdate()
    since = timezone.now() - timedelta(days=RECENCY_DAYS)
    recent = Flight.objects.filter(date__gte=since)
    rows = []
    certs = {c.kind: c for c in Certificate.objects.all()}
    for kind, (label, cats) in CERT_SCOPES.items():
        qs = recent.filter(category__in=cats)
        agg = qs.aggregate(n=Count("id"), m=Sum("duration_min"))
        last = Flight.objects.filter(category__in=cats).aggregate(d=Max("date"))["d"]
        held = certs.get(kind)
        n = agg["n"] or 0
        rows.append({"label": label, "cert": held, "flights": n, "minutes": agg["m"] or 0, "last": last,
                     "ok": n >= RECENCY_FLIGHTS, "pct": min(100, round(n / RECENCY_FLIGHTS * 100))})
    by_kind = []
    for kind, label in Aircraft.Kind.choices:
        qs = recent.filter(aircraft__kind=kind)
        agg = qs.aggregate(n=Count("id"), m=Sum("duration_min"))
        last = Flight.objects.filter(aircraft__kind=kind).aggregate(d=Max("date"))["d"]
        if agg["n"] or last:
            by_kind.append({"label": label, "flights": agg["n"] or 0, "minutes": agg["m"] or 0, "last": last})
    months = []
    for i in range(11, -1, -1):
        first = (today.replace(day=1) - timedelta(days=30 * i)).replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        m = Flight.objects.filter(date__date__gte=first, date__date__lt=nxt).aggregate(m=Sum("duration_min"))["m"] or 0
        months.append({"label": first.strftime("%m/%y"), "minutes": m})
    peak = max((x["minutes"] for x in months), default=0) or 1
    for x in months:
        x["pct"] = round(x["minutes"] / peak * 100)
    return render(request, "ops/recency.html", {"rows": rows, "by_kind": by_kind, "months": months,
                                                "days": RECENCY_DAYS, "target": RECENCY_FLIGHTS})


def recency_alerts():
    """A certificate is held but no flight of that category in the last 90 days."""
    from django.urls import reverse

    out = []
    since = timezone.now() - timedelta(days=RECENCY_DAYS)
    held = set(Certificate.objects.values_list("kind", flat=True))
    if not Flight.objects.exists():
        return out
    for kind, (label, cats) in CERT_SCOPES.items():
        if kind in held and not Flight.objects.filter(category__in=cats, date__gte=since).exists():
            out.append({"level": "info", "category": "Récence", "url": reverse("ops:recency"),
                        "message": f"Aucun vol {label} depuis {RECENCY_DAYS} jours : prévoir un entraînement"})
    return out


def occurrence_alerts():
    from django.urls import reverse

    from .models import Occurrence

    out = []
    for o in Occurrence.objects.filter(reported=False).select_related("aircraft"):
        if o.mandatory:
            left = o.deadline - timezone.now()
            hours = int(left.total_seconds() // 3600)
            when = f"reste {hours} h" if hours > 0 else f"délai de 72 h dépassé de {-hours} h"
            out.append({"level": "danger", "category": "Événement", "url": reverse("ops:occurrence_edit", args=[o.pk]),
                        "message": f"{o} : déclaration obligatoire à l'autorité ({when})"})
    return out


def flight_after_save(flight, form):
    """Flight marked as incident without an occurrence report: offer one."""
    from django.urls import reverse

    if flight.incident and not flight.occurrences.exists():
        url = f"{reverse('ops:occurrence_create')}?flight={flight.pk}&aircraft={flight.aircraft_id}"
        return [format_html("Incident noté : <a href=\"{}\">rédiger le compte rendu d'événement</a>.", url)]
    return []

