"""E-mail backend driven by the Paramètres page.

SMTP server set in the page: real SMTP with those settings. Otherwise: the backend named in .env
(EMAIL_FALLBACK_BACKEND, console by default, which only writes e-mails to the logs)."""

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.backends.smtp import EmailBackend as SMTPBackend
from django.utils.module_loading import import_string

from . import config


class ConfigurableBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently)
        conf = config.smtp()
        if conf:
            self.inner = SMTPBackend(fail_silently=fail_silently, timeout=20, **conf)
        else:
            self.inner = import_string(settings.EMAIL_FALLBACK_BACKEND)(fail_silently=fail_silently, **kwargs)

    def open(self):
        return self.inner.open()

    def close(self):
        return self.inner.close()

    def send_messages(self, email_messages):
        return self.inner.send_messages(email_messages)
