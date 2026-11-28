from django.db import models
from django.db.models import Sum
from django.urls import reverse


class Aircraft(models.Model):
    class Kind(models.TextChoices):
        DJI = "dji", "DJI / stabilisé"
        FPV_RTF = "fpv_rtf", "FPV commercial (RTF/BNF)"
        FPV_DIY = "fpv_diy", "FPV DIY (construction maison)"
        OTHER = "other", "Autre"

    class ClassMark(models.TextChoices):
        C0 = "C0", "C0"
        C1 = "C1", "C1"
        C2 = "C2", "C2"
        C3 = "C3", "C3"
        C4 = "C4", "C4"
        C5 = "C5", "C5"
        C6 = "C6", "C6"
        LEGACY = "legacy", "Sans marquage (legacy)"
        PRIVATE = "private", "Construction privée"

    class Status(models.TextChoices):
        ACTIVE = "active", "Apte au vol"
        CHECK = "check", "À vérifier"
        GROUNDED = "grounded", "Immobilisé"
        RETIRED = "retired", "Retiré"

    name = models.CharField("nom", max_length=100, help_text="Nom d'usage, ex. « Mavic 3 Pro #1 » ou « Quad 5\" freestyle »")
    kind = models.CharField("type", max_length=20, choices=Kind.choices, default=Kind.DJI)
    manufacturer = models.CharField("fabricant", max_length=100, blank=True)
    model = models.CharField("modèle", max_length=100, blank=True)
    serial_number = models.CharField("n° de série", max_length=100, blank=True)
    class_mark = models.CharField("classe", max_length=10, choices=ClassMark.choices, blank=True)
    aircraft_type = models.CharField("type d'aéronef", max_length=50, blank=True, help_text="ex. Multirotors (AlphaTango)")
    mtow_g = models.PositiveIntegerField("masse max au décollage (g)", null=True, blank=True)
    max_wind_kmh = models.PositiveIntegerField("vent max supporté (km/h)", null=True, blank=True,
                                               help_text="Pour l'avis météo des missions. ex. 38 km/h (DJI niveau 5).")
    mass_range = models.CharField("plage de masse", max_length=50, blank=True, help_text="ex. 0 < M < 800 g (AlphaTango)")
    registration_number = models.CharField(
        "n° d'enregistrement AlphaTango", max_length=100, blank=True,
        help_text="Obligatoire au-delà de 800 g (enregistrement aéronef)",
    )
    remote_id = models.CharField("identifiant Remote ID / signalement", max_length=100, blank=True)
    electronic_signal = models.BooleanField("signalement électronique OK", default=False)
    status = models.CharField("statut", max_length=20, choices=Status.choices, default=Status.ACTIVE)
    purchase_date = models.DateField("date d'achat / montage", null=True, blank=True)
    purchase_price = models.DecimalField("prix (€)", max_digits=9, decimal_places=2, null=True, blank=True)
    initial_flight_minutes = models.PositiveIntegerField(
        "minutes de vol antérieures", default=0, help_text="Heures volées avant l'utilisation de CYNEPROD"
    )
    initial_flights = models.PositiveIntegerField("vols antérieurs", default=0)
    alphatango_registered_on = models.DateField("enregistré AlphaTango le", null=True, blank=True)
    alphatango_expires_on = models.DateField("enregistrement valable jusqu'au", null=True, blank=True)
    alphatango_status = models.CharField("statut AlphaTango", max_length=100, blank=True)
    alphatango_data = models.JSONField("données AlphaTango (dernier import)", default=dict, blank=True, editable=False)
    alphatango_synced_at = models.DateTimeField("dernier import AlphaTango", null=True, blank=True, editable=False)
    photo = models.ImageField(upload_to="aircraft/", blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "aéronef"
        ordering = ["status", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("fleet:aircraft_detail", args=[self.pk])

    @property
    def total_flight_minutes(self):
        logged = self.flights.aggregate(s=Sum("duration_min"))["s"] or 0
        return self.initial_flight_minutes + logged

    @property
    def total_flights(self):
        return self.initial_flights + self.flights.count()

    @property
    def total_hours_display(self):
        m = self.total_flight_minutes
        return f"{m // 60} h {m % 60:02d}"

    @property
    def cover(self):
        """Image to show on cards: cover photo, else first gallery photo, else the legacy single photo."""
        p = self.photos.first()
        if p:
            return p.image
        return self.photo or None

    def card_url(self):
        """Uniform 16:10 picture on black for the fleet cards."""
        from .thumbs import card_url
        return card_url(self.cover)

    def latest_firmware(self):
        """Latest firmware record per target."""
        latest = {}
        for fw in self.firmware_records.order_by("target", "-date", "-pk"):
            latest.setdefault(fw.target, fw)
        return list(latest.values())


class AircraftPhoto(models.Model):
    aircraft = models.ForeignKey(Aircraft, related_name="photos", on_delete=models.CASCADE)
    image = models.ImageField("photo", upload_to="aircraft/%Y/")
    caption = models.CharField("légende", max_length=150, blank=True)
    is_cover = models.BooleanField("photo de couverture", default=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "photo"
        ordering = ["-is_cover", "-uploaded_at"]

    def __str__(self):
        return self.caption or self.image.name.rsplit("/", 1)[-1]


class Component(models.Model):
    class Category(models.TextChoices):
        FRAME = "frame", "Châssis"
        FC = "fc", "Contrôleur de vol (FC)"
        ESC = "esc", "ESC"
        AIO = "aio", "AIO (FC+ESC)"
        MOTOR = "motor", "Moteur"
        PROPS = "props", "Hélices"
        VTX = "vtx", "VTX / émetteur vidéo"
        CAMERA = "camera", "Caméra FPV"
        HD_CAMERA = "hd_camera", "Caméra HD (GoPro, etc.)"
        RX = "rx", "Récepteur radio"
        ANTENNA = "antenna", "Antenne"
        GPS = "gps", "GPS"
        BUZZER = "buzzer", "Buzzer / LED"
        GIMBAL = "gimbal", "Nacelle"
        OTHER = "other", "Autre"

    aircraft = models.ForeignKey(
        Aircraft, verbose_name="monté sur", related_name="components",
        on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Vide = pièce en stock",
    )
    category = models.CharField("catégorie", max_length=20, choices=Category.choices)
    brand = models.CharField("marque", max_length=100, blank=True)
    reference = models.CharField("référence", max_length=150)
    serial_number = models.CharField("n° de série", max_length=100, blank=True)
    quantity = models.PositiveSmallIntegerField("quantité", default=1)
    supplier = models.CharField("fournisseur", max_length=100, blank=True)
    url = models.URLField("lien produit", blank=True)
    price = models.DecimalField("prix unitaire (€)", max_digits=8, decimal_places=2, null=True, blank=True)
    installed_on = models.DateField("monté le", null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "composant"
        ordering = ["aircraft__name", "category", "reference"]

    def __str__(self):
        return f"{self.get_category_display()} – {self.brand} {self.reference}".strip()

    def get_absolute_url(self):
        return reverse("fleet:component_list")


class FirmwareRecord(models.Model):
    class Target(models.TextChoices):
        BETAFLIGHT = "betaflight", "Betaflight (FC)"
        INAV = "inav", "INAV (FC)"
        ARDUPILOT = "ardupilot", "ArduPilot (FC)"
        BLHELI_S = "blheli_s", "BLHeli_S / Bluejay (ESC)"
        BLHELI_32 = "blheli_32", "BLHeli_32 (ESC)"
        AM32 = "am32", "AM32 (ESC)"
        ELRS_RX = "elrs_rx", "ExpressLRS récepteur"
        ELRS_TX = "elrs_tx", "ExpressLRS module/radio"
        EDGETX = "edgetx", "EdgeTX (radio)"
        VTX = "vtx", "VTX (Walksnail, DJI O3/O4, HDZero…)"
        GOGGLES = "goggles", "Lunettes"
        DJI_AIRCRAFT = "dji_aircraft", "DJI aéronef"
        DJI_RC = "dji_rc", "DJI radiocommande"
        OTHER = "other", "Autre"

    aircraft = models.ForeignKey(Aircraft, related_name="firmware_records", on_delete=models.CASCADE, verbose_name="aéronef")
    component = models.ForeignKey(
        Component, related_name="firmware_records", on_delete=models.SET_NULL, null=True, blank=True, verbose_name="composant"
    )
    target = models.CharField("cible", max_length=20, choices=Target.choices)
    version = models.CharField("version", max_length=50)
    date = models.DateField("date de flash")
    target_name = models.CharField("target / board", max_length=100, blank=True, help_text="ex. STM32F405, SPEEDYBEEF405V4")
    config_dump = models.TextField(
        "config (diff all / dump CLI)", blank=True, help_text="Coller ici la sortie de « diff all » pour pouvoir restaurer"
    )
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "firmware"
        ordering = ["-date", "-pk"]

    def __str__(self):
        return f"{self.get_target_display()} {self.version}"

    def get_absolute_url(self):
        return reverse("fleet:firmware_detail", args=[self.pk])

    def previous(self):
        return (
            FirmwareRecord.objects.filter(aircraft=self.aircraft, target=self.target)
            .filter(models.Q(date__lt=self.date) | models.Q(date=self.date, pk__lt=self.pk))
            .order_by("-date", "-pk")
            .first()
        )


class Battery(models.Model):
    class Chemistry(models.TextChoices):
        LIPO = "lipo", "LiPo"
        LIHV = "lihv", "LiHV"
        LIION = "liion", "Li-ion"
        DJI = "dji", "DJI Intelligent Flight Battery"

    class Status(models.TextChoices):
        OK = "ok", "En service"
        STORAGE = "storage", "Stockage"
        WORN = "worn", "Usée / à surveiller"
        PUFFED = "puffed", "Gonflée – NE PAS UTILISER"
        RETIRED = "retired", "Recyclée"

    label = models.CharField("identifiant", max_length=50, unique=True, help_text="Étiquette physique, ex. « 6S-07 »")
    brand = models.CharField("marque", max_length=100, blank=True)
    chemistry = models.CharField("chimie", max_length=10, choices=Chemistry.choices, default=Chemistry.LIPO)
    cells = models.PositiveSmallIntegerField("cellules (S)", null=True, blank=True)
    capacity_mah = models.PositiveIntegerField("capacité (mAh)", null=True, blank=True)
    connector = models.CharField("connecteur", max_length=30, blank=True)
    compatible_aircraft = models.ManyToManyField(Aircraft, related_name="batteries", blank=True, verbose_name="aéronefs compatibles")
    purchase_date = models.DateField("date d'achat", null=True, blank=True)
    initial_cycles = models.PositiveIntegerField("cycles antérieurs", default=0)
    internal_resistance_mohm = models.DecimalField(
        "résistance interne (mΩ, moyenne/cellule)", max_digits=6, decimal_places=1, null=True, blank=True
    )
    status = models.CharField("état", max_length=10, choices=Status.choices, default=Status.OK)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "batterie"
        ordering = ["status", "label"]

    def __str__(self):
        parts = [self.label]
        if self.cells:
            parts.append(f"{self.cells}S")
        if self.capacity_mah:
            parts.append(f"{self.capacity_mah} mAh")
        return " · ".join(parts)

    def get_absolute_url(self):
        return reverse("fleet:battery_list")

    @property
    def cycles(self):
        return self.initial_cycles + self.flights.count()


class Equipment(models.Model):
    class Kind(models.TextChoices):
        RADIO = "radio", "Radiocommande"
        GOGGLES = "goggles", "Lunettes FPV"
        CHARGER = "charger", "Chargeur"
        CAMERA = "camera", "Caméra embarquée"
        OTHER = "other", "Autre"

    name = models.CharField("nom", max_length=100)
    kind = models.CharField("type", max_length=20, choices=Kind.choices)
    brand = models.CharField("marque", max_length=100, blank=True)
    model = models.CharField("modèle", max_length=100, blank=True)
    serial_number = models.CharField("n° de série", max_length=100, blank=True)
    firmware_version = models.CharField("version firmware", max_length=50, blank=True)
    purchase_date = models.DateField("date d'achat", null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        verbose_name = "équipement"
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("fleet:equipment_list")
