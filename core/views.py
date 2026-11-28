from datetime import timedelta

from django.db.models import Count, Sum
from django.shortcuts import render
from django.utils import timezone

from fleet.models import Aircraft, Battery
from missions.models import Mission
from ops.models import Flight

from .alerts import collect_alerts


def dashboard(request):
    today = timezone.localdate()
    year_flights = Flight.objects.filter(date__year=today.year)
    month_flights = year_flights.filter(date__month=today.month)
    ctx = {
        "alerts": collect_alerts(),
        "aircraft": Aircraft.objects.exclude(status=Aircraft.Status.RETIRED),
        "status_counts": dict(Aircraft.objects.values_list("status").annotate(n=Count("pk"))),
        "year_minutes": year_flights.aggregate(s=Sum("duration_min"))["s"] or 0,
        "year_count": year_flights.count(),
        "month_count": month_flights.count(),
        "mission_count": year_flights.filter(purpose=Flight.Purpose.MISSION).count(),
        "battery_ok": Battery.objects.filter(status=Battery.Status.OK).count(),
        "recent_flights": Flight.objects.select_related("aircraft")[:8],
        "last_30": Flight.objects.filter(date__gte=timezone.now() - timedelta(days=30)).aggregate(s=Sum("duration_min"))["s"] or 0,
        "year": today.year,
        "missions": Mission.objects.filter(start_date__gte=today).exclude(status__in=["done", "cancelled"])
                    .order_by("start_date")[:6],
    }
    return render(request, "core/dashboard.html", ctx)


def alerts_view(request):
    return render(request, "core/alerts.html", {"alerts": collect_alerts()})
