"""Clients, quotes, invoices (micro-entrepreneur, franchise en base de TVA) and cash receipts."""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import models, transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

CENT = Decimal("0.01")
VAT_MENTION = "TVA non applicable, art. 293 B du CGI"


def money(v):
    return (v or Decimal(0)).quantize(CENT, rounding=ROUND_HALF_UP)


class FiscalSettings(models.Model):
    """Single row: micro-entreprise rates, thresholds and invoice mentions. Defaults = 2026 values, to check yearly."""

    class Frequency(models.TextChoices):
        MONTHLY = "monthly", "Mensuelle"
        QUARTERLY = "quarterly", "Trimestrielle"

    ca_ceiling = models.DecimalField("plafond de CA micro (€)", max_digits=10, decimal_places=2, default=Decimal("83600"),
                                     help_text="Prestations de services BNC/BIC, 2026.")
    vat_threshold = models.DecimalField("seuil de franchise de TVA (€)", max_digits=10, decimal_places=2,
                                        default=Decimal("37500"))
    vat_threshold_major = models.DecimalField("seuil majoré de TVA (€)", max_digits=10, decimal_places=2,
                                              default=Decimal("41250"),
                                              help_text="Au-delà, la TVA est due dès le jour du dépassement.")
    social_rate = models.DecimalField("taux de cotisations sociales (%)", max_digits=5, decimal_places=2,
                                      default=Decimal("25.6"), help_text="BNC SSI 2026 (libéral non réglementé).")
    cfp_rate = models.DecimalField("formation professionnelle CFP (%)", max_digits=5, decimal_places=2, default=Decimal("0.2"))
    vl = models.BooleanField("versement libératoire de l'impôt", default=False)
    vl_rate = models.DecimalField("taux du versement libératoire (%)", max_digits=5, decimal_places=2, default=Decimal("2.2"))
    acre_until = models.DateField("ACRE jusqu'au", null=True, blank=True)
    acre_reduction = models.DecimalField("réduction ACRE (%)", max_digits=5, decimal_places=2, default=Decimal("50"),
                                         help_text="Part des cotisations sociales exonérée pendant l'ACRE.")
    frequency = models.CharField("déclaration URSSAF", max_length=10, choices=Frequency.choices, default=Frequency.QUARTERLY)
    payment_days = models.PositiveIntegerField("délai de paiement (jours)", default=30)
    quote_validity_days = models.PositiveIntegerField("validité des devis (jours)", default=30)
    iban = models.CharField("IBAN", max_length=40, blank=True)
    bic = models.CharField("BIC", max_length=15, blank=True)
    bank = models.CharField("banque", max_length=80, blank=True)
    late_terms = models.TextField(
        "conditions de retard", blank=True,
        default="En cas de retard de paiement : pénalités au taux de 3 fois le taux d'intérêt légal et, pour les "
                "clients professionnels, indemnité forfaitaire pour frais de recouvrement de 40 € (art. L441-10 "
                "du Code de commerce). Pas d'escompte pour paiement anticipé.")
    footer = models.TextField("pied de page", blank=True, help_text="ex. assurance RC professionnelle, site web.")

    class Meta:
        verbose_name = "paramètres micro-entreprise"

    def __str__(self):
        return "Paramètres micro-entreprise"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def rate_on(self, day):
        """Total contribution rate (%) applied to receipts of that day."""
        social = self.social_rate
        if self.acre_until and day <= self.acre_until:
            social = social * (100 - self.acre_reduction) / 100
        return social + self.cfp_rate + (self.vl_rate if self.vl else 0)


