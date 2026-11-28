"""Micro-entreprise bookkeeping: receipts (encaissements), thresholds, URSSAF, tax calendar, profitability."""

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from compliance.models import OperatorProfile

from .models import EmailLog, Expense, FiscalSettings, Interaction, Invoice, Payment, Quote, money

MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def receipts(start, end):
    """Turnover cashed between two dates, excluding VAT (micro CA)."""
    qs = Payment.objects.filter(date__gte=start, date__lte=end).select_related("invoice").prefetch_related("invoice__lines")
    return money(sum((p.amount_ht for p in qs), Decimal(0)))


def prorata(amount, year):
    """Creation year: micro thresholds are prorated to the days of activity."""
    start = OperatorProfile.get().activity_start
    if start and start.year == year and start > date(year, 1, 1):
        days = (date(year, 12, 31) - start).days + 1
        total = 366 if calendar.isleap(year) else 365
        return money(amount * days / total)
    return money(amount)


def _month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])


def periods(year, frequency):
    """[(label, start, end, declaration deadline)]."""
    out = []
    if frequency == FiscalSettings.Frequency.MONTHLY:
        for m in range(1, 13):
            end = _month_end(year, m)
            nxt = end + timedelta(days=1)
            out.append((f"{MONTHS[m - 1]} {year}", date(year, m, 1), end, _month_end(nxt.year, nxt.month)))
    else:
        for q in range(4):
            start = date(year, 3 * q + 1, 1)
            end = _month_end(year, 3 * q + 3)
            nxt = end + timedelta(days=1)
            out.append((f"T{q + 1} {year}", start, end, _month_end(nxt.year, nxt.month)))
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


def tax_calendar(year):
    """Every fiscal / social deadline of the year: URSSAF, CFE, income tax return, insurance renewals."""
    fs = FiscalSettings.get()
    items = [{"date": d["deadline"], "label": f"Déclaration URSSAF {d['label']}",
              "detail": f"CA {d['ca']} €, cotisations estimées {d['due']} €", "kind": "URSSAF"}
             for d in declarations(year - 1)[-1:] + declarations(year)]
    if not (fs.cfe_exempt_until and year <= fs.cfe_exempt_until):
        items.append({"date": date(year, 12, 15), "label": "Paiement de la CFE",
                      "detail": "Avis sur impots.gouv.fr (espace professionnel), en ligne début novembre.", "kind": "Impôts"})
    ret = fs.tax_return_date if fs.tax_return_date and fs.tax_return_date.year == year else date(year, 5, 31)
    items.append({"date": ret, "label": f"Déclaration des revenus {year - 1}",
                  "detail": f"Reporter le CA {year - 1} ({receipts(date(year - 1, 1, 1), date(year - 1, 12, 31))} €) sur la "
                            "2042-C-PRO (BNC micro)" + ("" if fs.tax_return_date else " — date exacte selon ton département"),
                  "kind": "Impôts"})
    from compliance.models import Document
    for doc in Document.objects.filter(expires_on__year=year):
        items.append({"date": doc.expires_on, "label": f"Échéance : {doc.title}", "detail": doc.get_category_display(),
                      "kind": "Document"})
    return sorted(items, key=lambda x: x["date"])


def summary(year):
    fs = FiscalSettings.get()
    today = timezone.localdate()
    ca = receipts(date(year, 1, 1), date(year, 12, 31))
    issued = Invoice.objects.exclude(status=Invoice.Status.DRAFT).filter(date__year=year).prefetch_related("lines")
    invoiced = money(sum((i.total_ht * i.sign for i in issued if i.kind != Invoice.Kind.DEPOSIT), Decimal(0))
                     + sum((i.total_ht for i in issued if i.kind == Invoice.Kind.DEPOSIT), Decimal(0))
                     - sum((i.prepaid for i in issued), Decimal(0)))
    unpaid = list(Invoice.objects.filter(status=Invoice.Status.ISSUED, kind__in=["invoice", "deposit"]))
    outstanding = money(sum((i.balance for i in unpaid), Decimal(0)))
    ceiling, vat, vat_major = prorata(fs.ca_ceiling, year), prorata(fs.vat_threshold, year), prorata(fs.vat_threshold_major, year)
    monthly = [{"label": MONTHS[m - 1], "ca": receipts(date(year, m, 1), _month_end(year, m))} for m in range(1, 13)]
    peak = max((x["ca"] for x in monthly), default=0) or 1
    for x in monthly:
        x["pct"] = max(0, min(100, float(x["ca"] / peak * 100)))
    decl = declarations(year)
    contributions = money(sum((d["due"] for d in decl), Decimal(0)))
    return {
        "year": year, "ca": ca, "invoiced": invoiced, "outstanding": outstanding,
        "overdue": [i for i in unpaid if i.overdue],
        "ceiling": ceiling, "ceiling_pct": float(ca / ceiling * 100) if ceiling else 0,
        "vat": vat, "vat_major": vat_major, "vat_pct": float(ca / vat_major * 100) if vat_major else 0,
        "vat_state": "danger" if ca > vat_major else "warning" if ca > vat else "ok",
        "contributions": contributions, "net": money(ca - contributions),
        "monthly": monthly, "declarations": decl,
        "next_declaration": next((d for d in decl if d["deadline"] >= today and d["end"] < today), None),
        "calendar": [x for x in tax_calendar(year) if x["date"] >= date(year, 1, 1)],
        "settings": fs,
    }


def flight_hours(year):
    from ops.models import Flight
    return Decimal(sum(Flight.objects.filter(date__year=year).values_list("duration_min", flat=True))) / 60


