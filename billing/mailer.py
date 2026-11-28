"""E-mails to clients: quotes, invoices, payment reminders, quote follow-ups. Every attempt is logged."""

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone

from compliance.models import OperatorProfile

from . import documents
from .models import EmailLog, FiscalSettings, Invoice, Quote


def configured():
    return "console" not in settings.EMAIL_BACKEND and "locmem" not in settings.EMAIL_BACKEND or settings.DEBUG


def site_url(request=None):
    if request is not None:
        return request.build_absolute_uri("/").rstrip("/")
    return settings.SITE_URL.rstrip("/")


def signature():
    op = OperatorProfile.get()
    parts = [op.pilot_name or op.legal_name, op.trade_name or "CYNEPROD", op.phone, op.website]
    return "\n".join(x for x in parts if x)


def eur(v):
    return documents.eur(v)


def default_message(obj, kind, request=None, step=None):
    """(subject, body) prefilled for the send form or the automatic reminders."""
    trade = OperatorProfile.get().trade_name or "CYNEPROD"
    hello = f"Bonjour{(' ' + obj.client.contact) if obj.client.contact else ''},"
    if kind == EmailLog.Kind.QUOTE:
        link = site_url(request) + obj.get_public_url()
        return (f"Devis {obj.number} · {obj.subject}",
                f"{hello}\n\nVeuillez trouver ci-joint notre devis {obj.number} pour « {obj.subject} », d'un montant de "
                f"{eur(obj.total)}, valable jusqu'au {obj.valid_until:%d/%m/%Y}.\n\n"
                f"Vous pouvez le consulter et l'accepter en ligne :\n{link}\n\n"
                f"Je reste à votre disposition pour toute question.\n\n{signature()}")
    if kind == EmailLog.Kind.FOLLOWUP:
        link = site_url(request) + obj.get_public_url()
        return (f"Relance : devis {obj.number} · {obj.subject}",
                f"{hello}\n\nJe reviens vers vous au sujet du devis {obj.number} ({eur(obj.total)}) envoyé le "
                f"{(obj.sent_at or timezone.now()):%d/%m/%Y}. Avez-vous pu en prendre connaissance ?\n\n"
                f"Lien pour le consulter ou l'accepter :\n{link}\n\n{signature()}")
    if kind == EmailLog.Kind.INVOICE:
        due = f", à régler avant le {obj.due_date:%d/%m/%Y}" if obj.due_date and obj.payable else ""
        return (f"{obj.label} {obj.number} · {trade}",
                f"{hello}\n\nVeuillez trouver ci-joint notre {obj.label.lower()} {obj.number} d'un montant de "
                f"{eur(obj.due_total)}{due}.\n\nLe fichier PDF est au format Factur-X (facture électronique).\n\n"
                f"Merci pour votre confiance.\n\n{signature()}")
    # payment reminder, graded by step
    days = (timezone.localdate() - obj.due_date).days if obj.due_date else 0
    steps = FiscalSettings.get().reminder_steps
    rank = steps.index(step) if step in steps else (len(steps) - 1 if days > (steps[-1] if steps else 0) else 0)
    if rank == 0:
        intro = (f"Sauf erreur de ma part, la facture {obj.number} d'un montant de {eur(obj.balance)}, échue le "
                 f"{obj.due_date:%d/%m/%Y}, reste à régler. Il s'agit peut-être d'un oubli.")
    elif rank < len(steps) - 1:
        intro = (f"Malgré ma précédente relance, la facture {obj.number} ({eur(obj.balance)}), échue depuis {days} jours, "
                 f"n'est toujours pas réglée. Merci de procéder au paiement dans les meilleurs délais.")
    else:
        intro = (f"La facture {obj.number} ({eur(obj.balance)}) est échue depuis {days} jours malgré mes relances. "
                 f"Sans règlement sous 8 jours, des pénalités de retard et l'indemnité forfaitaire de 40 € "
                 f"(clients professionnels) seront appliquées, et le recouvrement sera engagé.")
    iban = FiscalSettings.get().iban
    pay = f"\n\nRèglement par virement : IBAN {iban}." if iban else ""
    return (f"Relance : facture {obj.number} · {trade}",
            f"{hello}\n\n{intro}{pay}\n\nLa facture est jointe à ce message. Si le paiement a été effectué entre-temps, "
            f"merci de ne pas tenir compte de ce rappel.\n\n{signature()}")


def send(obj, to, subject, body, kind, step=None):
    """Send with the PDF attached. Returns (ok, error)."""
    op = OperatorProfile.get()
    msg = EmailMessage(subject, body, settings.DEFAULT_FROM_EMAIL, [to], reply_to=[op.email] if op.email else None)
    if isinstance(obj, Quote):
        msg.attach(f"Devis_{obj.number}.pdf", documents.render_pdf(obj), "application/pdf")
    elif isinstance(obj, Invoice):
        data = obj.pdf.read() if obj.pdf else documents.render_pdf(obj)
        if obj.pdf:
            obj.pdf.close()
        msg.attach(f"{obj.label.replace(' ', '_').replace(chr(39), '')}_{obj.number}.pdf", data, "application/pdf")
    ok, err = True, ""
    try:
        msg.send()
    except Exception as e:  # SMTP down, bad credentials…
        ok, err = False, str(e)[:300]
    EmailLog.objects.create(kind=kind, client=obj.client, to=to, subject=subject[:250], ok=ok, error=err, step=step,
                            quote=obj if isinstance(obj, Quote) else None,
                            invoice=obj if isinstance(obj, Invoice) else None)
    if ok and isinstance(obj, Quote) and kind == EmailLog.Kind.QUOTE:
        obj.sent_at = timezone.now()
        if obj.status == Quote.Status.DRAFT:
            obj.status = Quote.Status.SENT
        obj.save(update_fields=["sent_at", "status"])
    return ok, err


def run_reminders():
    """Daily job: payment reminders at each configured step. Returns the list of human messages."""
    fs = FiscalSettings.get()
    out = []
    if not fs.auto_reminders:
        return out
    today = timezone.localdate()
    for inv in Invoice.objects.filter(status=Invoice.Status.ISSUED, kind__in=["invoice", "deposit"], due_date__lt=today):
        if inv.balance <= 0 or not inv.client.email:
            continue
        days = (today - inv.due_date).days
        due_steps = [s for s in fs.reminder_steps if s <= days]
        if not due_steps:
            continue
        step = due_steps[-1]
        if inv.emails.filter(kind=EmailLog.Kind.REMINDER, step=step, ok=True).exists():
            continue
        subject, body = default_message(inv, EmailLog.Kind.REMINDER, step=step)
        ok, err = send(inv, inv.client.email, subject, body, EmailLog.Kind.REMINDER, step=step)
        out.append(f"Relance J+{step} facture {inv.number} → {inv.client}: {'envoyée' if ok else 'échec ' + err}")
    return out
