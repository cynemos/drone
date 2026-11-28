import csv

from django import forms
from django.contrib import messages
from django.db import transaction
from django.forms import inlineformset_factory, modelform_factory
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from compliance.models import OperatorProfile
from core.crud import Crud, formfield_callback

from . import compta, documents
from .models import Client, FiscalSettings, Invoice, InvoiceLine, Payment, Quote, QuoteLine

app_name = "billing"

client_crud = Crud(
    Client, "client",
    fields=["name", "kind", "contact", "siret", "vat_number", "address", "postcode", "city", "country", "email", "phone", "notes"],
    columns=[("Client", "name"), ("Type", "kind"), ("Ville", "city"), ("E-mail", "email"), ("Téléphone", "phone")],
    title="Clients", icon="user", search=["name", "contact", "city", "email", "siret"], filters=["kind"],
    fieldsets=[("Client", ["name", "kind", "contact", "siret", "vat_number"]),
               ("Adresse", ["address", "postcode", "city", "country"]), ("Contact", ["email", "phone", "notes"])],
)

LINE_FIELDS = ("description", "quantity", "unit", "unit_price")
LINE_WIDGETS = {"description": forms.TextInput(attrs={"placeholder": "ex. Captation aérienne 4K, demi-journée"}),
                "quantity": forms.NumberInput(attrs={"step": "0.25", "class": "num"}),
                "unit_price": forms.NumberInput(attrs={"step": "0.01", "class": "num"})}
QuoteLines = inlineformset_factory(Quote, QuoteLine, fields=list(LINE_FIELDS), widgets=LINE_WIDGETS, extra=0, can_delete=True)
InvoiceLines = inlineformset_factory(Invoice, InvoiceLine, fields=list(LINE_FIELDS), widgets=LINE_WIDGETS, extra=0, can_delete=True)
QuoteForm = modelform_factory(Quote, fields=["client", "subject", "mission", "date", "valid_until", "status", "notes"],
                              formfield_callback=formfield_callback)
InvoiceForm = modelform_factory(Invoice, fields=["client", "subject", "quote", "mission", "date", "service_date", "due_date", "notes"],
                                formfield_callback=formfield_callback)
PaymentForm = modelform_factory(Payment, fields=["date", "amount", "method", "reference"], formfield_callback=formfield_callback)
SettingsForm = modelform_factory(FiscalSettings, exclude=[], formfield_callback=formfield_callback)


def copy_lines(src, dst_model, **fk):
    for ln in src.lines.all():
        dst_model.objects.create(position=ln.position, description=ln.description, quantity=ln.quantity,
                                 unit=ln.unit, unit_price=ln.unit_price, **fk)


def _editor(request, obj, Form, Lines, kind):
    if isinstance(obj, Invoice) and obj.pk and not obj.is_draft:
        messages.error(request, "Une facture émise ne se modifie plus : faire un avoir.")
        return redirect(obj)
    initial = {}
    if not obj.pk:
        initial = {k: v for k, v in request.GET.items() if k in Form.base_fields}
        mission_id = request.GET.get("mission")
        if mission_id:
            from missions.models import Mission
            m = Mission.objects.filter(pk=mission_id).first()
            if m:
                initial.setdefault("subject", m.title)
                c = Client.objects.filter(name__iexact=m.client).first() if m.client else None
                if c:
                    initial["client"] = c.pk
    form = Form(request.POST or None, instance=obj, initial=initial)
    if not obj.pk or not obj.lines.exists():
        Lines = inlineformset_factory(type(obj), Lines.model, fields=list(LINE_FIELDS), widgets=LINE_WIDGETS, extra=1,
                                      can_delete=True)
    lines = Lines(request.POST or None, instance=obj, prefix="lines")
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        with transaction.atomic():
            obj = form.save()
            lines.instance = obj
            items = lines.save(commit=False)
            for d in lines.deleted_objects:
                d.delete()
            for i, ln in enumerate(items):
                ln.position = ln.position or i + 1
                ln.save()
        messages.success(request, f"{kind} {obj.number or '(brouillon)'} enregistré(e).")
        return redirect(obj)
    return render(request, "billing/editor.html", {
        "form": form, "lines": lines, "object": obj if obj.pk else None, "kind": kind,
        "title": (f"{kind} {obj.number or 'brouillon'}" if obj.pk
                  else "Nouveau devis" if kind == "Devis" else "Nouvelle facture"),
        "clients": Client.objects.exists(),
    })


def quote_edit(request, pk=None):
    obj = get_object_or_404(Quote, pk=pk) if pk else Quote()
    return _editor(request, obj, QuoteForm, QuoteLines, "Devis")


def invoice_edit(request, pk=None):
    obj = get_object_or_404(Invoice, pk=pk) if pk else Invoice()
    return _editor(request, obj, InvoiceForm, InvoiceLines, "Facture")


def quote_list(request):
    qs = Quote.objects.select_related("client").prefetch_related("lines")
    st = request.GET.get("status")
    if st:
        qs = qs.filter(status=st)
    return render(request, "billing/quote_list.html", {"objects": qs, "statuses": Quote.Status.choices, "current": st})


