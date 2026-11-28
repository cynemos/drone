from django import forms
from django.contrib import messages
from django.forms import modelform_factory
from django.shortcuts import redirect, render
from django.urls import path

from core.crud import Crud, formfield_callback

from . import extract
from .models import Certificate, Document, OperatorProfile

app_name = "compliance"

def read_certificate_pdf(cert, form):
    """On a new PDF, read the pilot title (type, number, issuer, dates) and fill the empty fields."""
    if "file" not in form.changed_data or not cert.file or not cert.file.name.lower().endswith(".pdf"):
        return []
    data = extract.parse_certificate(extract.extract_text(cert.file))
    if not data:
        return ["PDF non reconnu (ou PDF scanné sans texte) : champs à remplir à la main."]
    return extract.apply_to_certificate(cert, data)


class CertificateForm(forms.ModelForm):
    class Meta:
        model = Certificate
        fields = ["file", "kind", "number", "issuer", "issued_on", "expires_on", "notes"]
        formfield_callback = formfield_callback

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].required = False  # filled from the PDF when left empty
        self.fields["file"].help_text = "PDF du certificat : type, numéro, organisme et dates sont lus automatiquement"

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
        text = extract.extract_text(doc.file)
        data = extract.parse_alphatango(text)
        if data:
            msgs = extract.apply_to_document(doc, data)
            msgs += extract.apply_to_profile(extract.parse_operator(text))  # FRA n°, raison sociale… (empty fields only)
        else:
            msgs = ["PDF non reconnu comme document AlphaTango (ou PDF scanné sans texte) : champs à remplir à la main."]
    if not doc.title:
        doc.title = (doc.file.name.rsplit("/", 1)[-1] if doc.file else "Document")[:200]
        doc.save(update_fields=["title"])
    return msgs

ProfileForm = modelform_factory(OperatorProfile, exclude=[], formfield_callback=formfield_callback)


def profile(request):
    obj = OperatorProfile.get()
    pdf = request.FILES.get("pdf")
    if request.method == "POST" and pdf:
        # PDF upload: read and overwrite with what the document says (the user asked for it explicitly)
        text = extract.extract_text(pdf)
        data = extract.parse_operator(text)
        cert = extract.parse_certificate(text)
        if cert.get("holder") and not data.get("pilot_name"):
            data["pilot_name"] = cert["holder"]
        msgs = extract.apply_to_profile(data, overwrite=True)
        if msgs:
            for m in msgs:
                messages.success(request, m)
            Document.objects.create(title=f"Enregistrement exploitant UAS {data.get('operator_number', '')}".strip(),
                                    category=Document.Category.OPERATOR, reference=data.get("operator_number", ""),
                                    file=pdf, extracted=data)
            messages.info(request, "Le PDF est archivé dans Documents.")
        else:
            messages.error(request, "Rien de reconnu dans ce PDF (ou PDF scanné sans texte).")
        return redirect("compliance:profile")
    form = ProfileForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profil exploitant enregistré.")
        return redirect("compliance:profile")
    return render(request, "compliance/profile.html", {"form": form, "object": obj})


urlpatterns = [path("profil/", profile, name="profile"), *certificate_crud.urls(app_name), *document_crud.urls(app_name)]
