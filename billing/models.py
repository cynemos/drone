"""Clients, prospects, quotes, invoices (franchise en base de TVA or normal VAT), receipts, expenses."""

import uuid
from collections import defaultdict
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
    """Single row: micro-entreprise rates, thresholds, VAT regime and invoice mentions. Defaults = 2026 values."""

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
    vat_liable = models.BooleanField("assujetti à la TVA", default=False,
                                     help_text="À cocher seulement après dépassement de la franchise : les nouveaux devis "
                                               "et factures portent alors la TVA. Les pièces existantes ne changent pas.")
    vat_number = models.CharField("n° de TVA intracommunautaire", max_length=20, blank=True)
    default_vat_rate = models.DecimalField("taux de TVA par défaut (%)", max_digits=4, decimal_places=2, default=Decimal("20"))
    social_rate = models.DecimalField("taux de cotisations sociales (%)", max_digits=5, decimal_places=2,
                                      default=Decimal("25.6"), help_text="BNC SSI 2026 (libéral non réglementé).")
    cfp_rate = models.DecimalField("formation professionnelle CFP (%)", max_digits=5, decimal_places=2, default=Decimal("0.2"))
    vl = models.BooleanField("versement libératoire de l'impôt", default=False)
    vl_rate = models.DecimalField("taux du versement libératoire (%)", max_digits=5, decimal_places=2, default=Decimal("2.2"))
    acre_until = models.DateField("ACRE jusqu'au", null=True, blank=True)
    acre_reduction = models.DecimalField("réduction ACRE (%)", max_digits=5, decimal_places=2, default=Decimal("50"),
                                         help_text="Part des cotisations sociales exonérée pendant l'ACRE.")
    frequency = models.CharField("déclaration URSSAF", max_length=10, choices=Frequency.choices, default=Frequency.QUARTERLY)
    cfe_exempt_until = models.PositiveIntegerField("CFE exonérée jusqu'en (année)", null=True, blank=True,
                                                   help_text="Année de création : exonérée. Laisser vide sinon.")
    tax_return_date = models.DateField("date limite de déclaration des revenus", null=True, blank=True,
                                       help_text="Selon ton département (fin mai / début juin). Vide = 31 mai estimé.")
    payment_days = models.PositiveIntegerField("délai de paiement (jours)", default=30)
    quote_validity_days = models.PositiveIntegerField("validité des devis (jours)", default=30)
    deposit_pct = models.PositiveIntegerField("acompte par défaut (%)", default=30)
    hourly_rate = models.DecimalField("taux horaire post-production (€ HT)", max_digits=8, decimal_places=2,
                                      default=Decimal("60"))
    auto_reminders = models.BooleanField("relances automatiques des impayés", default=False,
                                         help_text="Envoi par e-mail au client, chaque matin, aux paliers ci-dessous.")
    reminder_days = models.CharField("paliers de relance (jours après échéance)", max_length=40, default="7,21,45")
    quote_followup_days = models.PositiveIntegerField("relancer un devis sans réponse après (jours)", default=10)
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

    @property
    def reminder_steps(self):
        return sorted({int(x) for x in self.reminder_days.replace(";", ",").split(",") if x.strip().isdigit()})

    @property
    def regime(self):
        return "normal" if self.vat_liable else "franchise"


class Client(models.Model):
    class Kind(models.TextChoices):
        PRO = "pro", "Professionnel"
        PRIVATE = "private", "Particulier"
        PUBLIC = "public", "Organisme public"

    class Status(models.TextChoices):
        PROSPECT = "prospect", "Prospect"
        ACTIVE = "active", "Client"
        INACTIVE = "inactive", "Inactif"

    name = models.CharField("nom / raison sociale", max_length=200)
    kind = models.CharField("type", max_length=10, choices=Kind.choices, default=Kind.PRO)
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.ACTIVE)
    source = models.CharField("origine", max_length=120, blank=True, help_text="ex. bouche-à-oreille, site web, salon")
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
        return reverse("billing:client_detail", args=[self.pk])

    @property
    def address_lines(self):
        return [x for x in [self.address, f"{self.postcode} {self.city}".strip(),
                            "" if self.country == "FR" else self.country] if x]


