from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.urls import include, path
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.static import serve

from billing import views as billing_views
from core import views as core_views
from core import settings_views
from studio import views as studio_views


@login_not_required
def service_worker(request):
    """Served from the root so its scope covers the whole app (offline field use)."""
    path = finders.find("js/sw.js")
    with open(path, encoding="utf-8") as f:
        resp = HttpResponse(f.read().replace("__APP_VERSION__", settings.APP_VERSION),
                            content_type="application/javascript")
    resp["Cache-Control"] = "no-cache"
    return resp


@xframe_options_sameorigin
def media(request, path):
    """Uploaded files, only for the logged-in user. SAMEORIGIN so PDFs open in the in-app viewer."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)


urlpatterns = [
    path("", core_views.dashboard, name="dashboard"),
    path("alertes/", core_views.alerts_view, name="alerts"),
    path("parametres/", settings_views.app_settings_view, name="app_settings"),
    path("aide/", settings_views.help_page, name="help"),
    path("a-propos/", settings_views.about, name="about"),
    path("parc/", include("fleet.urls")),
    path("ops/", include("ops.urls")),
    path("conformite/", include("compliance.urls")),
    path("missions/", include("missions.urls")),
    path("facturation/", include("billing.urls")),
    path("production/", include("studio.urls")),
    path("p/livraison/<uuid:token>/", studio_views.public_deliverable, name="public_deliverable"),
    path("p/devis/<uuid:token>/", billing_views.public_quote, name="public_quote"),
    path("p/devis/<uuid:token>/pdf/", billing_views.public_quote_pdf, name="public_quote_pdf"),
    path("connexion/", auth_views.LoginView.as_view(), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("sw.js", service_worker, name="service_worker"),
    path("healthz", login_not_required(lambda r: HttpResponse("ok")), name="healthz"),
    # Uploaded files (certificates, logs…) are private: served only to the logged-in user.
    path("media/<path:path>", media, name="media"),
]
