# CYNEPROD

Self-hosted operations manager for a French professional drone pilot (télépilote): DJI stabilised, FPV and DIY FPV.

## V1 features

- **Fleet (Aéronefs)**: type, C0–C6 class, MTOW, AlphaTango registration, Remote ID / electronic signalling, status (airworthy / check / grounded / retired), photo, hours and flight counters (with previous hours for older aircraft).
- **DIY bill of materials (Pièces)**: frame, FC, ESC, motors, VTX, RX… with reference, supplier, price, stock (component without aircraft = spare part).
- **Firmware history**: Betaflight / INAV / ELRS / BLHeli / AM32 / EdgeTX / VTX / DJI. Paste `diff all` to keep the config; the detail page shows the diff with the previous version.
- **Batteries**: label, chemistry, S, mAh, cycles (counted from flights), internal resistance, state (puffed = excluded from flight form).
- **Equipment**: radios, goggles, chargers with firmware version.
- **Flight log (Vols)**: aircraft, batteries, duration, location, category (Open A1/A2/A3, STS-01/02, PDRA, SORA, indoor), purpose, client, incident, log file upload.
- **Maintenance**: recurring plans by flight hours / flights / days; interventions reset the plan counter and can ground or release the aircraft.
- **Compliance**: pilot certificates (A1/A3, A2, CATT, STS practical…) and documents (operator registration, insurance, MANEX, authorisations) with expiry dates.
- **Alerts**: dashboard + daily digest by ntfy and/or e-mail: expiring certificates/documents, maintenance due, grounded aircraft, ≥ 800 g without registration or Remote ID, puffed or high-cycle batteries.

## Roadmap

- V2: missions & authorisations (zone map with Géoportail UAS restrictions, préfecture / CTR / military checklists, pre-filled requests, pre-flight checklist PWA offline), DJI / blackbox log import.
- V3: clients, quotes, invoices for auto-entrepreneur (art. 293 B CGI mention, sequential numbering, Factur-X e-invoicing ready for the Sept. 2027 obligation), revenue vs micro thresholds, URSSAF estimates.
- 2FA login.

## Local development (Windows / Linux)

```sh
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Linux: .venv/bin/pip
export DJANGO_DEBUG=1                           # PowerShell: $env:DJANGO_DEBUG=1
python manage.py migrate
python manage.py seed_demo                      # demo login: demo / demo-cyneprod-2026 (DEBUG only)
python manage.py runserver 8077
python manage.py test
```

## Production on the home server

```sh
git clone https://github.com/cynemos/drone.git ~/apps/drone && cd ~/apps/drone
cp .env.example .env    # set DJANGO_SECRET_KEY, POSTGRES_PASSWORD, host names, alerts
mkdir -p data/media data/postgres && sudo chown 1000:1000 data/media
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Generate a secret key: `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`.

The app listens on `127.0.0.1:8077`. Point the reverse proxy at it, for example:

- Caddy: `drone.cyneprod.org { reverse_proxy 127.0.0.1:8077 }`
- Nginx: `proxy_pass http://127.0.0.1:8077;` with `proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto $scheme;` and `client_max_body_size 50m;` (flight logs, PDFs).

Uploaded files (certificates, logs) are served by Django only to the logged-in user, never by the proxy.

### Backups

On lambretta, `deploy/sauvegarde_drone.sh` is installed as `~/bin/sauvegarde_drone.sh` and runs from cron at 04:30:
database dump, uploaded files, `.env` and nginx config, inventory and checksums; 7 days kept locally in
`~/sauvegardes/auto-drone`, then copied and verified on the NAS (`/mnt/nas-sauvegardes/drone`, 30 days + monthly
for 12 months). Failures and a Monday summary go to the ntfy channel in `~/.config/lambretta-alerte`
(run `BILAN=1 ~/bin/sauvegarde_drone.sh` to test).

`./backup.sh` is a simpler standalone alternative for other hosts (local `backups/` folder, 30 days).

### Alerts

`NTFY_URL=https://ntfy.sh/<channel>` in `.env` enables the daily alert digest sent by the `scheduler` container at `ALERT_HOUR`.

### Update

```sh
git pull && docker compose up -d --build
```
