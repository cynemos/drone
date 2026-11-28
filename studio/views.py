from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.mail import EmailMessage

from core import config
from django.db import transaction
from django.db.models import Sum
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing.models import Client, EmailLog, FiscalSettings, Interaction, Invoice, InvoiceLine
from core.crud import formfield_callback
from missions.models import Mission

from .models import Deliverable, TimeEntry

DeliverableForm = modelform_factory(Deliverable, fields=["title", "kind", "version", "status", "due_date", "delivery_url",
                                                         "specs", "notes"], formfield_callback=formfield_callback)
TimeForm = modelform_factory(TimeEntry, fields=["task", "deliverable", "date", "minutes", "billable", "note"],
                             formfield_callback=formfield_callback)


def mission_client(m):
    return Client.objects.filter(name__iexact=m.client).first() if m.client else None


def board(request):
    """All deliverables by status + post-production time this month."""
    items = Deliverable.objects.select_related("mission").exclude(status=Deliverable.Status.APPROVED, approved_at__lt=timezone.now() - timedelta(days=30))
    cols = [(val, label, [d for d in items if d.status == val]) for val, label in Deliverable.Status.choices]
    today = timezone.localdate()
    month = TimeEntry.objects.filter(date__year=today.year, date__month=today.month)
    per_task = defaultdict(int)
    for t in month:
        per_task[t.get_task_display()] += t.minutes
    running = TimeEntry.objects.filter(started_at__isnull=False).select_related("mission")
    unbilled = (TimeEntry.objects.filter(billable=True, invoice__isnull=True, minutes__gt=0)
                .values("mission__pk", "mission__reference", "mission__title").annotate(m=Sum("minutes")))
    return render(request, "studio/board.html", {
        "cols": cols, "month_minutes": sum(per_task.values()), "per_task": sorted(per_task.items(), key=lambda kv: -kv[1]),
        "running": running, "unbilled": unbilled, "rate": FiscalSettings.get().hourly_rate})


def deliverable_edit(request, mission_pk=None, pk=None):
    obj = get_object_or_404(Deliverable, pk=pk) if pk else Deliverable(mission=get_object_or_404(Mission, pk=mission_pk))
    form = DeliverableForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        d = form.save()
        messages.success(request, f"Livrable « {d} » enregistré.")
        return redirect(d)
    return render(request, "studio/deliverable_form.html", {"form": form, "object": obj, "mission": obj.mission})


@require_POST
def deliverable_delete(request, pk):
    d = get_object_or_404(Deliverable, pk=pk)
    url = d.get_absolute_url()
    d.delete()
    messages.success(request, "Livrable supprimé.")
    return redirect(url)


@require_POST
def deliverable_status(request, pk):
    d = get_object_or_404(Deliverable, pk=pk)
    st = request.POST.get("status")
    if st in Deliverable.Status.values:
        d.status = st
        if st == Deliverable.Status.APPROVED and not d.approved_at:
            d.approved_at = timezone.now()
        d.save(update_fields=["status", "approved_at"])
    if request.POST.get("new_version"):
        d.version += 1
        d.status = Deliverable.Status.PROGRESS
        d.approved_at = None
        d.save(update_fields=["version", "status", "approved_at"])
    return redirect(d)


class SendForm(forms.Form):
    to = forms.EmailField(label="Destinataire")
    subject = forms.CharField(label="Objet", max_length=250)
    body = forms.CharField(label="Message", widget=forms.Textarea(attrs={"rows": 10}))


def deliverable_send(request, pk):
    from billing import mailer

    d = get_object_or_404(Deliverable.objects.select_related("mission"), pk=pk)
    client = mission_client(d.mission)
    link = request.build_absolute_uri(d.get_public_url())
    hello = f"Bonjour{(' ' + client.contact) if client and client.contact else ''},"
    body = (f"{hello}\n\nVoici « {d.title} » (version {d.version}) pour « {d.mission.title} ».\n\n"
            f"Visionnage, téléchargement et validation :\n{link}\n\n"
            f"Vous pouvez valider la livraison ou m'indiquer vos retours directement sur cette page.\n\n{mailer.signature()}")
    form = SendForm(request.POST or None, initial={"to": client.email if client else "",
                                                   "subject": f"Livraison : {d.title} v{d.version}", "body": body})
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        ok, err = True, ""
        try:
            EmailMessage(cd["subject"], cd["body"], config.from_email(), [cd["to"]], bcc=config.bcc(),
                         reply_to=config.reply_to()).send()
        except Exception as e:
            ok, err = False, str(e)[:300]
        EmailLog.objects.create(kind=EmailLog.Kind.DELIVERABLE, client=client, to=cd["to"], subject=cd["subject"][:250],
                                ok=ok, error=err)
        if ok:
            d.status, d.sent_at = Deliverable.Status.SENT, timezone.now()
            d.save(update_fields=["status", "sent_at"])
        (messages.success if ok else messages.error)(request, "Livraison envoyée." if ok else f"Échec de l'envoi : {err}")
        return redirect(d)
    return render(request, "studio/send.html", {"form": form, "d": d, "link": link, "configured": mailer.configured()})


