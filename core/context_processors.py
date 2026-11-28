from .alerts import collect_alerts


def alerts_badge(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    alerts = collect_alerts()
    return {"alert_count": len(alerts), "alert_danger": sum(a["level"] == "danger" for a in alerts)}
