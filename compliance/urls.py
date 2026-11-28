from django import forms
from django.contrib import messages
from django.forms import modelform_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path

from core.crud import Crud, formfield_callback

from . import extract
from .models import Certificate, Document, OperatorProfile

app_name = "compliance"


# ------------------------------------------------------------------ PDF hooks

def read_document_pdf(doc, form):
    msgs = []
    if "file" in form.changed_data and doc.file and doc.file.name.lower().endswith(".pdf"):
        doc_type, data = extract.read(extract.extract_text(doc.file))
        if data and doc_type != "certificate":
            msgs = extract.apply_document(doc, doc_type, data)
        elif doc_type == "certificate":
            msgs = ["Ce PDF est un certificat télépilote : ajoute-le plutôt dans Certificats (ou via « Importer des PDF »)."]
        else:
            msgs = ["PDF non reconnu (ou scan sans texte) : champs à remplir à la main."]
    if not doc.title:
        doc.title = (doc.file.name.rsplit("/", 1)[-1] if doc.file else "Document")[:200]
        doc.save(update_fields=["title"])
    return msgs


def read_certificate_pdf(cert, form):
    if "file" not in form.changed_data or not cert.file or not cert.file.name.lower().endswith(".pdf"):
        return []
    doc_type, data = extract.read(extract.extract_text(cert.file))
    if doc_type != "certificate" or not data:
        return ["PDF non reconnu comme titre de télépilote (ou scan sans texte) : champs à remplir à la main."]
    return extract.apply_certificate(cert, data)


class CertificateForm(forms.ModelForm):
    class Meta:
        model = Certificate
        fields = ["file", "kind", "number", "issuer", "issued_on", "expires_on", "notes"]
        formfield_callback = formfield_callback

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].required = False
        self.fields["file"].help_text = "Dépose le PDF : type, n° FRA-RP, organisme et dates sont lus automatiquement"

    def clean(self):
        data = super().clean()
        if not data.get("kind"):
            if data.get("file"):
                data["kind"] = Certificate.Kind.OTHER  # replaced by the type read in the PDF
            else:
                self.add_error("kind", "Choisis le type ou joins le PDF du certificat.")
        return data


certificate_crud = Crud(
    Certificate, "certificate", form_class=CertificateForm, after_save=read_certificate_pdf,
    fields=CertificateForm.Meta.fields,
    fieldsets=[("Fichier", ["file"]), ("Titre", ["kind", "number", "issuer"]), ("Validité", ["issued_on", "expires_on"]),
               ("Notes", ["notes"])],
    columns=[("Titre", "kind"), ("Numéro", "number"), ("Délivré par", "issuer"), ("Délivré le", "issued_on"),
             ("Expire le", "expires_on"), ("Fichier", "file")],
    title="Certificats télépilote", search=["number", "issuer"], filters=["kind"], detail=True,
    icon="badge",
)
document_crud = Crud(
    Document, "document", after_save=read_document_pdf,
    fields=["file", "category", "title", "reference", "aircraft", "issued_on", "expires_on", "notes"],
    fieldsets=[("Fichier", ["file"]), ("Document", ["category", "title", "reference"]),
               ("Validité", ["issued_on", "expires_on"]), ("Aéronefs concernés", ["aircraft"]), ("Notes", ["notes"])],
    columns=[("Titre", "title"), ("Catégorie", "category"), ("Référence", "reference"), ("Aéronefs", "aircraft"),
             ("Expire le", "expires_on"), ("Fichier", "file")],
    title="Documents & conformité", search=["title", "reference", "notes"], filters=["category"], detail=True,
    icon="file",
)


# ------------------------------------------------------------------ smart import

def smart_import(request):
    results = []
    if request.method == "POST":
        for f in request.FILES.getlist("pdfs")[:20]:
            if not f.name.lower().endswith(".pdf"):
                results.append({"ok": False, "messages": [f"« {f.name} » ignoré : ce n'est pas un PDF."]})
                continue
            record, msgs = extract.import_pdf(f)
            results.append({"ok": record is not None, "record": record, "messages": msgs,
                            "url": record.get_detail_url() if record else None})
    return render(request, "compliance/import.html", {"results": results})


# ------------------------------------------------------------------ profile

ProfileForm = modelform_factory(OperatorProfile, exclude=[], formfield_callback=formfield_callback)
PROFILE_SETS = [
    ("Identité", ["trade_name", "legal_name", "pilot_name"]),
    ("Entreprise", ["siret", "siren", "naf", "activity_description", "activity_start", "activity_end"]),
    ("Exploitant UAS (AlphaTango)", ["operator_number", "operator_registered_on", "operator_expires_on", "sts_declaration"]),
    ("Coordonnées", ["address", "phone", "email", "website"]),
]


def profile(request):
    obj = OperatorProfile.get()
    pdf = request.FILES.get("pdf")
    if request.method == "POST" and pdf:
        record, msgs = extract.import_pdf(pdf)
        for m in msgs:
            (messages.success if record else messages.error)(request, m)
        return redirect("compliance:profile")
    form = ProfileForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profil exploitant enregistré.")
        return redirect("compliance:profile")
    sets = [(t, [form[f] for f in fs]) for t, fs in PROFILE_SETS]
    return render(request, "compliance/profile.html", {"form": form, "object": obj, "sets": sets,
                                                       "docs": Document.objects.filter(category__in=["operator", "company"])})


urlpatterns = [
    path("profil/", profile, name="profile"),
    path("importer/", smart_import, name="import"),
    *certificate_crud.urls(app_name),
    *document_crud.urls(app_name),
]
