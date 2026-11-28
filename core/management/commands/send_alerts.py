"""Send the current alert list by ntfy and/or e-mail. Run daily (see docker-compose 'scheduler')."""

import urllib.request

from django.core.mail import send_mail
from django.core.management.base import BaseCommand

from core import config
from core.alerts import collect_alerts


class Command(BaseCommand):
    help = "Envoie les alertes CYNEPROD (ntfy / e-mail)"

    def handle(self, *args, **opts):
        from billing.mailer import run_reminders

        for line in run_reminders():
            self.stdout.write(line)
        alerts = collect_alerts()
        if not alerts:
            self.stdout.write("Aucune alerte.")
            return
        body = "\n".join(f"[{a['category']}] {a['message']}" for a in alerts)
        title = f"CYNEPROD : {len(alerts)} alerte(s)"
        if config.ntfy_url():
            req = urllib.request.Request(
                config.ntfy_url(), data=body.encode(), method="POST",
                headers={"Title": title.encode("utf-8").decode("latin-1", "ignore"),
                         "Priority": "high" if any(a["level"] == "danger" for a in alerts) else "default",
                         "Tags": "helicopter"},
            )
            urllib.request.urlopen(req, timeout=10)
            self.stdout.write("ntfy envoyé.")
        if config.alert_emails():
            send_mail(title, body, config.from_email(), config.alert_emails())
            self.stdout.write("E-mail envoyé.")
        self.stdout.write(body)