class Interaction(models.Model):
    """Prospecting / customer follow-up: calls, e-mails, meetings, with an optional next action."""

    class Kind(models.TextChoices):
        CALL = "call", "Appel"
        EMAIL = "email", "E-mail"
        MEETING = "meeting", "Rendez-vous"
        VISIT = "visit", "Repérage / visite"
        NOTE = "note", "Note"

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="interactions")
    date = models.DateField(default=timezone.localdate)
    kind = models.CharField("type", max_length=10, choices=Kind.choices, default=Kind.CALL)
    summary = models.TextField("résumé")
    next_action = models.CharField("prochaine action", max_length=200, blank=True)
    next_date = models.DateField("à faire le", null=True, blank=True)
    done = models.BooleanField("faite", default=False)

    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "suivi client"

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.get_kind_display()} · {self.client}"

    def get_absolute_url(self):
        return self.client.get_absolute_url()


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


class Service(models.Model):
    """Price list: one click to add a standard line to a quote or invoice."""

    class Category(models.TextChoices):
        SHOOT = "shoot", "Prise de vues"
        POST = "post", "Post-production"
        TRAVEL = "travel", "Déplacement"
        ADMIN = "admin", "Démarches / préparation"
        OTHER = "other", "Autre"

    name = models.CharField("prestation", max_length=200)
    category = models.CharField("catégorie", max_length=10, choices=Category.choices, default=Category.SHOOT)
    description = models.CharField("désignation sur la facture", max_length=300, blank=True,
                                   help_text="Vide = nom de la prestation.")
    unit = models.CharField("unité", max_length=5, choices=Unit.choices, default=Unit.FLAT)
    unit_price = models.DecimalField("prix unitaire HT (€)", max_digits=10, decimal_places=2)
    active = models.BooleanField("active", default=True)

    class Meta:
        ordering = ["category", "name"]
        verbose_name = "prestation du catalogue"

    def __str__(self):
        return f"{self.name} · {self.unit_price} €/{self.get_unit_display()}"

    def get_absolute_url(self):
        return reverse("billing:service_list")


class Clause(models.Model):
    """Reusable contract clauses printed on quotes (image rights, owner authorisation, weather…)."""

    class Kind(models.TextChoices):
        RIGHTS = "rights", "Cession de droits d'auteur"
        IMAGE = "image", "Droit à l'image"
        OWNER = "owner", "Autorisation du propriétaire / captation"
        WEATHER = "weather", "Météo / report"
        CANCEL = "cancel", "Annulation"
        OTHER = "other", "Autre"

    title = models.CharField("titre", max_length=150)
    kind = models.CharField("type", max_length=10, choices=Kind.choices, default=Kind.OTHER)
    text = models.TextField("texte")
    default = models.BooleanField("ajoutée par défaut aux nouveaux devis", default=False)

    class Meta:
        ordering = ["kind", "title"]
        verbose_name = "clause"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("billing:clause_list")


class LineBase(models.Model):
    position = models.PositiveIntegerField(default=0)
    description = models.CharField("désignation", max_length=300)
    quantity = models.DecimalField("qté", max_digits=10, decimal_places=2, default=Decimal(1))
    unit = models.CharField("unité", max_length=5, choices=Unit.choices, default=Unit.FLAT)
    unit_price = models.DecimalField("prix unitaire HT (€)", max_digits=10, decimal_places=2, default=Decimal(0))
    vat_rate = models.DecimalField("TVA %", max_digits=4, decimal_places=2, default=Decimal(0))

    class Meta:
        abstract = True
        ordering = ["position", "pk"]

    def __str__(self):
        return self.description

    @property
    def total(self):
        return money((self.quantity or 0) * (self.unit_price or 0))