@login_not_required
def public_deliverable(request, token):
    d = get_object_or_404(Deliverable.objects.select_related("mission"), token=token)
    if request.method == "POST" and d.status in (Deliverable.Status.SENT, Deliverable.Status.PROGRESS, Deliverable.Status.CHANGES):
        name = request.POST.get("name", "").strip()[:150]
        comment = request.POST.get("comment", "").strip()[:4000]
        action = request.POST.get("action")
        if action == "approve" and name:
            d.status, d.approved_at, d.approved_by = Deliverable.Status.APPROVED, timezone.now(), name
            d.client_feedback = (d.client_feedback + "\n" if d.client_feedback else "") + (comment and f"v{d.version} (validé) : {comment}")
        elif action == "changes" and comment:
            d.status = Deliverable.Status.CHANGES
            d.client_feedback = (d.client_feedback + "\n" if d.client_feedback else "") + f"v{d.version} · {timezone.localdate():%d/%m/%Y} · {name or 'client'} : {comment}"
        else:
            return render(request, "studio/public_deliverable.html", {"d": d, "error": "Indiquez votre nom (et vos retours pour une demande de modification)."})
        d.save(update_fields=["status", "approved_at", "approved_by", "client_feedback"])
        client = mission_client(d.mission)
        if client:
            Interaction.objects.create(client=client, kind=Interaction.Kind.NOTE,
                                       summary=f"Livrable « {d} » {'validé par ' + name if action == 'approve' else 'retours : ' + comment}"[:2000])
        return redirect(request.path)
    return render(request, "studio/public_deliverable.html", {"d": d})


# ------------------------------------------------------------------ time tracking

@require_POST
def time_add(request, mission_pk):
    m = get_object_or_404(Mission, pk=mission_pk)
    data = request.POST.copy()
    if not data.get("minutes"):
        data["minutes"] = "0"
    if not data.get("start") and data["minutes"] == "0":
        messages.error(request, "Indique une durée, ou lance le chrono.")
        return redirect(reverse("missions:mission_detail", args=[m.pk]) + "#production")
    form = TimeForm(data)
    if form.is_valid():
        t = form.save(commit=False)
        t.mission = m
        if request.POST.get("start"):
            t.minutes, t.started_at = 0, timezone.now()
        t.save()
        messages.success(request, "Chrono lancé." if t.running else f"{t.minutes} min ajoutées.")
    else:
        messages.error(request, "Saisie de temps invalide.")
    return redirect(reverse("missions:mission_detail", args=[m.pk]) + "#production")


@require_POST
def time_stop(request, pk):
    t = get_object_or_404(TimeEntry, pk=pk)
    t.stop()
    messages.success(request, f"Chrono arrêté : {t.minutes} min.")
    return redirect(request.POST.get("next") or reverse("missions:mission_detail", args=[t.mission_id]) + "#production")


@require_POST
def time_delete(request, pk):
    t = get_object_or_404(TimeEntry, pk=pk)
    if t.invoice_id:
        messages.error(request, "Temps déjà facturé : conservé.")
    else:
        t.delete()
    return redirect(reverse("missions:mission_detail", args=[t.mission_id]) + "#production")


@require_POST
def time_invoice(request, mission_pk):
    """Draft invoice from billable, not yet invoiced time, one line per task, at the hourly rate."""
    m = get_object_or_404(Mission, pk=mission_pk)
    for t in m.time_entries.filter(started_at__isnull=False):
        t.stop()
    entries = list(m.time_entries.filter(billable=True, invoice__isnull=True, minutes__gt=0))
    client = mission_client(m)
    if not entries:
        messages.error(request, "Aucun temps facturable à facturer.")
        return redirect(m)
    if not client:
        messages.error(request, "Client de la mission introuvable dans « Clients » (même nom requis).")
        return redirect(m)
    fs = FiscalSettings.get()
    per_task = defaultdict(int)
    for t in entries:
        per_task[t.task] += t.minutes
    with transaction.atomic():
        inv = Invoice.objects.create(client=client, mission=m, subject=f"Post-production · {m.title}"[:200])
        for i, (task, minutes) in enumerate(sorted(per_task.items()), 1):
            InvoiceLine.objects.create(invoice=inv, position=i, description=f"{TimeEntry.Task(task).label} · {m.reference}",
                                       quantity=(Decimal(minutes) / 60).quantize(Decimal("0.01")), unit="hour",
                                       unit_price=fs.hourly_rate, vat_rate=fs.default_vat_rate if inv.vat_applies else 0)
        TimeEntry.objects.filter(pk__in=[t.pk for t in entries]).update(invoice=inv)
    messages.success(request, f"Facture brouillon créée : {sum(per_task.values()) / 60:.2f} h à {fs.hourly_rate} €/h.")
    return redirect(inv)


def studio_alerts():
    out = []
    today = timezone.localdate()
    for d in Deliverable.objects.exclude(status=Deliverable.Status.APPROVED).filter(due_date__isnull=False).select_related("mission"):
        left = (d.due_date - today).days
        if left < 0:
            out.append({"level": "danger", "category": "Livraison", "url": d.get_absolute_url(),
                        "message": f"{d} ({d.mission.reference}) : livraison en retard de {-left} j"})
        elif left <= 3:
            out.append({"level": "warning", "category": "Livraison", "url": d.get_absolute_url(),
                        "message": f"{d} ({d.mission.reference}) : à livrer {'aujourd’hui' if not left else f'dans {left} j'}"})
    for d in Deliverable.objects.filter(status=Deliverable.Status.CHANGES).select_related("mission"):
        out.append({"level": "info", "category": "Livraison", "url": d.get_absolute_url(),
                    "message": f"{d} ({d.mission.reference}) : retours du client à intégrer"})
    for t in TimeEntry.objects.filter(started_at__lt=timezone.now() - timedelta(hours=10)).select_related("mission"):
        out.append({"level": "info", "category": "Chrono", "url": reverse("studio:board"),
                    "message": f"Chrono {t.get_task_display()} ({t.mission.reference}) lancé depuis plus de 10 h"})
    return out
