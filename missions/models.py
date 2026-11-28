"""Missions (V2): one job for a client, with its zone, its regulatory steps and its pre-flight checklist."""

from django.db import models
from django.urls import reverse
from django.utils import timezone

from fleet.models import Aircraft
from ops.models import Flight


class Mission(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        PREPARING = "preparing", "Démarches en cours"
        READY = "ready", "Prête (autorisations OK)"
        DONE = "done", "Réalisée"
        CANCELLED = "cancelled", "Annulée"

    reference = models.CharField("référence", max_length=20, unique=True, editable=False)
    title = models.CharField("intitulé", max_length=200, help_text="ex. Vidéo promotionnelle domaine viticole")
    client = models.CharField("client", max_length=200, blank=True)
    status = models.CharField("statut", max_length=12, choices=Status.choices, default=Status.DRAFT)
    start_date = models.DateField("date de début")
    end_date = models.DateField("date de fin", null=True, blank=True)
    time_window = models.CharField("créneau horaire", max_length=100, blank=True, help_text="ex. 9h-12h")
    address = models.CharField("adresse / lieu", max_length=255, blank=True)
    commune = models.CharField("commune", max_length=120, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    radius_m = models.PositiveIntegerField("rayon d'évolution (m)", default=100)
    max_height_m = models.PositiveIntegerField("hauteur max (m)", default=120)
    category = models.CharField("catégorie / scénario", max_length=10, choices=Flight.Category.choices, default=Flight.Category.OPEN_A2)
    aircraft = models.ManyToManyField(Aircraft, related_name="missions", blank=True, verbose_name="aéronefs prévus")

    # Situation of the site: drives the list of regulatory steps
    populated_area = models.BooleanField("zone peuplée / agglomération", default=False)
    near_aerodrome = models.BooleanField("proche aérodrome, CTR ou héliport", default=False)
    restricted_zone = models.BooleanField("zone réglementée (militaire, R/P/D, parc, réserve…)", default=False)
    private_property = models.BooleanField("terrain privé / site d'un tiers", default=True)
    night = models.BooleanField("vol de nuit", default=False)
    over_people = models.BooleanField("survol de personnes / rassemblement", default=False)

    risk_ground = models.TextField("risques au sol", blank=True, help_text="Tiers, routes, bâtiments, lignes électriques…")
    risk_air = models.TextField("risques aériens", blank=True, help_text="Trafic, hélicoptères SAMU, obstacles…")
    mitigations = models.TextField("mesures d'atténuation", blank=True, help_text="Balisage, observateur, zone tampon, RTH…")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "mission"
        ordering = ["-start_date", "-pk"]

    def __str__(self):
        return f"{self.reference} – {self.title}"

    def get_absolute_url(self):
        return reverse("missions:mission_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.reference:
            year = (self.start_date or timezone.localdate()).year
            n = Mission.objects.filter(reference__startswith=f"M{year}-").count() + 1
            while Mission.objects.filter(reference=f"M{year}-{n:03d}").exists():
                n += 1
            self.reference = f"M{year}-{n:03d}"
        super().save(*args, **kwargs)

    @property
    def is_specific(self):
        return self.category in ("STS-01", "STS-02", "PDRA", "SORA")

    @property
    def days_until(self):
        return (self.start_date - timezone.localdate()).days

    def progress(self):
        tasks = [t for t in self.tasks.all() if t.status != MissionTask.Status.NA]
        done = sum(t.status == MissionTask.Status.OBTAINED for t in tasks)
        return done, len(tasks)


class MissionTask(models.Model):
    """One regulatory / administrative step. Generated from the mission's situation, editable."""

    class Status(models.TextChoices):
        TODO = "todo", "À faire"
        REQUESTED = "requested", "Demandé / en attente"
        OBTAINED = "obtained", "Obtenu / fait"
        NA = "na", "Non applicable"

    mission = models.ForeignKey(Mission, related_name="tasks", on_delete=models.CASCADE)
    code = models.CharField(max_length=40, blank=True, help_text="Identifiant de règle (vide = tâche ajoutée à la main)")
    label = models.CharField("démarche", max_length=255)
    help = models.TextField("aide", blank=True)
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.TODO)
    due_date = models.DateField("à faire avant le", null=True, blank=True)
    reference = models.CharField("référence obtenue", max_length=150, blank=True)
    file = models.FileField("justificatif", upload_to="missions/%Y/", blank=True)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.label


class PreflightItem(models.Model):
    mission = models.ForeignKey(Mission, related_name="preflight", on_delete=models.CASCADE)
    label = models.CharField(max_length=200)
    checked = models.BooleanField(default=False)
    checked_at = models.DateTimeField(null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.label