def profitability(year):
    """Cash and economic view of the year, cost of a flight hour, margin per mission and per client."""
    s = summary(year)
    expenses = list(Expense.objects.filter(date__year__lte=year).select_related("aircraft", "mission"))
    charges = defaultdict(Decimal)
    for e in expenses:
        charges[e.category] += e.charge_for(year)
    total_charges = money(sum(charges.values(), Decimal(0)))
    cash_out = money(sum((e.amount for e in expenses if e.date.year == year), Decimal(0)))
    hours = flight_hours(year)
    flight_costs = sum((charges[k] for k in ("equipment", "parts", "insurance")), Decimal(0))
    by_cat = [(Expense.Category(k).label, money(v)) for k, v in sorted(charges.items(), key=lambda kv: -kv[1]) if v]

    missions = defaultdict(lambda: {"ca": Decimal(0), "costs": Decimal(0), "minutes": 0})
    clients = defaultdict(Decimal)
    for inv in Invoice.objects.exclude(status=Invoice.Status.DRAFT).filter(date__year=year).select_related("mission", "client").prefetch_related("lines"):
        amount = inv.total_ht * inv.sign
        clients[inv.client] += amount
        if inv.mission:
            missions[inv.mission]["ca"] += amount
    for e in expenses:
        if e.mission and e.date.year == year:
            missions[e.mission]["costs"] += e.amount
    try:
        from studio.models import TimeEntry
        for t in TimeEntry.objects.filter(date__year=year, mission__isnull=False).select_related("mission"):
            missions[t.mission]["minutes"] += t.minutes
    except ImportError:
        pass
    rows = []
    for m, v in missions.items():
        rows.append({"mission": m, "ca": money(v["ca"]), "costs": money(v["costs"]), "hours": round(v["minutes"] / 60, 1),
                     "margin": money(v["ca"] - v["costs"]),
                     "per_hour": money((v["ca"] - v["costs"]) / (Decimal(v["minutes"]) / 60)) if v["minutes"] else None})
    rows.sort(key=lambda r: -r["ca"])
    return {
        "s": s, "charges": total_charges, "cash_out": cash_out, "by_cat": by_cat,
        "result": money(s["ca"] - s["contributions"] - total_charges),
        "cash_result": money(s["ca"] - s["contributions"] - cash_out),
        "hours": round(hours, 1), "hour_cost": money(flight_costs / hours) if hours else None,
        "missions": rows, "clients": sorted(((c, money(v)) for c, v in clients.items()), key=lambda kv: -kv[1]),
    }


def alerts():
    """Billing / CRM / tax alerts merged into the dashboard and the daily digest."""
    out = []
    today = timezone.localdate()
    fs = FiscalSettings.get()
    for inv in Invoice.objects.filter(status=Invoice.Status.ISSUED, kind__in=["invoice", "deposit"], due_date__lt=today):
        if inv.balance > 0:
            out.append({"level": "warning", "category": "Facturation",
                        "message": f"Facture {inv.number} ({inv.client}) impayée, échue depuis {(today - inv.due_date).days} j",
                        "url": inv.get_absolute_url()})
    limit = timezone.now() - timedelta(days=fs.quote_followup_days)
    for q in Quote.objects.filter(status=Quote.Status.SENT, sent_at__lt=limit):
        last = q.emails.filter(kind__in=[EmailLog.Kind.QUOTE, EmailLog.Kind.FOLLOWUP], ok=True).order_by("-sent_at").first()
        if not last or last.sent_at < limit:
            out.append({"level": "info", "category": "Devis", "url": q.get_absolute_url(),
                        "message": f"Devis {q.number} ({q.client}) sans réponse depuis {(timezone.now() - (last.sent_at if last else q.sent_at)).days} j : relancer"})
    for it in Interaction.objects.filter(done=False, next_date__lte=today).select_related("client"):
        out.append({"level": "info", "category": "Prospection", "url": it.client.get_absolute_url(),
                    "message": f"{it.client} : {it.next_action or 'action à faire'} (prévu le {it.next_date:%d/%m/%Y})"})
    s = summary(today.year)
    url = reverse("billing:compta")
    if s["vat_state"] == "danger" and not fs.vat_liable:
        out.append({"level": "danger", "category": "Compta", "url": url,
                    "message": f"CA {today.year} au-delà du seuil majoré de TVA ({s['vat_major']} €) : TVA due, cocher « assujetti » dans les paramètres"})
    elif s["vat_state"] == "warning" and not fs.vat_liable:
        out.append({"level": "warning", "category": "Compta", "url": url,
                    "message": f"CA {today.year} au-delà du seuil de franchise de TVA ({s['vat']} €)"})
    if s["ceiling_pct"] >= 90:
        out.append({"level": "danger" if s["ceiling_pct"] >= 100 else "warning", "category": "Compta", "url": url,
                    "message": f"CA {today.year} à {s['ceiling_pct']:.0f} % du plafond micro"})
    for item in tax_calendar(today.year) + tax_calendar(today.year + 1)[:2]:
        if item["kind"] == "Document":
            continue  # already covered by compliance expiry alerts
        left = (item["date"] - today).days
        if 0 <= left <= (10 if item["kind"] == "URSSAF" else 15):
            out.append({"level": "warning", "category": item["kind"], "url": url,
                        "message": f"{item['label']} avant le {item['date']:%d/%m/%Y} : {item['detail']}"})
    seen, unique = set(), []
    for a in out:
        if a["message"] not in seen:
            seen.add(a["message"])
            unique.append(a)
    return unique
