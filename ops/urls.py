from django import forms
from django.urls import path

from core.crud import Crud, formfield_callback
from fleet.models import Battery

from .models import Flight, MaintenancePlan, MaintenanceRecord

app_name = "ops"

FLIGHT_FIELDS = ["date", "aircraft", "batteries", "duration_min", "location", "latitude", "longitude", "category",
                 "purpose", "mission", "client", "max_height_m", "incident", "log_file", "notes"]


class FlightForm(forms.ModelForm):
    class Meta:
        model = Flight
        fields = FLIGHT_FIELDS
        formfield_callback = formfield_callback

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        usable = Battery.objects.exclude(status__in=[Battery.Status.PUFFED, Battery.Status.RETIRED])
        if self.instance.pk:
            usable = usable | self.instance.batteries.all()
        self.fields["batteries"].queryset = usable.distinct()


flight_crud = Crud(
    Flight, "flight", fields=FLIGHT_FIELDS, form_class=FlightForm,
    columns=[("Date", "date"), ("Aéronef", "aircraft"), ("Durée min", "duration_min"), ("Lieu", "location"),
             ("Catégorie", "category"), ("Nature", "purpose"), ("Client", "client"), ("Incident", "incident")],
    title="Carnet de vol", icon="log", search=["location", "client", "notes"], filters=["aircraft", "category", "purpose"],
    queryset_hook=lambda qs: qs.select_related("aircraft"),
    fieldsets=[("Vol", ["date", "aircraft", "duration_min", "category", "purpose", "max_height_m", "incident"]),
               ("Lieu & mission", ["location", "latitude", "longitude", "mission", "client"]),
               ("Batteries", ["batteries"]), ("Log & notes", ["log_file", "notes"])],
)
plan_crud = Crud(
    MaintenancePlan, "plan",
    fields=["aircraft", "title", "description", "interval_hours", "interval_flights", "interval_days", "active"],
    columns=[("Aéronef", "aircraft"), ("Tâche", "title"), ("Heures", "interval_hours"), ("Vols", "interval_flights"),
             ("Jours", "interval_days"), ("Active", "active")],
    title="Plans de maintenance", icon="calendar", search=["title"], filters=["aircraft"],
)
record_crud = Crud(
    MaintenanceRecord, "maintenance",
    fields=["aircraft", "plan", "date", "kind", "description", "parts_replaced", "cost", "new_status"],
    columns=[("Date", "date"), ("Aéronef", "aircraft"), ("Type", "kind"), ("Plan", "plan.title"),
             ("Travaux", "description"), ("Coût €", "cost")],
    title="Journal de maintenance", icon="wrench", search=["description", "parts_replaced"], filters=["aircraft", "kind"],
    queryset_hook=lambda qs: qs.select_related("aircraft", "plan"),
)

urlpatterns = [*flight_crud.urls(app_name), *plan_crud.urls(app_name), *record_crud.urls(app_name)]
