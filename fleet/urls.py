import difflib

from django import forms
from django.shortcuts import get_object_or_404, render
from django.urls import path

from core.crud import Crud, formfield_callback
from ops.models import Flight

from .models import Aircraft, Battery, Component, Equipment, FirmwareRecord

app_name = "fleet"


class FirmwareForm(forms.ModelForm):
    class Meta:
        model = FirmwareRecord
        fields = ["aircraft", "component", "target", "version", "date", "target_name", "config_dump", "notes"]
        formfield_callback = formfield_callback
        widgets = {"config_dump": forms.Textarea(attrs={"rows": 12, "class": "mono"})}


aircraft_crud = Crud(
    Aircraft, "aircraft",
    fields=["name", "kind", "manufacturer", "model", "serial_number", "class_mark", "mtow_g", "registration_number",
            "remote_id", "electronic_signal", "status", "purchase_date", "purchase_price",
            "initial_flight_minutes", "initial_flights", "photo", "notes"],
    columns=[("Nom", "name"), ("Type", "kind"), ("Modèle", "model"), ("Classe", "class_mark"),
             ("Masse (g)", "mtow_g"), ("Heures", "total_hours_display"), ("Vols", "total_flights"), ("Statut", "status")],
    title="Aéronefs", search=["name", "model", "serial_number", "registration_number"], filters=["kind", "status"],
    detail_url="fleet:aircraft_detail",
)
component_crud = Crud(
    Component, "component",
    fields=["aircraft", "category", "brand", "reference", "serial_number", "quantity", "supplier", "url", "price",
            "installed_on", "notes"],
    columns=[("Composant", "category"), ("Marque", "brand"), ("Référence", "reference"), ("Monté sur", "aircraft"),
             ("Qté", "quantity"), ("Prix €", "price"), ("Fournisseur", "supplier")],
    title="Composants & pièces", search=["reference", "brand", "supplier", "serial_number"], filters=["aircraft", "category"],
)
firmware_crud = Crud(
    FirmwareRecord, "firmware", fields=FirmwareForm.Meta.fields, form_class=FirmwareForm,
    columns=[("Date", "date"), ("Aéronef", "aircraft"), ("Cible", "target"), ("Version", "version"), ("Board", "target_name")],
    title="Firmwares", search=["version", "target_name", "notes"], filters=["aircraft", "target"],
    detail_url="fleet:firmware_detail",
)
battery_crud = Crud(
    Battery, "battery",
    fields=["label", "brand", "chemistry", "cells", "capacity_mah", "connector", "compatible_aircraft", "purchase_date",
            "initial_cycles", "internal_resistance_mohm", "status", "notes"],
    columns=[("ID", "label"), ("Marque", "brand"), ("Chimie", "chemistry"), ("S", "cells"), ("mAh", "capacity_mah"),
             ("Cycles", "cycles"), ("RI mΩ", "internal_resistance_mohm"), ("État", "status")],
    title="Batteries", search=["label", "brand"], filters=["chemistry", "status"],
)
equipment_crud = Crud(
    Equipment, "equipment",
    fields=["name", "kind", "brand", "model", "serial_number", "firmware_version", "purchase_date", "notes"],
    columns=[("Nom", "name"), ("Type", "kind"), ("Marque", "brand"), ("Modèle", "model"), ("Firmware", "firmware_version")],
    title="Radios, lunettes & équipements", search=["name", "brand", "model"], filters=["kind"],
)


def aircraft_detail(request, pk):
    ac = get_object_or_404(Aircraft, pk=pk)
    plans = [(p, p.status()) for p in ac.maintenance_plans.filter(active=True)]
    return render(request, "fleet/aircraft_detail.html", {
        "ac": ac,
        "components": ac.components.all(),
        "firmware": ac.latest_firmware(),
        "batteries": ac.batteries.all(),
        "flights": Flight.objects.filter(aircraft=ac).prefetch_related("batteries")[:10],
        "plans": plans,
        "records": ac.maintenance_records.all()[:10],
        "documents": ac.documents.all(),
        "bom_total": sum((c.price or 0) * c.quantity for c in ac.components.all()),
    })


def firmware_detail(request, pk):
    fw = get_object_or_404(FirmwareRecord.objects.select_related("aircraft"), pk=pk)
    prev = fw.previous()
    diff = None
    if prev and (prev.config_dump or fw.config_dump):
        diff = "\n".join(difflib.unified_diff(
            prev.config_dump.splitlines(), fw.config_dump.splitlines(),
            fromfile=f"{prev.version} ({prev.date:%d/%m/%Y})", tofile=f"{fw.version} ({fw.date:%d/%m/%Y})", lineterm="",
        ))
    history = FirmwareRecord.objects.filter(aircraft=fw.aircraft, target=fw.target)
    return render(request, "fleet/firmware_detail.html", {"fw": fw, "prev": prev, "diff": diff, "history": history})


urlpatterns = [
    path("aircraft/<int:pk>/", aircraft_detail, name="aircraft_detail"),
    path("firmware/<int:pk>/", firmware_detail, name="firmware_detail"),
    *aircraft_crud.urls(app_name),
    *component_crud.urls(app_name),
    *firmware_crud.urls(app_name),
    *battery_crud.urls(app_name),
    *equipment_crud.urls(app_name),
]