class PieceMixin:
    """Totals shared by quotes and invoices. `total` is the amount to pay (TTC; = HT under the franchise)."""

    @property
    def vat_applies(self):
        return self.vat_regime == "normal"

    @property
    def total_ht(self):
        return money(sum((ln.total for ln in self.lines.all()), Decimal(0)))

    @property
    def vat_breakdown(self):
        """[(rate, basis, vat)] grouped by rate (EN 16931: VAT computed on the basis of each rate)."""
        if not self.vat_applies:
            return []
        groups = defaultdict(Decimal)
        for ln in self.lines.all():
            groups[ln.vat_rate] += ln.total
        return [(rate, money(b), money(b * rate / 100)) for rate, b in sorted(groups.items())]

    @property
    def total_vat(self):
        return money(sum((v for _, _, v in self.vat_breakdown), Decimal(0)))

    @property
    def total(self):
        return money(self.total_ht + self.total_vat)

    def init_regime(self):
        if not self.pk and not self.vat_regime:
            self.vat_regime = FiscalSettings.get().regime


REGIMES = [("franchise", "Franchise en base (art. 293 B)"), ("normal", "TVA applicable")]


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
    vat_regime = models.CharField("régime de TVA", max_length=10, choices=REGIMES, blank=True, editable=False)
    deposit_pct = models.PositiveIntegerField("acompte demandé (%)", default=0,
                                              help_text="0 = pas d'acompte. Affiché sur le devis.")
    clauses = models.ManyToManyField(Clause, blank=True, related_name="quotes", verbose_name="clauses")
    notes = models.TextField("conditions / remarques", blank=True)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    answered_at = models.DateTimeField(null=True, blank=True, editable=False)
    accepted_by = models.CharField("accepté par", max_length=150, blank=True, editable=False)
    accepted_ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    client_comment = models.TextField("commentaire du client", blank=True, editable=False)

    class Meta:
        ordering = ["-date", "-number"]
        verbose_name = "devis"
        verbose_name_plural = "devis"

    def __str__(self):
        return f"{self.number} · {self.subject}"

    def get_absolute_url(self):
        return reverse("billing:quote_detail", args=[self.pk])

    def get_public_url(self):
        return reverse("public_quote", args=[self.token])

    @property
    def deposit_amount(self):
        return money(self.total * self.deposit_pct / 100)

    def save(self, *args, **kwargs):
        self.init_regime()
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
        DEPOSIT = "deposit", "Facture d'acompte"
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
    vat_regime = models.CharField("régime de TVA", max_length=10, choices=REGIMES, blank=True, editable=False)
    prepaid = models.DecimalField("acomptes déduits (€)", max_digits=10, decimal_places=2, default=Decimal(0),
                                  editable=False)
    notes = models.TextField("remarques", blank=True)
    issued_at = models.DateTimeField(null=True, blank=True, editable=False)
    pdf = models.FileField("PDF Factur-X", upload_to="factures/%Y/", blank=True, editable=False)

    class Meta:
        ordering = ["-date", "-number", "-pk"]
        verbose_name = "facture"
        constraints = [models.UniqueConstraint(fields=["number"], condition=~models.Q(number=""), name="invoice_number_unique")]

    def __str__(self):
        return f"{self.number or 'Brouillon'} · {self.subject}"

    def save(self, *args, **kwargs):
        self.init_regime()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("billing:invoice_detail", args=[self.pk])

    @property
    def label(self):
        return {"credit": "Avoir", "deposit": "Facture d'acompte"}.get(self.kind, "Facture")

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def sign(self):
        return -1 if self.kind == self.Kind.CREDIT else 1

    @property
    def due_total(self):
        """Net to pay: total minus deposits already invoiced for the same quote."""
        return money(self.total - self.prepaid)

    @property
    def paid_amount(self):
        return money(self.payments.aggregate(s=Sum("amount"))["s"])

    @property
    def balance(self):
        return money(self.due_total - self.paid_amount)

    @property
    def payable(self):
        return self.kind in (self.Kind.INVOICE, self.Kind.DEPOSIT)

    @property
    def overdue(self):
        return (self.status == self.Status.ISSUED and self.payable and self.due_date
                and self.due_date < timezone.localdate() and self.balance > 0)

    def deposit_invoices(self):
        if self.kind != self.Kind.INVOICE or not self.quote_id:
            return Invoice.objects.none()
        return (Invoice.objects.filter(quote_id=self.quote_id, kind=self.Kind.DEPOSIT)
                .exclude(status__in=[self.Status.DRAFT, self.Status.CANCELLED]).exclude(pk=self.pk))

    def issue(self):
        """Freeze the invoice: continuous number (gap-free, per year), dates, deposits, status."""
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
            self.prepaid = money(sum((d.total for d in self.deposit_invoices()), Decimal(0)))
            self.status = self.Status.ISSUED
            self.issued_at = timezone.now()
            self.save()

    def refresh_paid(self):
        if self.status == self.Status.ISSUED and self.payable and self.balance <= 0:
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

    @property
    def amount_ht(self):
        """Turnover part of the receipt (micro CA is declared excluding VAT)."""
        inv = self.invoice
        if not inv.vat_applies or not inv.total:
            return self.amount
        return money(self.amount * inv.total_ht / inv.total)


