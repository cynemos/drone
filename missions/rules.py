"""French regulatory steps for a mission (DGAC rules as understood in 2026).

These are reminders, not legal advice: the télépilote stays responsible for checking the current
texts (arrêté « espace » du 3 décembre 2020, règlement UE 2019/947, AIP / SUP AIP, arrêtés locaux).
"""

from datetime import timedelta

from compliance.models import Certificate, Document
from fleet.models import Aircraft

from .models import MissionTask, PreflightItem


def working_days_before(d, n):
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def rule_list(m):
    """Return [(code, label, help, due_date)] for the mission's situation."""
    start = m.start_date
    r = [
        ("zone_check", "Vérifier la zone sur la carte des restrictions UAS (Géoportail)",
         "Interdictions, hauteurs max, zones soumises à autorisation. Lien Géoportail dans la fiche.", start),
        ("notam", "Consulter NOTAM et SUP AIP (SOFIA Briefing) la veille et le jour J",
         "Zones temporaires (manifestations, exercices militaires, ZRT).", start),
        ("weather", "Contrôler la météo (vent, rafales, pluie, Kp)", "", start),
    ]
    if m.private_property:
        r.append(("landowner", "Obtenir l'accord écrit du propriétaire / gestionnaire du site",
                  "Décollage, atterrissage et survol de la propriété.", start))
    if m.populated_area:
        if m.is_specific:
            r.append(("prefecture", "Déclaration préalable en zone peuplée à la préfecture (via AlphaTango)",
                      "Au moins 5 jours ouvrables avant le vol. Joindre la zone et les horaires.",
                      working_days_before(start, 5)))
        r.append(("local_rules", "Vérifier arrêtés municipaux / préfectoraux et prévenir la mairie",
                  "Certaines communes restreignent ou interdisent les vols.", start - timedelta(days=7)))
    if m.near_aerodrome:
        r.append(("aerodrome", "Accord ou protocole avec le gestionnaire d'aérodrome / le SNA (CTR)",
                  "Respecter les hauteurs de la carte ; demande souvent 10 à 30 jours à l'avance.",
                  start - timedelta(days=15)))
    if m.restricted_zone:
        r.append(("restricted", "Demande d'autorisation au gestionnaire de la zone (militaire, R/P/D, espace protégé)",
                  "Délai variable : anticiper au moins 1 mois.", start - timedelta(days=30)))
    if m.max_height_m > 120:
        r.append(("height", "Hauteur > 120 m : autorisation spécifique DGAC (DSAC)",
                  "Interdit en catégorie Ouverte.", start - timedelta(days=30)))
    if m.night:
        r.append(("night", "Vol de nuit : vérifier les conditions (feu vert, scénario, autorisation)",
                  "", start - timedelta(days=7)))
    if m.over_people:
        r.append(("over_people", "Survol de personnes / rassemblement : interdit en Ouverte A2/A3, autorisation requise sinon",
                  "Prévoir une zone d'exclusion du public ou une autorisation SORA.", start - timedelta(days=30)))
    if m.category in ("STS-01", "STS-02"):
        r.append(("sts_declaration", f"Déclaration d'exploitation {m.category} enregistrée et valide",
                  "Déclaration exploitant auprès de la DSAC (AlphaTango).", start - timedelta(days=7)))
    if m.category in ("PDRA", "SORA"):
        r.append(("operational_auth", "Autorisation d'exploitation DSAC (PDRA / SORA) couvrant cette mission",
                  "", start - timedelta(days=30)))
    return r


def generate_tasks(mission):
    """Create the missing rule-based tasks; never deletes what the user edited."""
    existing = set(mission.tasks.exclude(code="").values_list("code", flat=True))
    wanted = rule_list(mission)
    for i, (code, label, help_, due) in enumerate(wanted):
        if code not in existing:
            MissionTask.objects.create(mission=mission, code=code, label=label, help=help_, due_date=due, order=i)
    # Rules that no longer apply (situation changed) are marked N/A rather than deleted
    codes = {c for c, *_ in wanted}
    mission.tasks.exclude(code="").exclude(code__in=codes).filter(status=MissionTask.Status.TODO).update(
        status=MissionTask.Status.NA)


