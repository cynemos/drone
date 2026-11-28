from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils import timezone
from django.views.decorators.http import require_POST

from compliance.models import Certificate, OperatorProfile
from core.crud import Crud, formfield_callback

from studio.models import TimeEntry

from . import rules
from .models import Mission, MissionTask, PreflightItem

app_name = "missions"

MISSION_FIELDS = ["title", "client", "status", "start_date", "end_date", "time_window", "address", "commune",
                  "latitude", "longitude", "radius_m", "max_height_m", "category", "aircraft",
                  "populated_area", "near_aerodrome", "restricted_zone", "private_property", "night", "over_people",
                  "risk_ground", "risk_air", "mitigations", "notes"]


class MissionForm(forms.ModelForm):
    class Meta:
        model = Mission
        fields = MISSION_FIELDS
        formfield_callback = formfield_callback


mission_crud = Crud(
    Mission, "mission", fields=MISSION_FIELDS, form_class=MissionForm,
    columns=[("Réf.", "reference"), ("Intitulé", "title"), ("Client", "client"), ("Début", "start_date"),
             ("Commune", "commune"), ("Catégorie", "category"), ("Statut", "status")],
    title="Missions", icon="map", search=["reference", "title", "client", "commune", "address"], filters=["status", "category"],
    detail_url="missions:mission_detail",
    fieldsets=[("Mission", ["title", "client", "status", "category", "aircraft"]),
               ("Date & lieu", ["start_date", "end_date", "time_window", "address", "commune", "latitude", "longitude",
                                "radius_m", "max_height_m"]),
               ("Situation du site (génère les démarches)", ["populated_area", "near_aerodrome", "restricted_zone",
                                                              "private_property", "night", "over_people"]),
               ("Analyse de risques", ["risk_ground", "risk_air", "mitigations"]), ("Notes", ["notes"])],
)


class TaskForm(forms.ModelForm):
    class Meta:
        model = MissionTask
        fields = ["status", "reference", "due_date", "file"]
        formfield_callback = formfield_callback


def mission_detail(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    rules.generate_tasks(m)
    rules.generate_preflight(m)
    done, total = m.progress()
    return render(request, "missions/mission_detail.html", {
        "m": m, "tasks": m.tasks.all(), "preflight": m.preflight.all(), "checks": rules.auto_checks(m),
        "flights": m.flights.select_related("aircraft"), "done": done, "total": total,
        "task_statuses": MissionTask.Status.choices,
        "quotes": m.quotes.prefetch_related("lines"), "invoices": m.invoices.prefetch_related("lines"),
        "expenses": m.expenses.all(), "time_tasks": TimeEntry.Task.choices,
    })


@require_POST
def task_update(request, pk):
    task = get_object_or_404(MissionTask, pk=pk)
    form = TaskForm(request.POST, request.FILES, instance=task)
    if form.is_valid():
        form.save()
    if request.htmx:
        return render(request, "missions/_task_row.html", {"t": task, "task_statuses": MissionTask.Status.choices})
    return redirect(task.mission)


@require_POST
def task_add(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    label = request.POST.get("label", "").strip()
    if label:
        MissionTask.objects.create(mission=m, label=label[:255], order=500)
    return redirect(m)


@require_POST
def preflight_toggle(request, pk):
    item = get_object_or_404(PreflightItem, pk=pk)
    item.checked = not item.checked
    item.checked_at = timezone.now() if item.checked else None
    item.save()
    return render(request, "missions/_preflight_item.html", {"p": item})


@require_POST
def preflight_reset(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    m.preflight.update(checked=False, checked_at=None)
    messages.info(request, "Checklist pré-vol remise à zéro.")
    return redirect(m)


def mission_print(request, pk):
    m = get_object_or_404(Mission, pk=pk)
    rules.generate_tasks(m)
    return render(request, "missions/mission_print.html", {
        "m": m, "op": OperatorProfile.get(), "tasks": m.tasks.exclude(status=MissionTask.Status.NA),
        "checks": rules.auto_checks(m), "certs": Certificate.objects.all(), "now": timezone.now(),
    })


def mission_weather(request, pk):
    from . import weather

    m = get_object_or_404(Mission, pk=pk)
    return render(request, "missions/_weather.html", {"wx": weather.forecast(m)})


urlpatterns = [
    path("mission/<int:pk>/", mission_detail, name="mission_detail"),
    path("mission/<int:pk>/meteo/", mission_weather, name="mission_weather"),
    path("mission/<int:pk>/dossier/", mission_print, name="mission_print"),
    path("mission/<int:pk>/tache/", task_add, name="task_add"),
    path("mission/<int:pk>/prevol/raz/", preflight_reset, name="preflight_reset"),
    path("tache/<int:pk>/", task_update, name="task_update"),
    path("prevol/<int:pk>/", preflight_toggle, name="preflight_toggle"),
    *mission_crud.urls(app_name),
]
