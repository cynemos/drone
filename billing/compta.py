"""Micro-entreprise bookkeeping: receipts (encaissements), thresholds, URSSAF declarations estimate."""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from compliance.models import OperatorProfile

from .models import FiscalSettings, Invoice, Payment, money

MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def receipts(start, end):
    return money(Payment.objects.filter(date__gte=start, date__lte=end).aggregate(s=Sum("amount"))["s"])


def prorata(amount, year):
    """Creation year: micro thresholds are prorated to the days of activity."""
    start = OperatorProfile.get().activity_start
    if start and start.year == year and start > date(year, 1, 1):
        days = (date(year, 12, 31) - start).days + 1
        total = 366 if calendar.isleap(year) else 365
        return money(amount * days / total)
    return money(amount)


def periods(year, frequency):
    """[(label, start, end, declaration deadline)]."""
    out = []
    if frequency == FiscalSettings.Frequency.MONTHLY:
        for m in range(1, 13):
            end = date(year, m, calendar.monthrange(year, m)[1])
            nxt = end + timedelta(days=1)
            deadline = date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])
            out.append((f"{MONTHS[m - 1]} {year}", date(year, m, 1), end, deadline))
    else:
        for q in range(4):
            start = date(year, 3 * q + 1, 1)
            end_m = 3 * q + 3
            end = date(year, end_m, calendar.monthrange(year, end_m)[1])
            nxt = end + timedelta(days=1)
            deadline = date(nxt.year, nxt.month, calendar.monthrange(nxt.year, nxt.month)[1])
            out.append((f"T{q + 1} {year}", start, end, deadline))
    return out


def declarations(year):
    fs = FiscalSettings.get()
    rows = []
    for label, start, end, deadline in periods(year, fs.frequency):
        ca = receipts(start, end)
        rate = fs.rate_on(end)
        rows.append({"label": label, "start": start, "end": end, "deadline": deadline, "ca": ca, "rate": rate,
                     "due": money(ca * rate / 100)})
    return rows


def summary(year):
    fs = FiscalSettings.get()
    today = timezone.localdate()
    ca = receipts(date(year, 1, 1), date(year, 12, 31))
    issued = Invoice.objects.exclude(status=Invoice.Status.DRAFT).filter(date__year=year)
    invoiced = money(sum((i.total * i.sign for i in issued), Decimal(0)))
    unpaid = [i for i in Invoice.objects.filter(status=Invoice.Status.ISSUED, kind=Invoice.Kind.INVOICE)]
    outstanding = money(sum((i.balance for i in unpaid), Decimal(0)))
    ceiling, vat, vat_major = prorata(fs.ca_ceiling, year), prorata(fs.vat_threshold, year), prorata(fs.vat_threshold_major, year)
    monthly = []
    for m in range(1, 13):
        v = receipts(date(year, m, 1), date(year, m, calendar.monthrange(year, m)[1]))
        monthly.append({"label": MONTHS[m - 1], "ca": v})
    peak = max((x["ca"] for x in monthly), default=0) or 1
    for x in monthly:
        x["pct"] = max(0, min(100, float(x["ca"] / peak * 100)))
    decl = declarations(year)
    return {
        "year": year, "ca": ca, "invoiced": invoiced, "outstanding": outstanding,
        "overdue": [i for i in unpaid if i.overdue],
        "ceiling": ceiling, "ceiling_pct": float(ca / ceiling * 100) if ceiling else 0,
        "vat": vat, "vat_major": vat_major, "vat_pct": float(ca / vat_major * 100) if vat_major else 0,
        "vat_state": "danger" if ca > vat_major else "warning" if ca > vat else "ok",
        "contributions": money(sum((d["due"] for d in decl), Decimal(0))),
        "net": money(ca - sum((d["due"] for d in decl), Decimal(0))),
        "monthly": monthly, "declarations": decl,
        "next_declaration": next((d for d in decl if d["deadline"] >= today and d["end"] < today), None),
        "settings": fs,
    }


def alerts():
    """Billing alerts merged into the dashboard and the daily digest."""
    from django.urls import reverse

    out = []
    today = timezone.localdate()
    for inv in Invoice.objects.filter(status=Invoice.Status.ISSUED, kind=Invoice.Kind.INVOICE, due_date__lt=today):
        if inv.balance > 0:
            out.append({"level": "warning", "category": "Facturation",
                        "message": f"Facture {inv.number} ({inv.client}) impayée, échue depuis {(today - inv.due_date).days} j",
                        "url": inv.get_absolute_url()})
    s = summary(today.year)
    url = reverse("billing:compta")
    if s["vat_state"] == "danger":
        out.append({"level": "danger", "category": "Compta", "url": url,
                    "message": f"CA {today.year} au-delà du seuil majoré de TVA ({s['vat_major']} €) : TVA due"})
    elif s["vat_state"] == "warning":
        out.append({"level": "warning", "category": "Compta", "url": url,
                    "message": f"CA {today.year} au-delà du seuil de franchise de TVA ({s['vat']} €)"})
    if s["ceiling_pct"] >= 90:
        out.append({"level": "danger" if s["ceiling_pct"] >= 100 else "warning", "category": "Compta", "url": url,
                    "message": f"CA {today.year} à {s['ceiling_pct']:.0f} % du plafond micro"})
    for d in summary(today.year - 1)["declarations"] + s["declarations"]:
        if d["end"] < today <= d["deadline"] and (d["deadline"] - today).days <= 10:
            out.append({"level": "warning", "category": "URSSAF", "url": url,
                        "message": f"Déclaration URSSAF {d['label']} avant le {d['deadline']:%d/%m/%Y} : "
                                   f"CA {d['ca']} €, cotisations estimées {d['due']} €"})
    return out
