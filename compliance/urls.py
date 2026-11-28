from django.contrib import messages
from django.forms import modelform_factory
from django.shortcuts import redirect, render
from django.urls import path

from core.crud import Crud, formfield_callback

from .models import Certificate, Document, OperatorProfile

app_name = "compliance"

certificate_crud = Crud(
    Certificate, "certificate",
    fields=["kind", "number", "issuer", "issued_on", "expires_on", "file", "notes"],
    columns=[("Titre", "kind"), ("Numéro", "number"), ("Délivré par", "issuer"), ("Délivré le", "issued_on"),
             ("Expire le", "expires_on"), ("Jours restants", "days_left")],
    title="Certificats télépilote", search=["number", "issuer"], filters=["kind"],
)
document_crud = Crud(
    Document, "document",
    fields=["title", "category", "reference", "aircraft", "issued_on", "expires_on", "file", "notes"],
    columns=[("Titre", "title"), ("Catégorie", "category"), ("Référence", "reference"), ("Aéronefs", "aircraft"),
             ("Expire le", "expires_on"), ("Jours restants", "days_left")],
    title="Documents & conformité", search=["title", "reference", "notes"], filters=["category"],
)

ProfileForm = modelform_factory(OperatorProfile, exclude=[], formfield_callback=formfield_callback)


def profile(request):
    obj = OperatorProfile.get()
    form = ProfileForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profil exploitant enregistré.")
        return redirect("compliance:profile")
    return render(request, "core/crud_form.html", {
        "form": form, "object": obj, "title": "Profil exploitant", "verbose": "profil exploitant", "list_url": "/",
    })


urlpatterns = [path("profil/", profile, name="profile"), *certificate_crud.urls(app_name), *document_crud.urls(app_name)]
