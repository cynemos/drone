"""Dev only: create a demo login and sample fleet. Refuses to run when DEBUG is off."""

from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from compliance.models import Certificate, Document
from fleet.models import Aircraft, Battery, Component, Equipment, FirmwareRecord
from ops.models import Flight, MaintenancePlan

DEMO_USER = "demo"
DEMO_PASSWORD = "demo-cyneprod-2026"  # dev-only test credential


class Command(BaseCommand):
    help = "Crée des données de démonstration (DEBUG uniquement)"

    def handle(self, *args, **opts):
        if not settings.DEBUG:
            raise CommandError("seed_demo refuse de tourner hors DEBUG.")
        if not User.objects.filter(username=DEMO_USER).exists():
            User.objects.create_superuser(DEMO_USER, password=DEMO_PASSWORD)
        if Aircraft.objects.exists():
            self.stdout.write("Données déjà présentes.")
            return
        today = timezone.localdate()
        mavic = Aircraft.objects.create(name="Mavic 3 Pro", kind="dji", manufacturer="DJI", model="Mavic 3 Pro",
                                        class_mark="C2", mtow_g=963, registration_number="UAS-FR-XXXXXX",
                                        electronic_signal=True, initial_flight_minutes=2400, initial_flights=160)
        avata = Aircraft.objects.create(name="Avata 2", kind="fpv_rtf", manufacturer="DJI", model="Avata 2",
                                        class_mark="C1", mtow_g=377)
        quad = Aircraft.objects.create(name='Quad 5" freestyle', kind="fpv_diy", class_mark="private", mtow_g=690,
                                       status="check")
        for cat, brand, ref, price in [("frame", "ImpulseRC", "Apex 5", 70), ("fc", "SpeedyBee", "F405 V4 stack", 90),
                                       ("motor", "T-Motor", "F60 Pro V 2207 1950KV", 25),
                                       ("vtx", "DJI", "O4 Air Unit Pro", 230), ("rx", "RadioMaster", "RP3 ELRS", 20)]:
            Component.objects.create(aircraft=quad, category=cat, brand=brand, reference=ref, price=price,
                                     quantity=4 if cat == "motor" else 1)
        FirmwareRecord.objects.create(aircraft=quad, target="betaflight", version="4.5.1", date=date(2025, 6, 1),
                                      target_name="SPEEDYBEEF405V4", config_dump="set motor_pwm_protocol = DSHOT300\nset pid_process_denom = 2")
        FirmwareRecord.objects.create(aircraft=quad, target="betaflight", version="4.5.2", date=date(2026, 9, 12),
                                      target_name="SPEEDYBEEF405V4", config_dump="set motor_pwm_protocol = DSHOT600\nset pid_process_denom = 1")
        FirmwareRecord.objects.create(aircraft=quad, target="elrs_rx", version="3.5.3", date=date(2026, 9, 12))
        FirmwareRecord.objects.create(aircraft=mavic, target="dji_aircraft", version="v01.01.0800", date=date(2026, 10, 2))
        b1 = Battery.objects.create(label="M3-01", chemistry="dji", initial_cycles=85)
        b1.compatible_aircraft.add(mavic)
        b2 = Battery.objects.create(label="6S-01", chemistry="lipo", cells=6, capacity_mah=1300, connector="XT60",
                                    initial_cycles=140)
        b2.compatible_aircraft.add(quad)
        Battery.objects.create(label="6S-02", chemistry="lipo", cells=6, capacity_mah=1300, status="puffed")
        Equipment.objects.create(name="RadioMaster Boxer", kind="radio", firmware_version="EdgeTX 2.10")
        for i in range(5):
            f = Flight.objects.create(aircraft=mavic, duration_min=25, location="Annecy", category="A2",
                                      client="Agence immo", date=timezone.now() - timedelta(days=i * 3))
            f.batteries.add(b1)
        MaintenancePlan.objects.create(aircraft=mavic, title="Contrôle hélices et bras", interval_flights=4)
        MaintenancePlan.objects.create(aircraft=quad, title="Roulements moteurs", interval_hours=10)
        Certificate.objects.create(kind="A2", number="FRA-RP-XXXX", issuer="DGAC", expires_on=today + timedelta(days=40))
        Certificate.objects.create(kind="CATT", issuer="DGAC", expires_on=today + timedelta(days=900))
        Document.objects.create(title="RC Pro drone", category="insurance", expires_on=today + timedelta(days=25))
        self.stdout.write(self.style.SUCCESS("Démo créée."))
