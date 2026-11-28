import csv
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.forms import inlineformset_factory, modelform_factory
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from compliance.models import OperatorProfile
from core.crud import formfield_callback

from . import compta, documents, mailer
from .models import (Clause, Client, EmailLog, FiscalSettings, Interaction, Invoice, InvoiceLine, Payment, Quote, QuoteLine,
                     Service, money)

LINE_FIELDS = ("description", "quantity", "unit", "unit_price", "vat_rate")
LINE_WIDGETS = {"description": forms.TextInput(attrs={"placeholder": "ex. Captation aérienne 4K, demi-journée"}),
                "quantity": forms.NumberInput(attrs={"step": "0.25", "class": "num"}),
                "unit_price": forms.NumberInput(attrs={"step": "0.01", "class": "num"}),
                "vat_rate": forms.NumberInput(attrs={"step": "0.1", "class": "num vat"})}


class LineForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vat_rate"].required = False

    def clean_vat_rate(self):
        return self.cleaned_data.get("vat_rate") or Decimal(0)


def lines_formset(parent, child, extra):
    return inlineformset_factory(parent, child, form=LineForm, fields=list(LINE_FIELDS), widgets=LINE_WIDGETS,
                                 extra=extra, can_delete=True)


class QuoteForm(forms.ModelForm):
    class Meta:
        model = Quote
        fields = ["client", "subject", "mission", "date", "valid_until", "status", "deposit_pct", "clauses", "notes"]
        formfield_callback = formfield_callback
        widgets = {"clauses": forms.CheckboxSelectMultiple}


