"""Collect everything that needs the pilot's attention."""

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from . import config

from compliance.models import Certificate, Document, OperatorProfile
from fleet.models import Aircraft, Battery
from missions.models import MissionTask
from ops.models import MaintenancePlan


def _expiry(obj, label, url):
    d = obj.days_left
    if obj.expiry_state == "expired":
        return {"level": "danger", "category": "Conformité", "message": f"{label} expiré depuis {-d} j", "url": url}
    if obj.expiry_state == "soon":
        return {"level": "warning", "category": "Conformité", "message": f"{label} expire dans {d} j ({obj.expires_on:%d/%m/%Y})", "url": url}
    return None


def collect_alerts():
    alerts = []
    op = OperatorProfile.objects.filter(pk=1).first()
    if op and op.activity_end and op.activity_end <= timezone.localdate():
        alerts.append({"level": "danger", "category": "Entreprise",
                       "message": f"Activité déclarée cessée le {op.activity_end:%d/%m/%Y} (SIRET {op.siret or '?'}) : "
                                  "vérifier l'immatriculation avant de facturer",
                       "url": reverse("compliance:profile")})
    for c in Certificate.objects.exclude(expires_on=None):
        a = _expiry(c, str(c), reverse("compliance:certificate_edit", args=[c.pk]))
        if a:
            alerts.append(a)
    for doc in Document.objects.exclude(expires_on=None):
        a = _expiry(doc, f"{doc.get_category_display()} « {doc.title} »", reverse("compliance:document_edit", args=[doc.pk]))
        if a:
            alerts.append(a)

    active = Aircraft.objects.exclude(status=Aircraft.Status.RETIRED)
    for plan in MaintenancePlan.objects.filter(active=True, aircraft__in=active).select_related("aircraft"):
        st = plan.status()
        url = reverse("fleet:aircraft_detail", args=[plan.aircraft_id])
        if st["overdue"]:
            alerts.append({"level": "danger", "category": "Maintenance", "message": f"{plan} : échue ({st['details']})", "url": url})
        elif st["soon"]:
            alerts.append({"level": "warning", "category": "Maintenance", "message": f"{plan} : bientôt due ({st['details']})", "url": url})

    for ac in active.filter(status__in=[Aircraft.Status.GROUNDED, Aircraft.Status.CHECK]):
        alerts.append({"level": "danger" if ac.status == Aircraft.Status.GROUNDED else "warning",
                       "category": "Parc", "message": f"{ac} : {ac.get_status_display().lower()}",
                       "url": ac.get_absolute_url()})
    for ac in active.exclude(alphatango_expires_on=None):
        d = (ac.alphatango_expires_on - timezone.localdate()).days
        url = ac.get_absolute_url()
        if d < 0:
            alerts.append({"level": "danger", "category": "AlphaTango", "message": f"{ac} : enregistrement expiré depuis {-d} j", "url": url})
        elif d <= config.alert_days():
            alerts.append({"level": "warning", "category": "AlphaTango",
                           "message": f"{ac} : enregistrement à renouveler dans {d} j ({ac.alphatango_expires_on:%d/%m/%Y})", "url": url})

    for ac in active.filter(mtow_g__gte=800):
        if not ac.registration_number:
            alerts.append({"level": "warning", "category": "Parc", "message": f"{ac} : ≥ 800 g sans n° d'enregistrement AlphaTango",
                           "url": reverse("fleet:aircraft_edit", args=[ac.pk])})
        if not ac.electronic_signal and ac.kind != Aircraft.Kind.FPV_DIY:
            alerts.append({"level": "warning", "category": "Parc", "message": f"{ac} : ≥ 800 g, signalement électronique / Remote ID non coché",
                           "url": reverse("fleet:aircraft_edit", args=[ac.pk])})

    for b in Battery.objects.filter(status=Battery.Status.PUFFED):
        alerts.append({"level": "danger", "category": "Batteries", "message": f"Batterie {b.label} gonflée : à recycler",
                       "url": reverse("fleet:battery_edit", args=[b.pk])})
    for b in Battery.objects.filter(status=Battery.Status.OK):
        if b.cycles >= config.battery_cycles():
            alerts.append({"level": "warning", "category": "Batteries", "message": f"Batterie {b.label} : {b.cycles} cycles",
                           "url": reverse("fleet:battery_edit", args=[b.pk])})

    today = timezone.localdate()
    open_tasks = (MissionTask.objects
                  .filter(mission__status__in=["draft", "preparing", "ready"], mission__start_date__gte=today,
                          status__in=["todo", "requested"])
                  .exclude(due_date=None).select_related("mission"))
    for t in open_tasks:
        d = (t.due_date - today).days
        url = t.mission.get_absolute_url()
        if d < 0:
            alerts.append({"level": "danger", "category": "Mission",
                           "message": f"{t.mission.reference} : « {t.label} » en retard de {-d} j", "url": url})
        elif d <= 7:
            alerts.append({"level": "warning", "category": "Mission",
                           "message": f"{t.mission.reference} : « {t.label} » avant le {t.due_date:%d/%m}", "url": url})

    from billing.compta import alerts as billing_alerts
    from ops.views import occurrence_alerts, recency_alerts

    from studio.views import studio_alerts

    alerts += billing_alerts() + occurrence_alerts() + recency_alerts() + studio_alerts()
    alerts.sort(key=lambda a: (a["level"] != "danger", a["category"]))
    return alerts
