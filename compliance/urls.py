from django.contrib import messages
from django.forms import modelform_factory
from django.shortcuts import redirect, render
from django.urls import path

from core.crud import Crud, formfield_callback

from . import extract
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
    fields=["file", "category", "title", "reference", "aircraft", "issued_on", "expires_on", "notes"],
    columns=[("Titre", "title"), ("Catégorie", "category"), ("Référence", "reference"), ("Aéronefs", "aircraft"),
             ("Expire le", "expires_on"), ("Jours restants", "days_left")],
    title="Documents & conformité", search=["title", "reference", "notes"], filters=["category"],
    after_save=lambda doc, form: read_pdf(doc, form),
)


def read_pdf(doc, form):
    """On a new PDF, read AlphaTango fields (model, UAS-FR / FRA number, dates) and fill the document."""
    msgs = []
    if "file" in form.changed_data and doc.file and doc.file.name.lower().endswith(".pdf"):
        data = extract.parse_alphatango(extract.extract_text(doc.file))
        if data:
            msgs = extract.apply_to_document(doc, data)
        else:
            msgs = ["PDF non reconnu comme document AlphaTango (ou PDF scanné sans texte) : champs à remplir à la main."]
    if not doc.title:
        doc.title = (doc.file.name.rsplit("/", 1)[-1] if doc.file else "Document")[:200]
        doc.save(update_fields=["title"])
    return msgs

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