class InvoiceForm(forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["client", "subject", "quote", "mission", "date", "service_date", "due_date", "notes"]
        formfield_callback = formfield_callback


PaymentForm = modelform_factory(Payment, fields=["date", "amount", "method", "reference"], formfield_callback=formfield_callback)
SettingsForm = modelform_factory(FiscalSettings, exclude=[], formfield_callback=formfield_callback)
InteractionForm = modelform_factory(Interaction, fields=["date", "kind", "summary", "next_action", "next_date"],
                                    formfield_callback=formfield_callback)


class EmailForm(forms.Form):
    to = forms.EmailField(label="Destinataire")
    subject = forms.CharField(label="Objet", max_length=250)
    body = forms.CharField(label="Message", widget=forms.Textarea(attrs={"rows": 12}))


def copy_lines(src, dst_model, **fk):
    for ln in src.lines.all():
        dst_model.objects.create(position=ln.position, description=ln.description, quantity=ln.quantity,
                                 unit=ln.unit, unit_price=ln.unit_price, vat_rate=ln.vat_rate, **fk)


# ------------------------------------------------------------------ editor

def _editor(request, obj, Form, kind):
    if isinstance(obj, Invoice) and obj.pk and not obj.is_draft:
        messages.error(request, "Une facture émise ne se modifie plus : faire un avoir.")
        return redirect(obj)
    fs = FiscalSettings.get()
    initial = {}
    if not obj.pk:
        initial = {k: v for k, v in request.GET.items() if k in Form.base_fields}
        if isinstance(obj, Quote):
            initial.setdefault("deposit_pct", fs.deposit_pct)
            initial.setdefault("clauses", list(Clause.objects.filter(default=True).values_list("pk", flat=True)))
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
    child = QuoteLine if isinstance(obj, Quote) else InvoiceLine
    Lines = lines_formset(type(obj), child, 0 if obj.pk and obj.lines.exists() else 1)
    lines = Lines(request.POST or None, instance=obj, prefix="lines")
    vat = obj.vat_applies if obj.pk else fs.vat_liable
    if not obj.pk and vat:
        for f in lines.forms:
            f.initial.setdefault("vat_rate", fs.default_vat_rate)
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        with transaction.atomic():
            obj = form.save()
            lines.instance = obj
            items = lines.save(commit=False)
            for d in lines.deleted_objects:
                d.delete()
            for i, ln in enumerate(items):
                ln.position = ln.position or i + 1
                if not obj.vat_applies:
                    ln.vat_rate = Decimal(0)
                ln.save()
        messages.success(request, f"{kind} {obj.number or '(brouillon)'} enregistré(e).")
        return redirect(obj)
    services = list(Service.objects.filter(active=True))
    return render(request, "billing/editor.html", {
        "form": form, "lines": lines, "object": obj if obj.pk else None, "kind": kind, "vat": vat,
        "default_vat": fs.default_vat_rate if vat else 0,
        "title": (f"{kind} {obj.number or 'brouillon'}" if obj.pk else "Nouveau devis" if kind == "Devis" else "Nouvelle facture"),
        "clients": Client.objects.exists(), "services": services,
        "services_json": [{"id": s.pk, "d": s.description or s.name, "u": s.unit, "p": str(s.unit_price)} for s in services],
    })


def quote_edit(request, pk=None):
    return _editor(request, get_object_or_404(Quote, pk=pk) if pk else Quote(), QuoteForm, "Devis")


def invoice_edit(request, pk=None):
    return _editor(request, get_object_or_404(Invoice, pk=pk) if pk else Invoice(), InvoiceForm, "Facture")


# ------------------------------------------------------------------ lists & details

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
    return render(request, "billing/invoice_list.html", {"objects": qs, "statuses": Invoice.Status.choices, "current": st,
                                                         "s": compta.summary(timezone.localdate().year)})


def quote_detail(request, pk):
    q = get_object_or_404(Quote.objects.select_related("client", "mission"), pk=pk)
    return render(request, "billing/quote_detail.html", {
        "object": q, "statuses": Quote.Status.choices, "public_url": request.build_absolute_uri(q.get_public_url()),
        "deposits": q.invoices.filter(kind=Invoice.Kind.DEPOSIT), "emails": q.emails.all()[:10]})


def invoice_detail(request, pk):
    inv = get_object_or_404(Invoice.objects.select_related("client", "mission", "quote", "credited"), pk=pk)
    prepaid = inv.prepaid if not inv.is_draft else money(sum((d.total for d in inv.deposit_invoices()), Decimal(0)))
    return render(request, "billing/invoice_detail.html", {
        "object": inv, "payment_form": PaymentForm(initial={"amount": inv.balance, "date": timezone.localdate()}),
        "profile_ok": bool(OperatorProfile.get().siret), "settings": FiscalSettings.get(), "prepaid": prepaid,
        "emails": inv.emails.all()[:10]})


def client_detail(request, pk):
    c = get_object_or_404(Client, pk=pk)
    invoices = c.invoices.exclude(status=Invoice.Status.DRAFT).prefetch_related("lines", "payments")
    ca = money(sum((i.total_ht * i.sign for i in invoices if i.kind != Invoice.Kind.DEPOSIT), Decimal(0))
               + sum((i.total_ht for i in invoices if i.kind == Invoice.Kind.DEPOSIT), Decimal(0))
               - sum((i.prepaid for i in invoices), Decimal(0)))
    due = money(sum((i.balance for i in invoices if i.status == Invoice.Status.ISSUED and i.payable), Decimal(0)))
    from missions.models import Mission
    return render(request, "billing/client_detail.html", {
        "object": c, "ca": ca, "due": due, "quotes": c.quotes.prefetch_related("lines"),
        "invoices": c.invoices.prefetch_related("lines", "payments"), "interactions": c.interactions.all(),
        "form": InteractionForm(initial={"date": timezone.localdate()}),
        "missions": Mission.objects.filter(client__iexact=c.name) if c.name else [], "emails": c.emails.all()[:15],
        "today": timezone.localdate()})


@require_POST
def interaction_add(request, pk):
    c = get_object_or_404(Client, pk=pk)
    form = InteractionForm(request.POST)
    if form.is_valid():
        it = form.save(commit=False)
        it.client = c
        it.save()
        messages.success(request, "Suivi ajouté.")
    else:
        messages.error(request, "Suivi invalide.")
    return redirect(c)


@require_POST
def interaction_done(request, pk):
    it = get_object_or_404(Interaction, pk=pk)
    it.done = not it.done
    it.save(update_fields=["done"])
    return redirect(it.client)


@require_POST
def interaction_delete(request, pk):
    it = get_object_or_404(Interaction, pk=pk)
    it.delete()
    return redirect(it.client)


# ------------------------------------------------------------------ quote actions

@require_POST
def quote_status(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    st = request.POST.get("status")
    if st in Quote.Status.values:
        q.status = st
        if st in (Quote.Status.ACCEPTED, Quote.Status.REFUSED) and not q.answered_at:
            q.answered_at = timezone.now()
        q.save(update_fields=["status", "answered_at"])
    return redirect(q)


@require_POST
def quote_to_invoice(request, pk):
    """Balance invoice: all quote lines; deposits already invoiced are deducted at issue."""
    q = get_object_or_404(Quote, pk=pk)
    with transaction.atomic():
        inv = Invoice.objects.create(client=q.client, quote=q, mission=q.mission, subject=q.subject, vat_regime=q.vat_regime)
        copy_lines(q, InvoiceLine, invoice=inv)
        q.status = Quote.Status.INVOICED
        q.save(update_fields=["status"])
    n = inv.deposit_invoices().count()
    messages.success(request, f"Facture brouillon créée depuis le devis {q.number}"
                     + (f" : {n} acompte(s) seront déduits." if n else ".") + " Vérifie puis émets-la.")
    return redirect(inv)


@require_POST
def quote_deposit(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    pct = int(request.POST.get("pct") or q.deposit_pct or FiscalSettings.get().deposit_pct)
    if not 0 < pct < 100:
        messages.error(request, "Pourcentage d'acompte invalide.")
        return redirect(q)
    with transaction.atomic():
        inv = Invoice.objects.create(kind=Invoice.Kind.DEPOSIT, client=q.client, quote=q, mission=q.mission,
                                     subject=f"Acompte {pct} % · devis {q.number} · {q.subject}"[:200], vat_regime=q.vat_regime)
        if q.vat_applies:
            for rate, basis, _ in q.vat_breakdown:
                inv.lines.create(description=f"Acompte de {pct} % sur devis {q.number} (TVA {rate} %)",
                                 unit_price=money(basis * pct / 100), vat_rate=rate)
        else:
            inv.lines.create(description=f"Acompte de {pct} % sur le devis {q.number} du {q.date:%d/%m/%Y}",
                             unit_price=money(q.total_ht * pct / 100))
        if q.status in (Quote.Status.DRAFT, Quote.Status.SENT):
            q.status = Quote.Status.ACCEPTED
            q.answered_at = q.answered_at or timezone.now()
            q.save(update_fields=["status", "answered_at"])
    messages.success(request, "Facture d'acompte brouillon créée : émets-la puis envoie-la.")
    return redirect(inv)


@require_POST
def quote_duplicate(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    new = Quote.objects.create(client=q.client, mission=q.mission, subject=q.subject, notes=q.notes, deposit_pct=q.deposit_pct)
    new.clauses.set(q.clauses.all())
    copy_lines(q, QuoteLine, quote=new)
    messages.success(request, f"Devis {new.number} créé (copie de {q.number}).")
    return redirect(new)


@require_POST
def quote_delete(request, pk):
    q = get_object_or_404(Quote, pk=pk)
    if q.invoices.exclude(status=Invoice.Status.DRAFT).exists():
        messages.error(request, "Devis lié à une facture émise : conservé.")
        return redirect(q)
    q.delete()
    messages.success(request, "Devis supprimé.")
    return redirect("billing:quote_list")


# ------------------------------------------------------------------ invoice actions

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
    if inv.vat_applies and not FiscalSettings.get().vat_number:
        problems.append("n° de TVA intracommunautaire manquant dans les paramètres")
    if problems:
        messages.error(request, "Émission impossible : " + ", ".join(problems) + ".")
        return redirect(inv)
    try:
        with transaction.atomic():
            inv.issue()
            documents.store_facturx(inv)
            if inv.kind == Invoice.Kind.CREDIT and inv.credited and inv.total >= inv.credited.total:
                inv.credited.status = Invoice.Status.CANCELLED
                inv.credited.save(update_fields=["status"])
    except Exception as e:  # XSD error or PDF failure: nothing is numbered
        messages.error(request, f"Émission annulée, Factur-X invalide : {e}")
        return redirect(Invoice.objects.get(pk=pk))
    messages.success(request, f"{inv.label} {inv.number} émise : PDF Factur-X archivé, numéro définitif.")
    return redirect(inv)


@require_POST
def invoice_credit(request, pk):
    inv = get_object_or_404(Invoice, pk=pk, kind__in=[Invoice.Kind.INVOICE, Invoice.Kind.DEPOSIT])
    if inv.is_draft or inv.status == Invoice.Status.CANCELLED:
        messages.error(request, "Seule une facture émise peut être annulée par un avoir.")
        return redirect(inv)
    with transaction.atomic():
        cn = Invoice.objects.create(kind=Invoice.Kind.CREDIT, client=inv.client, credited=inv, mission=inv.mission,
                                    subject=f"Avoir sur facture {inv.number} : {inv.subject}"[:200],
                                    service_date=inv.service_date, vat_regime=inv.vat_regime)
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
        if inv.client.status == Client.Status.PROSPECT:
            inv.client.status = Client.Status.ACTIVE
            inv.client.save(update_fields=["status"])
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


# ------------------------------------------------------------------ e-mail

def send_email(request, kind, pk):
    """Prefilled form, then send with the PDF attached. kind: devis | relance-devis | facture | relance."""
    if kind in ("devis", "relance-devis"):
        obj = get_object_or_404(Quote, pk=pk)
        log_kind = EmailLog.Kind.QUOTE if kind == "devis" else EmailLog.Kind.FOLLOWUP
    elif kind in ("facture", "relance"):
        obj = get_object_or_404(Invoice, pk=pk)
        if obj.is_draft:
            messages.error(request, "Émets la facture avant de l'envoyer.")
            return redirect(obj)
        log_kind = EmailLog.Kind.INVOICE if kind == "facture" else EmailLog.Kind.REMINDER
    else:
        raise Http404
    subject, body = mailer.default_message(obj, log_kind, request=request)
    form = EmailForm(request.POST or None, initial={"to": obj.client.email, "subject": subject, "body": body})
    if request.method == "POST" and form.is_valid():
        ok, err = mailer.send(obj, form.cleaned_data["to"], form.cleaned_data["subject"], form.cleaned_data["body"], log_kind)
        (messages.success if ok else messages.error)(request, "E-mail envoyé." if ok else f"Échec de l'envoi : {err}")
        return redirect(obj)
    return render(request, "billing/email_form.html", {"form": form, "object": obj, "kind": log_kind,
                                                       "configured": mailer.configured()})


# ------------------------------------------------------------------ public quote page (client side, no login)

@login_not_required
def public_quote(request, token):
    q = get_object_or_404(Quote.objects.select_related("client"), token=token)
    if request.method == "POST" and q.status in (Quote.Status.DRAFT, Quote.Status.SENT):
        action = request.POST.get("action")
        name = request.POST.get("name", "").strip()[:150]
        comment = request.POST.get("comment", "").strip()[:2000]
        if action == "accept" and name and request.POST.get("agree"):
            q.status, q.accepted_by = Quote.Status.ACCEPTED, name
            q.accepted_ip = request.META.get("HTTP_X_FORWARDED_FOR", request.META.get("REMOTE_ADDR", "")).split(",")[0].strip() or None
        elif action == "refuse":
            q.status = Quote.Status.REFUSED
        else:
            return render(request, "billing/public_quote.html", {"q": q, "error": "Indiquez votre nom et cochez « bon pour accord »."})
        q.answered_at, q.client_comment = timezone.now(), comment
        q.save(update_fields=["status", "accepted_by", "accepted_ip", "answered_at", "client_comment"])
        Interaction.objects.create(client=q.client, kind=Interaction.Kind.NOTE,
                                   summary=f"Devis {q.number} {'accepté en ligne par ' + name if q.status == 'accepted' else 'refusé en ligne'}."
                                           + (f" Commentaire : {comment}" if comment else ""))
        return redirect(request.path)
    return render(request, "billing/public_quote.html", {"q": q})


@login_not_required
@xframe_options_sameorigin
def public_quote_pdf(request, token):
    q = get_object_or_404(Quote, token=token)
    resp = HttpResponse(documents.render_pdf(q), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="Devis_{q.number}.pdf"'
    return resp


# ------------------------------------------------------------------ PDF, compta, settings

@xframe_options_sameorigin
def piece_pdf(request, kind, pk):
    if kind == "devis":
        q = get_object_or_404(Quote, pk=pk)
        data, name = documents.render_pdf(q), f"Devis_{q.number}.pdf"
    elif kind == "facture":
        inv = get_object_or_404(Invoice, pk=pk)
        if inv.pdf:
            with inv.pdf.open("rb") as f:
                data = f.read()
        else:
            data = documents.render_pdf(inv, draft=True)
        name = f"{inv.label.replace(' ', '_').replace(chr(39), '')}_{inv.number or 'brouillon'}.pdf"
    else:
        raise Http404
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = f'{"attachment" if request.GET.get("dl") else "inline"}; filename="{name}"'
    return resp


def _year(request):
    try:
        return int(request.GET.get("annee") or timezone.localdate().year)
    except ValueError:
        return timezone.localdate().year


def compta_view(request):
    year = _year(request)
    payments = Payment.objects.filter(date__year=year).select_related("invoice", "invoice__client").order_by("date", "pk")
    years = sorted({d.year for d in Payment.objects.dates("date", "year")} | {timezone.localdate().year}, reverse=True)
    return render(request, "billing/compta.html", {"s": compta.summary(year), "payments": payments, "years": years,
                                                   "today": timezone.localdate()})


def profitability_view(request):
    year = _year(request)
    years = sorted({d.year for d in Payment.objects.dates("date", "year")} | {timezone.localdate().year}, reverse=True)
    return render(request, "billing/profitability.html", {"r": compta.profitability(year), "year": year, "years": years})


def recettes_csv(request):
    year = _year(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="livre_des_recettes_{year}.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    w.writerow(["Date d'encaissement", "N° de facture", "Client", "Nature de la prestation", "Montant encaissé (€)",
                "Dont CA HT (€)", "Mode de règlement", "Référence"])
    for p in Payment.objects.filter(date__year=year).select_related("invoice", "invoice__client").order_by("date", "pk"):
        w.writerow([p.date.strftime("%d/%m/%Y"), p.invoice.number, p.invoice.client.name, p.invoice.subject,
                    f"{p.amount:.2f}".replace(".", ","), f"{p.amount_ht:.2f}".replace(".", ","),
                    p.get_method_display(), p.reference])
    return resp


def settings_view(request):
    obj = FiscalSettings.get()
    form = SettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Paramètres enregistrés.")
        return redirect("billing:compta")
    sets = [("Seuils (année en cours)", ["ca_ceiling", "vat_threshold", "vat_threshold_major"]),
            ("TVA (si franchise dépassée)", ["vat_liable", "vat_number", "default_vat_rate"]),
            ("Cotisations URSSAF", ["social_rate", "cfp_rate", "vl", "vl_rate", "acre_until", "acre_reduction", "frequency"]),
            ("Impôts", ["cfe_exempt_until", "tax_return_date"]),
            ("Devis et factures", ["payment_days", "quote_validity_days", "deposit_pct", "hourly_rate", "iban", "bic", "bank",
                                   "late_terms", "footer"]),
            ("Relances", ["auto_reminders", "reminder_days", "quote_followup_days"])]
    return render(request, "billing/settings.html", {"form": form, "sets": [(t, [form[f] for f in fs]) for t, fs in sets],
                                                     "mail_ok": mailer.configured()})

