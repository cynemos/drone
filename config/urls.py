from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.urls import include, path
from django.views.static import serve

from core import views as core_views

urlpatterns = [
    path("", core_views.dashboard, name="dashboard"),
    path("alertes/", core_views.alerts_view, name="alerts"),
    path("parc/", include("fleet.urls")),
    path("ops/", include("ops.urls")),
    path("conformite/", include("compliance.urls")),
    path("missions/", include("missions.urls")),
    path("connexion/", auth_views.LoginView.as_view(), name="login"),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("healthz", login_not_required(lambda r: HttpResponse("ok")), name="healthz"),
    # Uploaded files (certificates, logs…) are private: served only to the logged-in user.
    path("media/<path:path>", serve, {"document_root": settings.MEDIA_ROOT}),
]
