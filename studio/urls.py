from django.urls import path

from . import views as v

app_name = "studio"

urlpatterns = [
    path("", v.board, name="board"),
    path("mission/<int:mission_pk>/livrable/", v.deliverable_edit, name="deliverable_create"),
    path("livrable/<int:pk>/", v.deliverable_edit, name="deliverable_edit"),
    path("livrable/<int:pk>/statut/", v.deliverable_status, name="deliverable_status"),
    path("livrable/<int:pk>/envoyer/", v.deliverable_send, name="deliverable_send"),
    path("livrable/<int:pk>/supprimer/", v.deliverable_delete, name="deliverable_delete"),
    path("mission/<int:mission_pk>/temps/", v.time_add, name="time_add"),
    path("mission/<int:mission_pk>/facturer-temps/", v.time_invoice, name="time_invoice"),
    path("temps/<int:pk>/stop/", v.time_stop, name="time_stop"),
    path("temps/<int:pk>/supprimer/", v.time_delete, name="time_delete"),
]
