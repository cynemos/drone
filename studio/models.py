"""Video production: deliverables per mission (versions, client review) and post-production time tracking."""

import uuid

from django.db import models
from django.urls import reverse
from django.utils import timezone


class Deliverable(models.Model):
    class Kind(models.TextChoices):
        RUSHES = "rushes", "Rushes bruts"
        EDIT = "edit", "Film monté"
        TEASER = "teaser", "Teaser / réseaux sociaux"
        PHOTOS = "photos", "Photos"
        ORTHO = "ortho", "Orthophoto / 3D"
        OTHER = "other", "Autre"

    class Status(models.TextChoices):
        TODO = "todo", "À faire"
        PROGRESS = "progress", "En cours"
        SENT = "sent", "Envoyé au client"
        CHANGES = "changes", "Retours à intégrer"
        APPROVED = "approved", "Validé"

    mission = models.ForeignKey("missions.Mission", on_delete=models.CASCADE, related_name="deliverables")
    title = models.CharField("livrable", max_length=200, help_text="ex. Film 90 s 4K, 20 photos HD")
    kind = models.CharField("type", max_length=10, choices=Kind.choices, default=Kind.EDIT)
    version = models.PositiveIntegerField("version", default=1)
    status = models.CharField("statut", max_length=10, choices=Status.choices, default=Status.TODO)
    due_date = models.DateField("à livrer le", null=True, blank=True)
    delivery_url = models.URLField("lien de livraison", blank=True,
                                   help_text="Lien de téléchargement ou de visionnage (WeTransfer, Vimeo privé, Nextcloud…).")
    specs = models.CharField("format", max_length=200, blank=True, help_text="ex. 4K 25p H.265, 16:9 + 9:16")
    notes = models.TextField(blank=True)
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    sent_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    approved_by = models.CharField(max_length=150, blank=True, editable=False)
    client_feedback = models.TextField("retours du client", blank=True)

    class Meta:
        ordering = ["due_date", "pk"]
        verbose_name = "livrable"

    def __str__(self):
        return f"{self.title} v{self.version}"

    def get_absolute_url(self):
        return reverse("missions:mission_detail", args=[self.mission_id]) + "#production"

    def get_public_url(self):
        return reverse("public_deliverable", args=[self.token])

    @property
    def late(self):
        return self.due_date and self.status not in (self.Status.APPROVED,) and self.due_date < timezone.localdate()


class TimeEntry(models.Model):
    class Task(models.TextChoices):
        PREP = "prep", "Préparation / repérage"
        DERUSH = "derush", "Dérushage"
        EDIT = "edit", "Montage"
        GRADE = "grade", "Étalonnage"
        SOUND = "sound", "Son / musique"
        GFX = "gfx", "Titres / motion design"
        EXPORT = "export", "Export / livraison"
        CHANGES = "changes", "Retours client"
        OTHER = "other", "Autre"

    mission = models.ForeignKey("missions.Mission", on_delete=models.CASCADE, related_name="time_entries")
    deliverable = models.ForeignKey(Deliverable, on_delete=models.SET_NULL, null=True, blank=True, related_name="time_entries")
    task = models.CharField("tâche", max_length=10, choices=Task.choices, default=Task.EDIT)
    date = models.DateField(default=timezone.localdate)
    minutes = models.PositiveIntegerField("durée (min)", default=0)
    started_at = models.DateTimeField(null=True, blank=True, editable=False)
    billable = models.BooleanField("facturable", default=True)
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="time_entries", editable=False)
    note = models.CharField("note", max_length=200, blank=True)

    class Meta:
        ordering = ["-date", "-pk"]
        verbose_name = "temps passé"

    def __str__(self):
        return f"{self.date:%d/%m/%Y} · {self.get_task_display()} · {self.minutes} min"

    @property
    def running(self):
        return self.started_at is not None

    def stop(self):
        if self.started_at:
            self.minutes += max(1, round((timezone.now() - self.started_at).total_seconds() / 60))
            self.started_at = None
            self.save(update_fields=["minutes", "started_at"])
