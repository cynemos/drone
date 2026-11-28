"""Effective configuration: Paramètres page (database) first, then .env / settings.py.

Secrets (SMTP password) are stored encrypted with a key derived from DJANGO_SECRET_KEY: changing that key
makes the stored password unreadable, it then has to be typed again."""

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import DatabaseError

log = logging.getLogger(__name__)


def _fernet():
    key = hashlib.sha256(f"cyneprod-settings:{settings.SECRET_KEY}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value):
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt(token):
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        log.warning("stored SMTP password cannot be decrypted (secret key changed?)")
        return ""


def app_settings():
    from .models import AppSettings

    try:
        return AppSettings.get()
    except DatabaseError:  # before migrations
        return AppSettings()


def smtp():
    """SMTP parameters from the Paramètres page, or None when no server is set there."""
    s = app_settings()
    if not s.smtp_host:
        return None
    return {"host": s.smtp_host, "port": s.smtp_port, "username": s.smtp_user,
            "password": decrypt(s.smtp_password_enc),
            "use_tls": s.smtp_security == "starttls", "use_ssl": s.smtp_security == "ssl"}


def email_configured():
    """True when e-mails really leave the server (SMTP set in Paramètres or in .env)."""
    if smtp():
        return True
    return settings.EMAIL_FALLBACK_BACKEND.endswith("smtp.EmailBackend") and bool(settings.EMAIL_HOST)


def from_email():
    s = app_settings()
    return s.from_email or (s.smtp_user if s.smtp_host and "@" in s.smtp_user else "") or settings.DEFAULT_FROM_EMAIL


def reply_to():
    s = app_settings()
    if s.reply_to:
        return [s.reply_to]
    from compliance.models import OperatorProfile

    op = OperatorProfile.get()
    return [op.email] if op.email else None


def bcc():
    s = app_settings()
    if not s.bcc_self:
        return None
    addr = s.reply_to or from_email()
    if "<" in addr:
        addr = addr.split("<", 1)[1].rstrip(">")
    return [addr] if "@" in addr else None


def ntfy_url():
    return app_settings().ntfy_url or settings.NTFY_URL


def alert_emails():
    v = app_settings().alert_email_to
    return [x.strip() for x in v.split(",") if x.strip()] if v else settings.ALERT_EMAIL_TO


def alert_days():
    return app_settings().alert_days_before_expiry or settings.ALERT_DAYS_BEFORE_EXPIRY


def battery_cycles():
    return app_settings().battery_cycle_warning or settings.BATTERY_CYCLE_WARNING


def site_url():
    return (app_settings().site_url or settings.SITE_URL).rstrip("/")


def app_name():
    return app_settings().app_name or settings.APP_NAME


def app_tagline():
    return app_settings().app_tagline or settings.APP_TAGLINE
