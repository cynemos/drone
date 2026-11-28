from django.conf import settings

from . import config
from .alerts import collect_alerts


def app_info(request):
    return {"app_version": settings.APP_VERSION, "app_name": config.app_name(), "app_tagline": config.app_tagline()}


def alerts_badge(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    alerts = collect_alerts()
    return {"alert_count": len(alerts), "alert_danger": sum(a["level"] == "danger" for a in alerts)}