def invoice_list(request):
    qs = Invoice.objects.select_related("client").prefetch_related("lines", "payments")
    st = request.GET.get("status")
    if st:
        qs = qs.filter(status=st)
    year = timezone.localdate().year
    return render(request, "billing/invoice_list.html", {"objects": qs, "statuses": Invoice.Status.choices, "current": st,
                                                         "s": compta.summary(year)})


def quote_detail(request, pk):
    q = get_object_or_404(Quote.objects.select_related("client", "mission"), pk=pk)
    return render(request, "billing/quote_detail.html", {"object": q, "statuses": Quote.Status.choices})


def invoice_detail(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related("client", "mission", "quote", "credited"), pk=pk)
    return render(request, "billing/invoice_detail.html", {
        "object": inv, "payment_form": PaymentForm(initial={"amount": inv.balance, "date": timezone.localdate()}),
        "profile_ok": bool(OperatorProfile.get().siret), "settings": FiscalSettings.get()})


@require_POST
def quote_status(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    st = request.POST.get("status")
    if st in Quote.Status.values:
        q.status = st
        q.save(update_fields=["status"])
    return redirect(q)


@require_POST
def quote_to_invoice(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    with transaction.atomic():
        inv = Invoice.objects.create(client=q.client, quote=q, mission=q.mission, subject=q.subject)
        copy_lines(q, InvoiceLine, invoice=inv)
        q.status = Quote.Status.INVOICED
        q.save(update_fields=["status"])
    messages.success(request, f"Facture brouillon créée depuis le devis {q.number}. Vérifie puis émets-la.")
    return redirect(inv)


@require_POST
def quote_duplicate(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    new = Quote.objects.create(client=q.client, mission=q.mission, subject=q.subject, notes=q.notes)
    copy_lines(q, QuoteLine, quote=new)
    messages.success(request, f"Devis {new.number} créé (copie de {q.number}).")
    return redirect(new)


@require_POST
def invoice_issue(request, pk):
    inv = get_object_or_404(Invoice, pk=pk)
    problems = []
    if not inv.is_draft:
        problems.append("facture déjà émise")
    if not inv.lines.exists() or inv.total == 0:
        problems.append("aucune ligne ou total nul")
    op = OperatorProfile.get()
    if not op.siret:
        problems.append("SIRET manquant dans le profil exploitant")
    if op.activity_end and op.activity_end <= inv.date:
        problems.append(f"activité déclarée cessée le {op.activity_end:%d/%m/%Y} (profil exploitant)")
    if problems:
        messages.error(request, "Émission impossible : " + ", ".join(problems) + ".")
        return redirect(inv)
    try:
        with transaction.atomic():
            inv.issue()
            documents.store_facturx(inv)
    except Exception as e:  # XSD error or PDF failure: nothing is numbered
        messages.error(request, f"Émission annulée, Factur-X invalide : {e}")
        return redirect(Invoice.objects.get(pk=pk))
    messages.success(request, f"Facture {inv.number} émise : PDF Factur-X archivé, numéro définitif.")
    return redirect(inv)


@require_POST
def invoice_credit(request, pk):
    inv = get_object_or_404(Invoice, pk=pk, kind=Invoice.Kind.INVOICE)
    if inv.is_draft or inv.status == Invoice.Status.CANCELLED:
        messages.error(request, "Seule une facture émise peut être annulée par un avoir.")
        return redirect(inv)
    with transaction.atomic():
        cn = Invoice.objects.create(kind=Invoice.Kind.CREDIT, client=inv.client, credited=inv, mission=inv.mission,
                                    subject=f"Avoir sur facture {inv.number} : {inv.subject}"[:200],
                                    service_date=inv.service_date)
        copy_lines(inv, InvoiceLine, invoice=cn)
    messages.info(request, "Avoir brouillon créé (montants modifiables pour un avoir partiel). Émets-le pour annuler la facture.")
    return redirect(cn)


@require_POST
def invoice_delete(request, pk):
    inv = get_object_or_404(Invoice, pk=pk)
    if not inv.is_draft:
        messages.error(request, "Une facture émise ne se supprime pas (obligation de conservation 10 ans).")
        return redirect(inv)
    inv.delete()
    messages.success(request, "Brouillon supprimé.")
    return redirect("billing:invoice_list")


@require_POST
def quote_delete(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    if q.invoices.exclude(status=Invoice.Status.DRAFT).exists():
        messages.error(request, "Devis lié à une facture émise : conservé.")
        return redirect(q)
    q.delete()
    messages.success(request, "Devis supprimé.")
    return redirect("billing:quote_list")


@require_POST
def payment_add(request, pk):
    inv = get_object_or_404(Invoice, pk=pk)
    if inv.is_draft:
        messages.error(request, "Émets la facture avant d'enregistrer un encaissement.")
        return redirect(inv)
    form = PaymentForm(request.POST)
    if form.is_valid():
        p = form.save(commit=False)
        p.invoice = inv
        if inv.kind == Invoice.Kind.CREDIT and p.amount > 0:
            p.amount = -p.amount  # refund
        p.save()
        inv.refresh_paid()
        if inv.kind == Invoice.Kind.CREDIT and inv.credited:
            inv.credited.refresh_paid()
        messages.success(request, f"Encaissement de {p.amount} € enregistré au livre des recettes.")
    else:
        messages.error(request, "Encaissement invalide : " + "; ".join(f"{k} {v[0]}" for k, v in form.errors.items()))
    return redirect(inv)


@require_POST
def payment_delete(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    inv = p.invoice
    p.delete()
    inv.refresh_paid()
    messages.success(request, "Encaissement supprimé.")
    return redirect(inv)


@xframe_options_sameorigin
def piece_pdf(request, kind, pk):
    if kind == "devis":
        q = get_object_or_404(Quote, pk=pk)
        data, name = documents.render_pdf(q, "Devis"), f"Devis_{q.number}.pdf"
    elif kind == "facture":
        inv = get_object_or_404(Invoice, pk=pk)
        if inv.pdf:
            data = inv.pdf.read()
        else:
            data = documents.render_pdf(inv, "Avoir" if inv.kind == Invoice.Kind.CREDIT else "Facture", draft=True)
        name = f"{'Avoir' if inv.kind == Invoice.Kind.CREDIT else 'Facture'}_{inv.number or 'brouillon'}.pdf"
    else:
        raise Http404
    resp = HttpResponse(data, content_type="application/pdf")
    disp = "attachment" if request.GET.get("dl") else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="{name}"'
    return resp


def compta_view(request):
    year = int(request.GET.get("annee") or timezone.localdate().year)
    s = compta.summary(year)
    payments = Payment.objects.filter(date__year=year).select_related("invoice", "invoice__client").order_by("date", "pk")
    years = sorted({d.year for d in Payment.objects.dates("date", "year")} | {timezone.localdate().year}, reverse=True)
    return render(request, "billing/compta.html", {"s": s, "payments": payments, "years": years})


def recettes_csv(request):
    year = int(request.GET.get("annee") or timezone.localdate().year)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="livre_des_recettes_{year}.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Date d'encaissement", "N° de facture", "Client", "Nature de la prestation", "Montant (€)",
                "Mode de règlement", "Référence"])
    for p in Payment.objects.filter(date__year=year).select_related("invoice", "invoice__client").order_by("date", "pk"):
        w.writerow([p.date.strftime("%d/%m/%Y"), p.invoice.number, p.invoice.client.name, p.invoice.subject,
                    f"{p.amount:.2f}".replace(".", ","), p.get_method_display(), p.reference])
    return resp


def settings_view(request):
    obj = FiscalSettings.get()
    form = SettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Paramètres enregistrés.")
        return redirect("billing:compta")
    sets = [("Seuils (année en cours)", ["ca_ceiling", "vat_threshold", "vat_threshold_major"]),
            ("Cotisations URSSAF", ["social_rate", "cfp_rate", "vl", "vl_rate", "acre_until", "acre_reduction", "frequency"]),
            ("Factures et devis", ["payment_days", "quote_validity_days", "iban", "bic", "bank", "late_terms", "footer"])]
    return render(request, "billing/settings.html", {"form": form, "sets": [(t, [form[f] for f in fs]) for t, fs in sets]})


urlpatterns = [
    path("devis/", quote_list, name="quote_list"),
    path("devis/nouveau/", quote_edit, name="quote_create"),
    path("devis/<int:pk>/", quote_detail, name="quote_detail"),
    path("devis/<int:pk>/modifier/", quote_edit, name="quote_edit"),
    path("devis/<int:pk>/statut/", quote_status, name="quote_status"),
    path("devis/<int:pk>/facturer/", quote_to_invoice, name="quote_to_invoice"),
    path("devis/<int:pk>/dupliquer/", quote_duplicate, name="quote_duplicate"),
    path("devis/<int:pk>/supprimer/", quote_delete, name="quote_delete"),
    path("factures/", invoice_list, name="invoice_list"),
    path("factures/nouvelle/", invoice_edit, name="invoice_create"),
    path("factures/<int:pk>/", invoice_detail, name="invoice_detail"),
    path("factures/<int:pk>/modifier/", invoice_edit, name="invoice_edit"),
    path("factures/<int:pk>/emettre/", invoice_issue, name="invoice_issue"),
    path("factures/<int:pk>/avoir/", invoice_credit, name="invoice_credit"),
    path("factures/<int:pk>/supprimer/", invoice_delete, name="invoice_delete"),
    path("factures/<int:pk>/encaissement/", payment_add, name="payment_add"),
    path("encaissement/<int:pk>/supprimer/", payment_delete, name="payment_delete"),
    path("pdf/<str:kind>/<int:pk>/", piece_pdf, name="pdf"),
    path("compta/", compta_view, name="compta"),
    path("compta/recettes.csv", recettes_csv, name="recettes_csv"),
    path("parametres/", settings_view, name="settings"),
] + client_crud.urls("billing")

