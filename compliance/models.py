from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core import config

from fleet.models import Aircraft


class ExpiringMixin(models.Model):
    expires_on = models.DateField("expire le", null=True, blank=True)

    class Meta:
        abstract = True

    @property
    def days_left(self):
        if not self.expires_on:
            return None
        return (self.expires_on - timezone.localdate()).days

    @property
    def expiry_state(self):
        d = self.days_left
        if d is None:
            return "none"
        if d < 0:
            return "expired"
        if d <= config.alert_days():
            return "soon"
        return "ok"


class OperatorProfile(models.Model):
    """Single row: the operator / pilot identity used in mission files."""

    trade_name = models.CharField("nom commercial", max_length=150, default="CYNEPROD")
    legal_name = models.CharField("nom / raison sociale", max_length=150, blank=True)
    pilot_name = models.CharField("télépilote", max_length=150, blank=True)
    siret = models.CharField("SIRET", max_length=20, blank=True)
    siren = models.CharField("SIREN", max_length=12, blank=True)
    naf = models.CharField("code NAF / activité", max_length=120, blank=True)
    activity_start = models.DateField("début d'activité", null=True, blank=True)
    activity_end = models.DateField("cessation d'activité", null=True, blank=True,
                                    help_text="Rempli par une formalité de cessation (Guichet unique). Vider en cas de réimmatriculation.")
    activity_description = models.CharField("description de l'activité", max_length=250, blank=True)
    operator_number = models.CharField("n° d'exploitant UAS (FRA…)", max_length=50, blank=True)
    operator_registered_on = models.DateField("exploitant enregistré le", null=True, blank=True)
    operator_expires_on = models.DateField("enregistrement exploitant valable jusqu'au", null=True, blank=True)
    sts_declaration = models.BooleanField("déclaration STS valide", null=True, blank=True)
    address = models.TextField("adresse", blank=True)
    phone = models.CharField("téléphone", max_length=30, blank=True)
    email = models.EmailField("e-mail", blank=True)
    website = models.URLField("site web", blank=True)

    class Meta:
        verbose_name = "profil exploitant"

    def __str__(self):
        return self.trade_name

    def get_absolute_url(self):
        return reverse("compliance:profile")

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Certificate(ExpiringMixin):
    class Kind(models.TextChoices):
        A1A3 = "A1A3", "Formation en ligne A1/A3 (catégorie Ouverte)"
        A2 = "A2", "Certificat d'aptitude A2"
        CATT = "CATT", "CATT – certificat théorique télépilote (STS)"
        STS01 = "STS-01", "Attestation pratique STS-01"
        STS02 = "STS-02", "Attestation pratique STS-02"
        LOISIR = "loisir", "Attestation de suivi de formation (télépilote loisir)"
        LEGACY = "legacy", "Ancien titre national (théorique / attestation de suivi)"
        RADIO = "radio", "Certificat radio / phraséologie"
        FIRST_AID = "first_aid", "Secourisme"
        OTHER = "other", "Autre"

    kind = models.CharField("type", max_length=12, choices=Kind.choices)
    number = models.CharField("numéro", max_length=100, blank=True)
    issuer = models.CharField("délivré par", max_length=150, blank=True, help_text="DGAC, organisme de formation…")
    issued_on = models.DateField("délivré le", null=True, blank=True)
    file = models.FileField("PDF du certificat", upload_to="certificates/", blank=True)
    extracted = models.JSONField("données lues dans le PDF", default=dict, blank=True, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "certificat télépilote"
        ordering = ["expires_on"]

    def __str__(self):
        return self.get_kind_display() + (f" n° {self.number}" if self.number else "")

    def get_absolute_url(self):
        return reverse("compliance:certificate_detail", args=[self.pk])

    get_detail_url = get_absolute_url


class Document(ExpiringMixin):
    class Category(models.TextChoices):
        OPERATOR = "operator", "Enregistrement exploitant UAS (FRA…)"
        AIRCRAFT_REG = "aircraft_reg", "Enregistrement aéronef AlphaTango"
        INSURANCE = "insurance", "Assurance RC"
        MANEX = "manex", "MANEX / manuel d'exploitation"
        DECLARATION = "declaration", "Déclaration d'activité / STS"
        AUTHORISATION = "authorisation", "Autorisation (préfecture, CTR, militaire…)"
        COMPANY = "company", "Entreprise (URSSAF, Kbis, SIRENE)"
        INVOICE = "invoice", "Facture d'achat"
        MANUAL = "manual", "Notice constructeur"
        OTHER = "other", "Autre"

    title = models.CharField("titre", max_length=200, blank=True, help_text="Vide = rempli depuis le PDF ou le nom du fichier")
    category = models.CharField("catégorie", max_length=20, choices=Category.choices)
    reference = models.CharField("référence / n° de police", max_length=150, blank=True)
    aircraft = models.ManyToManyField(Aircraft, related_name="documents", blank=True, verbose_name="aéronefs concernés")
    issued_on = models.DateField("date", null=True, blank=True)
    file = models.FileField("fichier", upload_to="documents/%Y/", blank=True,
                            help_text="PDF AlphaTango : modèle, n° UAS-FR et dates sont lus automatiquement")
    extracted = models.JSONField("données lues dans le PDF", default=dict, blank=True, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "document"
        ordering = ["category", "title"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("compliance:document_detail", args=[self.pk])

    get_detail_url = get_absolute_url
