from django.contrib.auth.models import User
from django.core import mail
from django.core.mail import get_connection
from django.test import TestCase, override_settings
from django.urls import reverse

from . import config
from .models import AppSettings


class SettingsPageTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("p", password="x" * 14))

    def post(self, **extra):
        data = {"smtp_host": "smtp.example.org", "smtp_port": 587, "smtp_security": "starttls",
                "smtp_user": "pilote@example.org", "smtp_password": "s3cret-app-pass", "from_email": "",
                "reply_to": "", "ntfy_url": "", "alert_email_to": "a@example.org, b@example.org",
                "alert_days_before_expiry": 30, "battery_cycle_warning": "", "site_url": "",
                "app_name": "", "app_tagline": ""}
        data.update(extra)
        return self.client.post(reverse("app_settings"), data)

    def test_password_encrypted_kept_and_cleared(self):
        self.assertEqual(self.client.get(reverse("app_settings")).status_code, 200)
        self.post()
        s = AppSettings.get()
        self.assertNotIn("s3cret", s.smtp_password_enc)
        self.assertEqual(config.smtp()["password"], "s3cret-app-pass")
        self.assertNotContains(self.client.get(reverse("app_settings")), "s3cret")
        self.post(smtp_password="")  # empty = unchanged
        self.assertEqual(config.smtp()["password"], "s3cret-app-pass")
        self.assertEqual(config.from_email(), "pilote@example.org")
        self.assertEqual(config.alert_emails(), ["a@example.org", "b@example.org"])
        self.assertEqual(config.alert_days(), 30)
        self.assertTrue(config.email_configured())
        self.post(smtp_password_clear="on")
        self.assertEqual(config.smtp()["password"], "")

    @override_settings(EMAIL_BACKEND="core.mail.ConfigurableBackend",
                       EMAIL_FALLBACK_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_backend_uses_page_settings_else_fallback(self):
        conn = get_connection()
        self.assertIn("locmem", type(conn.inner).__module__)
        self.client.post(reverse("app_settings"), {"action": "test", "test_to": "moi@example.org"}, follow=True)
        self.assertEqual(len(mail.outbox), 1)
        self.post(smtp_security="ssl", smtp_port=465)
        conn = get_connection()
        self.assertEqual((type(conn.inner).__name__, conn.inner.host, conn.inner.port, conn.inner.use_ssl),
                         ("EmailBackend", "smtp.example.org", 465, True))
        self.assertEqual(conn.inner.password, "s3cret-app-pass")

    def test_about_help_and_identity(self):
        self.post(app_name="Clap !", app_tagline="Action.")
        page = self.client.get(reverse("about"))
        self.assertContains(page, "Clap !")
        self.assertContains(page, "Action.")
        help_page = self.client.get(reverse("help"))
        for words in ("Carnet de vol", "Factur-X", "Production vidéo", "hors ligne", "SMTP"):
            self.assertContains(help_page, words)
        self.assertContains(self.client.get(reverse("dashboard")), reverse("help"))
