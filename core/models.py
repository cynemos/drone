from django.db import models


class AppSettings(models.Model):
    """App-wide settings edited in the Paramètres page (singleton). Empty fields fall back to the .env values."""

    class Security(models.TextChoices):
        STARTTLS = "starttls", "STARTTLS (port 587)"
        SSL = "ssl", "SSL/TLS (port 465)"
        NONE = "none", "Aucune (déconseillé)"

    # E-mail (SMTP)
    smtp_host = models.CharField("serveur SMTP", max_length=200, blank=True, help_text="ex. smtp.gmail.com, ssl0.ovh.net, smtp.ionos.fr")
    smtp_port = models.PositiveIntegerField("port", default=587)
    smtp_security = models.CharField("sécurité", max_length=10, choices=Security.choices, default=Security.STARTTLS)
    smtp_user = models.CharField("identifiant", max_length=200, blank=True, help_text="souvent l'adresse e-mail complète")
    smtp_password_enc = models.TextField(blank=True, editable=False)  # Fernet-encrypted, see core.config
    from_email = models.CharField("adresse d'expédition", max_length=200, blank=True,
                                  help_text="ex. CYNEPROD <contact@cyneprod.org> ; vide = identifiant SMTP")
    reply_to = models.EmailField("répondre à", blank=True, help_text="vide = e-mail du profil exploitant")
    bcc_self = models.BooleanField("copie cachée à moi-même", default=False,
                                   help_text="garde une trace de chaque e-mail client dans ta boîte")

    # Alerts
    ntfy_url = models.URLField("canal ntfy", blank=True, help_text="ex. https://ntfy.sh/mon-canal-secret : notification quotidienne sur le téléphone")
    alert_email_to = models.CharField("e-mail du récapitulatif", max_length=300, blank=True,
                                      help_text="une ou plusieurs adresses séparées par des virgules")
    alert_days_before_expiry = models.PositiveIntegerField("alerte avant échéance (jours)", null=True, blank=True,
                                                           help_text="certificats, documents, assurance ; vide = 60")
    battery_cycle_warning = models.PositiveIntegerField("alerte batterie au-delà de (cycles)", null=True, blank=True,
                                                        help_text="vide = 200")

    # Identity
    site_url = models.URLField("adresse publique de l'appli", blank=True,
                               help_text="utilisée dans les liens envoyés aux clients ; vide = https://drone.cyneprod.org")
    app_name = models.CharField("nom de l'appli", max_length=60, blank=True, help_text="vide = « Moteur ! »")
    app_tagline = models.CharField("slogan", max_length=120, blank=True, help_text="vide = « Silence, on vole. »")

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "paramètres"

    def __str__(self):
        return "Paramètres"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
