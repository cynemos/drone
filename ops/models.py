from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from fleet.models import Aircraft, Battery


class Flight(models.Model):
    class Category(models.TextChoices):
        OPEN_A1 = "A1", "Ouverte A1"
        OPEN_A2 = "A2", "Ouverte A2"
        OPEN_A3 = "A3", "Ouverte A3"
        STS01 = "STS-01", "Spécifique STS-01"
        STS02 = "STS-02", "Spécifique STS-02"
        PDRA = "PDRA", "Spécifique PDRA"
        SORA = "SORA", "Spécifique (autorisation SORA)"
        INDOOR = "indoor", "Intérieur (hors champ)"
        OTHER = "other", "Autre"

    class Purpose(models.TextChoices):
        MISSION = "mission", "Prestation client"
        TRAINING = "training", "Entraînement"
        TEST = "test", "Vol de test / réglage"
        LEISURE = "leisure", "Loisir"

    date = models.DateTimeField("date et heure", default=timezone.now)
    aircraft = models.ForeignKey(Aircraft, related_name="flights", on_delete=models.PROTECT, verbose_name="aéronef")
    batteries = models.ManyToManyField(Battery, related_name="flights", blank=True, verbose_name="batteries utilisées")
    duration_min = models.PositiveIntegerField("durée (min)")
    location = models.CharField("lieu", max_length=200)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    category = models.CharField("catégorie / scénario", max_length=10, choices=Category.choices, default=Category.OPEN_A3)
    purpose = models.CharField("nature", max_length=10, choices=Purpose.choices, default=Purpose.MISSION)
    mission = models.ForeignKey(
        "missions.Mission", related_name="flights", on_delete=models.SET_NULL, null=True, blank=True, verbose_name="mission"
    )
    client = models.CharField("client / mission", max_length=200, blank=True)
    max_height_m = models.PositiveIntegerField("hauteur max (m)", null=True, blank=True)
    max_distance_m = models.PositiveIntegerField("éloignement max (m)", null=True, blank=True)
    log_hash = models.CharField(max_length=64, blank=True, editable=False, db_index=True)
    max_speed_kmh = models.PositiveIntegerField("vitesse max (km/h)", null=True, blank=True)
    track = models.JSONField("tracé GPS", default=list, blank=True, editable=False,
                             help_text="[lat, lon] ou [lat, lon, hauteur m, vitesse km/h], issu du log importé")
    incident = models.BooleanField("incident / crash", default=False)
    log_file = models.FileField("fichier log (DJI, blackbox…)", upload_to="flight_logs/%Y/", blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "vol"
        ordering = ["-date"]

    def __str__(self):
        return f"{self.date:%d/%m/%Y} – {self.aircraft} – {self.duration_min} min"

    def get_absolute_url(self):
        return reverse("ops:flight_list")


class MaintenancePlan(models.Model):
    """Recurring preventive task. Due when ANY of the set intervals is reached."""

    aircraft = models.ForeignKey(Aircraft, related_name="maintenance_plans", on_delete=models.CASCADE, verbose_name="aéronef")
    title = models.CharField("tâche", max_length=150, help_text="ex. Contrôle visserie et hélices, changement roulements moteurs")
    description = models.TextField(blank=True)
    interval_hours = models.DecimalField("toutes les X heures de vol", max_digits=6, decimal_places=1, null=True, blank=True)
    interval_flights = models.PositiveIntegerField("tous les X vols", null=True, blank=True)
    interval_days = models.PositiveIntegerField("tous les X jours", null=True, blank=True)
    active = models.BooleanField("active", default=True)

    class Meta:
        verbose_name = "plan de maintenance"
        ordering = ["aircraft__name", "title"]

    def __str__(self):
        return f"{self.aircraft} – {self.title}"

    def get_absolute_url(self):
        return reverse("ops:maintenance_list")

    def last_record(self):
        return self.records.order_by("-date", "-pk").first()

    def status(self):
        """Return dict: ratio (0..1+, worst of all intervals), details list, overdue bool."""
        last = self.last_record()
        ac = self.aircraft
        base_minutes = last.aircraft_minutes_at if last else ac.initial_flight_minutes
        base_flights = last.aircraft_flights_at if last else ac.initial_flights
        base_date = last.date if last else (ac.purchase_date or ac.created_at.date())
        details, ratios = [], []
        if self.interval_hours:
            used_h = (ac.total_flight_minutes - base_minutes) / 60
            ratios.append(used_h / float(self.interval_hours))
            details.append(f"{used_h:.1f} / {self.interval_hours} h")
        if self.interval_flights:
            used = ac.total_flights - base_flights
            ratios.append(used / self.interval_flights)
            details.append(f"{used} / {self.interval_flights} vols")
        if self.interval_days:
            used_d = (timezone.localdate() - base_date).days
            ratios.append(used_d / self.interval_days)
            details.append(f"{used_d} / {self.interval_days} j (échéance {base_date + timedelta(days=self.interval_days):%d/%m/%Y})")
        ratio = max(ratios) if ratios else 0
        return {
            "ratio": ratio,
            "percent": min(int(ratio * 100), 100),
            "details": " · ".join(details),
            "overdue": ratio >= 1,
            "soon": settings.ALERT_MAINTENANCE_RATIO <= ratio < 1,
            "last": last,
        }


class MaintenanceRecord(models.Model):
    class Kind(models.TextChoices):
        PREVENTIVE = "preventive", "Préventive"
        INSPECTION = "inspection", "Inspection"
        REPAIR = "repair", "Réparation"
        CRASH = "crash", "Suite à crash"
        UPGRADE = "upgrade", "Modification / upgrade"

    aircraft = models.ForeignKey(Aircraft, related_name="maintenance_records", on_delete=models.CASCADE, verbose_name="aéronef")
    plan = models.ForeignKey(
        MaintenancePlan, related_name="records", on_delete=models.SET_NULL, null=True, blank=True,
        verbose_name="plan concerné", help_text="Remet le compteur du plan à zéro",
    )
    date = models.DateField("date", default=timezone.localdate)
    kind = models.CharField("type", max_length=12, choices=Kind.choices, default=Kind.PREVENTIVE)
    description = models.TextField("travaux effectués")
    parts_replaced = models.TextField("pièces remplacées", blank=True)
    cost = models.DecimalField("coût (€)", max_digits=8, decimal_places=2, null=True, blank=True)
    aircraft_minutes_at = models.PositiveIntegerField("compteur minutes à l'intervention", editable=False, default=0)
    aircraft_flights_at = models.PositiveIntegerField("compteur vols à l'intervention", editable=False, default=0)
    new_status = models.CharField(
        "nouveau statut de l'aéronef", max_length=20, choices=Aircraft.Status.choices, blank=True,
        help_text="Laisser vide pour ne pas changer",
    )

    class Meta:
        verbose_name = "intervention"
        ordering = ["-date", "-pk"]

    def __str__(self):
        return f"{self.date:%d/%m/%Y} – {self.aircraft} – {self.get_kind_display()}"

    def get_absolute_url(self):
        return reverse("ops:maintenance_list")

    def save(self, *args, **kwargs):
        if not self.pk:
            self.aircraft_minutes_at = self.aircraft.total_flight_minutes
            self.aircraft_flights_at = self.aircraft.total_flights
        super().save(*args, **kwargs)
        if self.new_status and self.aircraft.status != self.new_status:
            Aircraft.objects.filter(pk=self.aircraft_id).update(status=self.new_status)


class Occurrence(models.Model):
    """Safety occurrence (événement de sécurité). Reg. (EU) 2019/947 art. 19 and 376/2014: report within 72 h
    any occurrence with serious injury / fatality or involving a manned aircraft (and, in the specific category,
    occurrences under 376/2014)."""

    class Kind(models.TextChoices):
        LINK_LOSS = "link", "Perte de liaison (C2 / vidéo)"
        FLYAWAY = "flyaway", "Fly-away / perte de contrôle"
        CRASH = "crash", "Crash / atterrissage forcé"
        COLLISION = "collision", "Collision avec un obstacle"
        NEAR_MISS = "nearmiss", "Quasi-collision avec un aéronef"
        AIRSPACE = "airspace", "Intrusion dans une zone / hauteur dépassée"
        INJURY = "injury", "Blessure d'une personne"
        DAMAGE = "damage", "Dommage à un bien de tiers"
        BATTERY = "battery", "Incident batterie (gonflement, feu)"
        OTHER = "other", "Autre"

    class Severity(models.TextChoices):
        MINOR = "minor", "Incident mineur"
        SERIOUS = "serious", "Incident grave"
        ACCIDENT = "accident", "Accident"

    occurred_at = models.DateTimeField("date et heure", default=timezone.now)
    flight = models.ForeignKey(Flight, on_delete=models.SET_NULL, null=True, blank=True, related_name="occurrences",
                               verbose_name="vol")
    aircraft = models.ForeignKey(Aircraft, on_delete=models.PROTECT, related_name="occurrences", verbose_name="aéronef")
    kind = models.CharField("type d'événement", max_length=10, choices=Kind.choices)
    severity = models.CharField("gravité", max_length=10, choices=Severity.choices, default=Severity.MINOR)
    location = models.CharField("lieu", max_length=200, blank=True)
    serious_injury = models.BooleanField("blessure grave ou décès", default=False)
    manned_aircraft = models.BooleanField("aéronef habité impliqué", default=False)
    specific_category = models.BooleanField("vol en catégorie spécifique (STS, PDRA, SORA)", default=False)
    description = models.TextField("déroulé")
    causes = models.TextField("causes identifiées", blank=True)
    actions = models.TextField("actions correctives", blank=True)
    ground_aircraft = models.BooleanField("immobiliser l'aéronef", default=False,
                                          help_text="Passe l'aéronef « immobilisé » jusqu'à une maintenance qui le libère.")
    reported = models.BooleanField("déclaré à l'autorité", default=False)
    reported_on = models.DateField("déclaré le", null=True, blank=True)
    report_reference = models.CharField("référence de déclaration", max_length=100, blank=True)
    attachment = models.FileField("photos / pièces", upload_to="evenements/%Y/", blank=True)

    class Meta:
        ordering = ["-occurred_at"]
        verbose_name = "événement de sécurité"

    def __str__(self):
        return f"{self.occurred_at:%d/%m/%Y} · {self.get_kind_display()} · {self.aircraft}"

    def get_absolute_url(self):
        return reverse("ops:occurrence_edit", args=[self.pk])

    @property
    def mandatory(self):
        return (self.serious_injury or self.manned_aircraft or self.kind in (self.Kind.INJURY, self.Kind.NEAR_MISS)
                or self.severity == self.Severity.ACCIDENT
                or (self.specific_category and self.severity != self.Severity.MINOR))

    @property
    def deadline(self):
        return self.occurred_at + timedelta(hours=72)

    def save(self, *args, **kwargs):
        if self.flight and not self.aircraft_id:
            self.aircraft = self.flight.aircraft
        super().save(*args, **kwargs)
        if self.ground_aircraft and self.aircraft.status != Aircraft.Status.GROUNDED:
            self.aircraft.status = Aircraft.Status.GROUNDED
            self.aircraft.save(update_fields=["status"])