class Client(models.Model):
    class Kind(models.TextChoices):
        PRO = "pro", "Professionnel"
        PRIVATE = "private", "Particulier"
        PUBLIC = "public", "Organisme public"

    name = models.CharField("nom / raison sociale", max_length=200)
    kind = models.CharField("type", max_length=10, choices=Kind.choices, default=Kind.PRO)
    contact = models.CharField("contact", max_length=150, blank=True)
    siret = models.CharField("SIRET / SIREN", max_length=20, blank=True)
    vat_number = models.CharField("n° de TVA intracommunautaire", max_length=20, blank=True)
    address = models.CharField("adresse", max_length=255, blank=True)
    postcode = models.CharField("code postal", max_length=10, blank=True)
    city = models.CharField("ville", max_length=120, blank=True)
    country = models.CharField("pays (code ISO)", max_length=2, default="FR")
    email = models.EmailField("e-mail", blank=True)
    phone = models.CharField("téléphone", max_length=30, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "client"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("billing:client_edit", args=[self.pk])

    @property
    def address_lines(self):
        return [x for x in [self.address, f"{self.postcode} {self.city}".strip(),
                            "" if self.country == "FR" else self.country] if x]


class Unit(models.TextChoices):
    FLAT = "flat", "forfait"
    HOUR = "hour", "h"
    DAY = "day", "jour"
    HALF_DAY = "half", "demi-journée"
    UNIT = "unit", "unité"
    KM = "km", "km"
    MIN = "min", "min"


# UN/ECE Recommendation 20 unit codes for Factur-X
UNIT_CODES = {"flat": "C62", "hour": "HUR", "day": "DAY", "half": "C62", "unit": "C62", "km": "KMT", "min": "MIN"}


class LineBase(models.Model):
    position = models.PositiveIntegerField(default=0)
    description = models.CharField("désignation", max_length=300)
    quantity = models.DecimalField("qté", max_digits=10, decimal_places=2, default=Decimal(1))
    unit = models.CharField("unité", max_length=5, choices=Unit.choices, default=Unit.FLAT)
    unit_price = models.DecimalField("prix unitaire (€)", max_digits=10, decimal_places=2, default=Decimal(0))

    class Meta:
        abstract = True
        ordering = ["position", "pk"]

    def __str__(self):
        return self.description

    @property
    def total(self):
        return money((self.quantity or 0) * (self.unit_price or 0))


class PieceMixin:
    @property
    def total(self):
        return money(sum((ln.total for ln in self.lines.all()), Decimal(0)))


class Quote(PieceMixin, models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        SENT = "sent", "Envoyé"
        ACCEPTED = "accepted", "Accepté"
        REFUSED = "refused", "Refusé"
        INVOICED = "invoiced", "Facturé"

    number = models.CharField("n° de devis", max_length=20, unique=True, editable=False)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="quotes")
    mission = models.ForeignKey("missions.Mission", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="quotes")
    date = models.DateField(default=timezone.localdate)
    valid_until = models.DateField("valable jusqu'au", null=True, blank=True)
    subject = models.CharField("objet", max_length=200)
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField("conditions / remarques", blank=True)

    class Meta:
        ordering = ["-date", "-number"]
        verbose_name = "devis"
        verbose_name_plural = "devis"

    def __str__(self):
        return f"{self.number} · {self.subject}"

    def get_absolute_url(self):
        return reverse("billing:quote_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            year = (self.date or timezone.localdate()).year
            n = Quote.objects.filter(number__startswith=f"D{year}-").count() + 1
            while Quote.objects.filter(number=f"D{year}-{n:03d}").exists():
                n += 1
            self.number = f"D{year}-{n:03d}"
        if not self.valid_until:
            self.valid_until = (self.date or timezone.localdate()) + timedelta(days=FiscalSettings.get().quote_validity_days)
        super().save(*args, **kwargs)


class QuoteLine(LineBase):
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name="lines")


class Invoice(PieceMixin, models.Model):
    class Kind(models.TextChoices):
        INVOICE = "invoice", "Facture"
        CREDIT = "credit", "Avoir"

    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        ISSUED = "issued", "Émise"
        PAID = "paid", "Payée"
        CANCELLED = "cancelled", "Annulée (avoir)"

    number = models.CharField("n° de facture", max_length=20, blank=True, editable=False,
                              help_text="Attribué à l'émission, en continu et sans trou.")
    kind = models.CharField("type", max_length=8, choices=Kind.choices, default=Kind.INVOICE, editable=False)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="invoices")
    quote = models.ForeignKey(Quote, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices",
                              verbose_name="devis")
    mission = models.ForeignKey("missions.Mission", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="invoices")
    credited = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="credit_notes",
                                 editable=False, verbose_name="facture d'origine")
    date = models.DateField("date d'émission", default=timezone.localdate)
    service_date = models.DateField("date de la prestation", null=True, blank=True)
    due_date = models.DateField("échéance", null=True, blank=True)
    subject = models.CharField("objet", max_length=200)
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.DRAFT, editable=False)
    notes = models.TextField("remarques", blank=True)
    issued_at = models.DateTimeField(null=True, blank=True, editable=False)
    pdf = models.FileField("PDF Factur-X", upload_to="factures/%Y/", blank=True, editable=False)

    class Meta:
        ordering = ["-date", "-number", "-pk"]
        verbose_name = "facture"
        constraints = [models.UniqueConstraint(fields=["number"], condition=~models.Q(number=""), name="invoice_number_unique")]

    def __str__(self):
        return f"{self.number or 'Brouillon'} · {self.subject}"

    def get_absolute_url(self):
        return reverse("billing:invoice_detail", args=[self.pk])

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def sign(self):
        return -1 if self.kind == self.Kind.CREDIT else 1

    @property
    def paid_amount(self):
        return money(self.payments.aggregate(s=Sum("amount"))["s"])

    @property
    def balance(self):
        return money(self.total - self.paid_amount)

    @property
    def overdue(self):
        return (self.status == self.Status.ISSUED and self.kind == self.Kind.INVOICE and self.due_date
                and self.due_date < timezone.localdate() and self.balance > 0)

    def issue(self):
        """Freeze the invoice: continuous number (gap-free, per year), dates, status. PDF built by the caller."""
        if not self.is_draft:
            raise ValueError("Facture déjà émise.")
        with transaction.atomic():
            year = self.date.year
            nums = (Invoice.objects.select_for_update().filter(number__startswith=f"F{year}-")
                    .values_list("number", flat=True))
            last = max((int(n.split("-")[1]) for n in nums), default=0)
            self.number = f"F{year}-{last + 1:04d}"
            self.service_date = self.service_date or self.date
            if not self.due_date:
                self.due_date = self.date + timedelta(days=FiscalSettings.get().payment_days)
            self.status = self.Status.ISSUED
            self.issued_at = timezone.now()
            self.save()

    def refresh_paid(self):
        if self.status == self.Status.ISSUED and self.kind == self.Kind.INVOICE and self.balance <= 0:
            self.status = self.Status.PAID
            self.save(update_fields=["status"])
        elif self.status == self.Status.PAID and self.balance > 0:
            self.status = self.Status.ISSUED
            self.save(update_fields=["status"])


class InvoiceLine(LineBase):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")


class Payment(models.Model):
    """One cash receipt: the micro-entrepreneur's livre des recettes and the URSSAF base (encaissements)."""

    class Method(models.TextChoices):
        TRANSFER = "transfer", "Virement"
        CARD = "card", "Carte bancaire"
        CHEQUE = "cheque", "Chèque"
        CASH = "cash", "Espèces"
        OTHER = "other", "Autre"

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments", verbose_name="facture")
    date = models.DateField("date d'encaissement", default=timezone.localdate)
    amount = models.DecimalField("montant (€)", max_digits=10, decimal_places=2,
                                 help_text="Négatif pour un remboursement (avoir).")
    method = models.CharField("mode de règlement", max_length=10, choices=Method.choices, default=Method.TRANSFER)
    reference = models.CharField("référence", max_length=100, blank=True)

    class Meta:
        ordering = ["date", "pk"]
        verbose_name = "encaissement"

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.amount} €"
