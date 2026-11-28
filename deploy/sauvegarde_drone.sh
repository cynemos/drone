#!/bin/bash
# Sauvegarde quotidienne de CYNEPROD (drone.cyneprod.org) : base PostgreSQL, fichiers
# envoyés (certificats, logs de vol, photos) et configurations.
# Copie locale (7 jours) puis copie sur le NAS (30 jours + 1 par mois sur 12 mois).
# Installé dans ~/bin et lancé chaque nuit par cron ; journal dans ~/sauvegardes/auto-drone/journal.log
# Même fonctionnement que sauvegarde_carnet.sh.
set -euo pipefail
APP=/home/cynemos/apps/drone
LOCAL=/home/cynemos/sauvegardes/auto-drone
NAS=/mnt/nas-sauvegardes/drone
GARDER_LOCAL=7
GARDER_NAS_JOURS=30
GARDER_NAS_MOIS=12
DB=drone-db-1
D=$(date +%F_%H%M)
W="$LOCAL/$D"
JOURNAL="$LOCAL/journal.log"
ETAT="$LOCAL/ETAT"
mkdir -p "$LOCAL"
exec 2>>"$JOURNAL"
log() { echo "$(date '+%F %T') $*" | tee -a "$JOURNAL"; }

# Alertes ntfy : canal secret dans ~/.config/lambretta-alerte (NTFY_CANAL=...), jamais dans le dépôt.
NTFY_CANAL=""
[ -r "$HOME/.config/lambretta-alerte" ] && . "$HOME/.config/lambretta-alerte"
alerte() {  # alerte <priorité 1-5> <étiquette> <titre> <message>
  [ -n "$NTFY_CANAL" ] || return 0
  python3 -c 'import json,sys; print(json.dumps({"topic":sys.argv[1],"priority":int(sys.argv[2]),"tags":[sys.argv[3]],"title":sys.argv[4],"message":sys.argv[5]}))' \
    "$NTFY_CANAL" "$1" "$2" "$3" "$4" \
    | curl -s -m 20 -o /dev/null -X POST -H "Content-Type: application/json" --data-binary @- https://ntfy.sh \
    || log "alerte ntfy non envoyée"
}
echec() {
  trap - ERR
  local cause
  cause=$(grep -v '^20[0-9][0-9]-' "$JOURNAL" | tail -n 1 | cut -c1-200)
  log "ÉCHEC : $* ${cause:+($cause)}"
  echo "ECHEC $(date '+%F %T') : $* ${cause:+($cause)}" > "$ETAT"
  alerte 5 rotating_light "Sauvegarde CYNEPROD : ÉCHEC" "$*${cause:+ : $cause}. Détail dans ~/sauvegardes/auto-drone/journal.log"
  exit 1
}
trap 'echec "erreur ligne $LINENO"' ERR

log "=== Début de la sauvegarde $D"
mkdir -p "$W"

# 1. Base de données
docker exec "$DB" pg_dump -U cyneprod -d cyneprod -Fc > "$W/base.dump"
docker exec -i "$DB" pg_restore -l < "$W/base.dump" > /dev/null || echec "base.dump illisible"

# 2. Fichiers envoyés dans l'appli
tar -czf "$W/fichiers.tar.gz" -C "$APP/data" media
gzip -t "$W/fichiers.tar.gz" || echec "fichiers.tar.gz illisible"

# 3. Configurations nécessaires pour tout reconstruire
mkdir -p "$W/config"
cp "$APP/.env" "$W/config/site.env"
cp /etc/nginx/sites-available/drone "$W/config/nginx-drone"
git -C "$APP" describe --tags --always > "$W/config/version-site.txt"

# 4. Inventaire pour vérifier une restauration
{
  echo "Sauvegarde du $D"
  docker exec "$DB" psql -U cyneprod -d cyneprod -At -c "
    select 'aeronefs ' || count(*) from fleet_aircraft union all
    select 'composants ' || count(*) from fleet_component union all
    select 'firmwares ' || count(*) from fleet_firmwarerecord union all
    select 'batteries ' || count(*) from fleet_battery union all
    select 'vols ' || count(*) from ops_flight union all
    select 'interventions ' || count(*) from ops_maintenancerecord union all
    select 'certificats ' || count(*) from compliance_certificate union all
    select 'documents ' || count(*) from compliance_document union all
    select 'comptes ' || count(*) from auth_user"
} > "$W/INVENTAIRE.txt"
( cd "$W" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS )
log "Sauvegarde locale : $(du -sh "$W" | cut -f1) — $(tr '\n' ' ' < "$W/INVENTAIRE.txt" | cut -c1-200)"

# 5. Rotation locale
ls -1d "$LOCAL"/20??-??-??_???? 2>/dev/null | sort | head -n -"$GARDER_LOCAL" | xargs -r rm -rf

# 6. Copie sur le NAS
if mountpoint -q /mnt/nas-sauvegardes && mkdir -p "$NAS" 2>/dev/null && [ -w "$NAS" ]; then
  rsync -rt --no-perms --no-owner --no-group "$W/" "$NAS/$D/"
  ( cd "$NAS/$D" && sha256sum --quiet -c SHA256SUMS ) || echec "copie sur le NAS différente de l'original"
  limite_jour=$(date -d "-$GARDER_NAS_JOURS days" +%F)
  limite_mois=$(date -d "-$GARDER_NAS_MOIS months" +%F)
  for dossier in "$NAS"/20??-??-??_????; do
    [ -d "$dossier" ] || continue
    jour=$(basename "$dossier" | cut -c1-10)
    if [[ "$jour" < "$limite_jour" ]]; then
      if [[ "${jour:8:2}" == "01" && ! "$jour" < "$limite_mois" ]]; then continue; fi
      rm -rf "$dossier"
    fi
  done
  NB_NAS=$(ls -1d "$NAS"/20??-??-??_???? | wc -l)
  log "Copie NAS vérifiée : $NAS/$D ($NB_NAS sauvegardes sur le NAS)"
  echo "OK $(date '+%F %T') : locale + NAS ($D)" > "$ETAT"
  if [ "$(date +%u)" = 1 ] || [ "${BILAN:-0}" = 1 ]; then
    alerte 2 white_check_mark "Sauvegarde CYNEPROD : tout va bien" \
      "Dernière sauvegarde $D vérifiée, $NB_NAS sur le NAS ($(df -h /mnt/nas-sauvegardes | awk 'NR==2 {print $4}') libres)."
  fi
else
  log "ATTENTION : NAS non monté ou non accessible en écriture, sauvegarde locale seulement"
  echo "PARTIEL $(date '+%F %T') : locale seulement, NAS indisponible ($D)" > "$ETAT"
  alerte 4 warning "Sauvegarde CYNEPROD : NAS injoignable" \
    "La sauvegarde $D est faite sur le serveur seulement. Vérifier que le NAS est allumé et monté."
  exit 2
fi
log "=== Fin"