PREFLIGHT_DEFAULT = [
    "Météo du jour (vent, rafales, précipitations) dans les limites de l'aéronef",
    "NOTAM / zones temporaires vérifiés le jour même",
    "Zone de décollage balisée, périmètre de sécurité en place",
    "Briefing équipe / observateur / client fait",
    "Aéronef inspecté : hélices, bras, moteurs, fixations",
    "Batteries chargées, sans gonflement, températures OK",
    "Radio, lunettes et écran chargés",
    "Signalement électronique / Remote ID actif",
    "Hauteur RTH et point de retour réglés",
    "Carte SD / enregistrement prêt",
    "Documents accessibles : certificats, assurance, autorisations, accord propriétaire",
    "Extincteur / sac LiPo et trousse de secours",
]


def generate_preflight(mission):
    if not mission.preflight.exists():
        PreflightItem.objects.bulk_create(
            [PreflightItem(mission=mission, label=lab, order=i) for i, lab in enumerate(PREFLIGHT_DEFAULT)])


REQUIRED_CERTS = {
    "A1": ["A1A3", "A2", "legacy"], "A3": ["A1A3", "A2", "legacy"], "A2": ["A2"],
    "STS-01": ["CATT", "STS-01"], "STS-02": ["CATT", "STS-02"],
}


def auto_checks(mission):
    """Read-only checks computed from the rest of the app: [(ok: bool|None, label)]."""
    checks = []
    on = mission.start_date
    ins = [d for d in Document.objects.filter(category=Document.Category.INSURANCE)
           if not d.expires_on or d.expires_on >= on]
    checks.append((bool(ins), "Assurance RC valide à la date de la mission" if ins
                   else "Aucune assurance RC valide à la date de la mission"))
    need = REQUIRED_CERTS.get(mission.category)
    if need:
        valid = [c for c in Certificate.objects.filter(kind__in=need) if not c.expires_on or c.expires_on >= on]
        if mission.category.startswith("STS"):
            ok = all(any(c.kind == k for c in valid) for k in need)
        else:
            ok = bool(valid)
        checks.append((ok, f"Titre(s) télépilote pour {mission.get_category_display()} : "
                           + (", ".join(sorted({c.get_kind_display() for c in valid})) if ok else "manquant ou expiré")))
    else:
        checks.append((None, "Catégorie sans titre vérifiable automatiquement : contrôler l'autorisation"))
    for ac in mission.aircraft.all():
        problems = []
        if ac.status != Aircraft.Status.ACTIVE:
            problems.append(ac.get_status_display().lower())
        if (ac.mtow_g or 0) >= 800 and not ac.registration_number:
            problems.append("pas de n° AlphaTango")
        if ac.alphatango_expires_on and ac.alphatango_expires_on < on:
            problems.append("enregistrement AlphaTango expiré")
        if mission.category == "A2" and ac.class_mark not in ("C2", "legacy") and ac.class_mark:
            problems.append(f"classe {ac.class_mark} : vérifier compatibilité A2")
        if mission.category == "A1" and ac.class_mark not in ("C0", "C1", "legacy") and ac.class_mark:
            problems.append(f"classe {ac.class_mark} : vérifier compatibilité A1")
        if mission.category.startswith("STS") and ac.class_mark not in ("C5", "C6"):
            problems.append("STS exige un aéronef C5 (STS-01) ou C6 (STS-02)")
        overdue = [p.title for p in ac.maintenance_plans.filter(active=True) if p.status()["overdue"]]
        if overdue:
            problems.append("maintenance échue : " + ", ".join(overdue))
        checks.append((not problems, f"{ac} : " + ("apte" if not problems else "; ".join(problems))))
    if not mission.aircraft.exists():
        checks.append((False, "Aucun aéronef affecté à la mission"))
    return checks
