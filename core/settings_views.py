"""Paramètres (SMTP, alerts, identity), À propos and Aide pages."""

import platform

import django
from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMessage
from django.shortcuts import redirect, render

from . import config
from .crud import formfield_callback
from .models import AppSettings

SMTP_PRESETS = [
    ("Gmail", "smtp.gmail.com", 587, "starttls"),
    ("Outlook / Hotmail", "smtp-mail.outlook.com", 587, "starttls"),
    ("OVH", "ssl0.ovh.net", 465, "ssl"),
    ("IONOS", "smtp.ionos.fr", 587, "starttls"),
    ("Infomaniak", "mail.infomaniak.com", 587, "starttls"),
    ("Orange", "smtp.orange.fr", 465, "ssl"),
    ("Free", "smtp.free.fr", 587, "starttls"),
]


class AppSettingsForm(forms.ModelForm):
    smtp_password = forms.CharField(label="mot de passe", required=False, strip=False,
                                    widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
                                    help_text="chiffré en base, jamais réaffiché ; vide = inchangé. Gmail : mot de passe d'application.")
    smtp_password_clear = forms.BooleanField(label="effacer le mot de passe enregistré", required=False)

    class Meta:
        model = AppSettings
        exclude = []
        formfield_callback = formfield_callback

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("smtp_password_clear"):
            obj.smtp_password_enc = ""
        elif self.cleaned_data.get("smtp_password"):
            obj.smtp_password_enc = config.encrypt(self.cleaned_data["smtp_password"])
        if commit:
            obj.save()
        return obj


SECTIONS = [
    ("E-mail (SMTP)", "send", ["smtp_host", "smtp_port", "smtp_security", "smtp_user", "smtp_password",
                               "smtp_password_clear", "from_email", "reply_to", "bcc_self"]),
    ("Alertes", "alert", ["ntfy_url", "alert_email_to", "alert_days_before_expiry", "battery_cycle_warning"]),
    ("Appli", "drone", ["site_url", "app_name", "app_tagline"]),
]


def app_settings_view(request):
    obj = AppSettings.get()
    form = AppSettingsForm(request.POST or None, instance=obj)
    if request.method == "POST" and request.POST.get("action") == "test":
        to = request.POST.get("test_to", "").strip()
        if "@" not in to:
            messages.error(request, "Indique une adresse pour l'e-mail de test.")
        else:
            try:
                EmailMessage(f"{config.app_name()} : e-mail de test",
                             "Cet e-mail confirme que l'envoi depuis l'appli CYNEPROD fonctionne.\n\n"
                             "Devis, factures, relances et liens de livraison partiront avec ces réglages.",
                             config.from_email(), [to], reply_to=config.reply_to()).send()
                if config.email_configured():
                    messages.success(request, f"E-mail de test envoyé à {to}. Vérifie ta boîte (et les indésirables).")
                else:
                    messages.warning(request, "Aucun serveur SMTP : l'e-mail a seulement été écrit dans les logs du serveur.")
            except Exception as e:  # SMTP errors are shown as they are, they say what is wrong
                messages.error(request, f"Échec de l'envoi : {e}")
        return redirect("app_settings")
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Paramètres enregistrés.")
        return redirect("app_settings")
    return render(request, "core/settings.html", {
        "form": form,
        "sections": [(t, icon, [form[f] for f in fs]) for t, icon, fs in SECTIONS],
        "mail_ok": config.email_configured(), "has_password": bool(obj.smtp_password_enc),
        "smtp_from_page": bool(obj.smtp_host), "presets": SMTP_PRESETS,
        "test_to": (config.reply_to() or [""])[0],
    })


def about(request):
    return render(request, "core/about.html", {
        "python": platform.python_version(), "django": django.get_version(),
        "debug": settings.DEBUG, "mail_ok": config.email_configured(),
    })


def help_page(request):
    return render(request, "core/help.html")