class EmailLog(models.Model):
    class Kind(models.TextChoices):
        QUOTE = "quote", "Envoi de devis"
        INVOICE = "invoice", "Envoi de facture"
        REMINDER = "reminder", "Relance d'impayé"
        FOLLOWUP = "followup", "Relance de devis"
        DELIVERABLE = "deliverable", "Livraison"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="emails", null=True, blank=True)
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name="emails", null=True, blank=True)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="emails", null=True, blank=True)
    step = models.PositiveIntegerField("palier (jours)", null=True, blank=True)
    to = models.CharField("destinataire", max_length=254)
    subject = models.CharField("objet", max_length=250)
    sent_at = models.DateTimeField(default=timezone.now)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-sent_at"]
        verbose_name = "e-mail envoyé"

    def __str__(self):
        return f"{self.sent_at:%d/%m/%Y} · {self.get_kind_display()} · {self.to}"


class Expense(models.Model):
    """Business expenses (not needed for micro taxes, used for profitability and the cost of a flight hour)."""

    class Category(models.TextChoices):
        EQUIPMENT = "equipment", "Matériel (drone, caméra, ordinateur)"
        PARTS = "parts", "Pièces / consommables"
        INSURANCE = "insurance", "Assurance"
        SOFTWARE = "software", "Logiciels / abonnements"
        TRAVEL = "travel", "Déplacements"
        TRAINING = "training", "Formation"
        FEES = "fees", "Frais bancaires / administratifs"
        OTHER = "other", "Autre"

    date = models.DateField(default=timezone.localdate)
    label = models.CharField("libellé", max_length=200)
    category = models.CharField("catégorie", max_length=10, choices=Category.choices, default=Category.PARTS)
    amount = models.DecimalField("montant payé (€ TTC)", max_digits=10, decimal_places=2)
    supplier = models.CharField("fournisseur", max_length=150, blank=True)
    depreciation_years = models.PositiveIntegerField(
        "amortir sur (années)", default=0, help_text="Matériel : réparti sur plusieurs années dans la rentabilité. 0 = charge de l'année.")
    aircraft = models.ForeignKey("fleet.Aircraft", on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="expenses", verbose_name="aéronef")
    mission = models.ForeignKey("missions.Mission", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="expenses", verbose_name="mission")
    receipt = models.FileField("justificatif", upload_to="depenses/%Y/", blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "dépense"

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.label} · {self.amount} €"

    def get_absolute_url(self):
        return reverse("billing:expense_list")

    def charge_for(self, year):
        """Part of this expense charged to `year` (straight-line depreciation)."""
        if self.depreciation_years <= 1:
            return self.amount if self.date.year == year else Decimal(0)
        if self.date.year <= year < self.date.year + self.depreciation_years:
            return money(self.amount / self.depreciation_years)
        return Decimal(0)
