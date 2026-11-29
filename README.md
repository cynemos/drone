# CYNEPROD · Moteur !

> « Silence, on vole. »

Application auto-hébergée de gestion d'exploitation drone de **CYNEPROD** (initiales du fondateur + « prod », clin d'œil
au ciné) : drones DJI stabilisés, FPV et FPV « DIY ». En ligne sur https://drone.cyneprod.org.

« Moteur ! » : l'ordre de tournage au cinéma… et ce qui fait tourner les hélices.

Version actuelle : **5.5.0** (fichier `VERSION`, affichée en bas de la barre latérale et sur la page de connexion).

En bref, l'appli couvre toute l'activité :

- **Vol** : flotte (DJI, FPV, DIY), batteries, firmwares, maintenance, carnet de vol avec import des logs, récence
  pilote, événements de sécurité, météo de mission, mode hors ligne sur le terrain.
- **Réglementation** : certificats, documents, liaison AlphaTango, missions et démarches (préfecture, CTR, STS),
  lecture automatique des PDF officiels (DGAC, URSSAF, Guichet unique), alertes d'échéance.
- **Business** : clients et prospects, catalogue, devis acceptés en ligne avec clauses de contrat, acomptes,
  factures Factur-X, relances, compta micro-entreprise, échéancier fiscal, dépenses et rentabilité.
- **Production vidéo** : livrables par mission validés en ligne par le client, temps de post-production facturable.
Le nom et le slogan se changent avec `APP_NAME` et `APP_TAGLINE` dans `.env`.

## Interface

Thème « cockpit » sombre : barre latérale par domaines (Pilotage, Business, Flotte, Atelier, Conformité) ; le groupe
Business regroupe production vidéo, devis, factures, compta, clients, catalogue, dépenses et rentabilité. Horloges locale / UTC,
tableau de bord avec radar, cartes d'aéronefs avec photo de couverture uniformisée (format 16:10 sur fond noir : fond clair d'une photo studio détouré automatiquement, photo de scène fondue vers le noir), formulaires en sections, zones de dépôt de
fichiers (glisser-déposer), visionneuse PDF intégrée dans les fiches Documents et Certificats. Utilisable au téléphone
(menu latéral repliable) et **installable sur le téléphone** comme une appli (PWA, icône CYNEPROD, plein écran) :
Android via « Installer l'appli » en bas du menu, iPhone via Partager → « Sur l'écran d'accueil ».

## Fonctionnalités

### Parc et matériel (V1)

- **Photos** : galerie par aéronef (glisser-déposer de plusieurs photos, légende, photo de couverture affichée sur la carte du drone).
- **Aéronefs** : type, classe C0–C6 (ou sans marquage / construction privée), masse max au décollage, n° d'enregistrement AlphaTango, Remote ID / signalement électronique, statut (apte, à vérifier, immobilisé, retiré), photo, compteurs d'heures et de vols (y compris les heures antérieures à l'appli).
- **Pièces et nomenclature DIY** : châssis, FC, ESC, moteurs, VTX, récepteur… avec référence, fournisseur, prix et stock (pièce sans aéronef = pièce de rechange).
- **Firmwares** : historique Betaflight / INAV / ELRS / BLHeli / AM32 / EdgeTX / VTX / DJI. On colle le `diff all` pour garder la config ; la fiche affiche les différences avec la version précédente.
- **Batteries** : identifiant, chimie, S, mAh, cycles (comptés automatiquement à chaque vol), résistance interne, état (une batterie gonflée n'est plus proposée au vol).
- **Équipements** : radios, lunettes, chargeurs avec version de firmware.

### Exploitation (V1)

- **Carnet de vol** : aéronef, batteries, durée, lieu, catégorie (Ouverte A1/A2/A3, STS-01/02, PDRA, SORA, intérieur), nature, client, mission, incident, fichier log.
- **Maintenance** : plans préventifs par heures, nombre de vols ou jours ; une intervention remet le compteur du plan à zéro et peut immobiliser ou libérer l'aéronef.
- **Conformité** : certificats télépilote (A1/A3, A2, CATT, attestations STS…) et documents (enregistrement exploitant, assurance, MANEX, autorisations) avec dates d'expiration.
- **Alertes** : tableau de bord + récapitulatif quotidien par ntfy et/ou e-mail (échéances, maintenance due, aéronef immobilisé, ≥ 800 g sans enregistrement ou Remote ID, batteries gonflées ou très cyclées, démarches de mission en retard, enregistrement AlphaTango à renouveler).

### Liaison AlphaTango (V2)

La DGAC ne propose pas d'API pour AlphaTango. La liaison se fait par l'**export CSV « Mes aéronefs »** du portail :

1. Sur AlphaTango, menu *Mes aéronefs*, bouton d'export CSV.
2. Dans CYNEPROD, menu *AlphaTango*, envoyer le fichier : un **aperçu** montre les créations et les modifications, rien n'est enregistré.
3. Confirmer l'import.

- Les aéronefs sont rapprochés par n° UAS-FR, puis par n° de série. Le nom donné dans CYNEPROD est conservé.
- Colonnes reconnues automatiquement : n° d'enregistrement, constructeur, modèle, n° de série, classe, masse (g ou kg), date d'enregistrement, date de fin de validité, statut, signalement électronique.
- **Toutes** les colonnes du fichier sont conservées telles quelles et affichées dans la fiche de l'aéronef (« Données AlphaTango »).
- L'appli ne se connecte jamais à ton compte AlphaTango et ne stocke aucun mot de passe.
- **PDF AlphaTango dans *Documents*** : quand on joint l'extrait d'enregistrement (aéronef ou exploitant), l'appli lit le PDF et remplit les champs vides : catégorie, titre (constructeur + modèle), référence (n° UAS-FR ou FRA…), date d'enregistrement et date de fin de validité. L'aéronef correspondant (n° UAS-FR, sinon n° de série) est lié au document et complété (modèle, constructeur, n° de série, classe, masse, dates) ; il est créé s'il n'existe pas encore. Les champs déjà saisis ne sont jamais écrasés. Seuls les PDF contenant du texte sont lus (pas les scans).

### Missions et autorisations (V2)

- **Fiche mission** : référence automatique (M2026-001…), client, dates, créneau, adresse, catégorie / scénario, hauteur max, rayon d'évolution, aéronefs prévus, statut (brouillon → démarches en cours → prête → réalisée).
- **Carte** : fond Plan IGN ou photos aériennes, avec la couche officielle **« Restrictions drones » DGAC/IGN** (Géoplateforme). Clic sur la carte pour placer la zone, ou bouton « Localiser l'adresse » (géocodage IGN).
- **Démarches générées selon la situation du site** (zone peuplée, aérodrome / CTR, zone réglementée, terrain privé, nuit, survol de personnes, hauteur > 120 m, scénario STS / PDRA / SORA), chacune avec une date limite calculée : déclaration préalable en préfecture via AlphaTango (5 jours ouvrables), protocole aérodrome / SNA, autorisation du gestionnaire de zone, accord du propriétaire, NOTAM / SOFIA, météo… Statut, référence obtenue et justificatif par démarche ; ajout de démarches libres.
- **Vérifications automatiques** : assurance RC valide à la date, titres télépilote adaptés à la catégorie, aéronefs aptes (statut, enregistrement, classe compatible, maintenance échue).
- **Checklist pré-vol terrain**, utilisable au téléphone, cochée et horodatée.
- **Analyse de risques** (sol, air, mesures d'atténuation).
- **Dossier de mission imprimable** (Imprimer → PDF) : exploitant, télépilote, titres, aéronefs, carte, démarches, vérifications, risques, signatures.
- Liens directs : Géoportail centré sur la zone, SOFIA Briefing, Windy, UAV Forecast, AlphaTango.
- Les vols peuvent être rattachés à une mission ; « + Vol » depuis la mission pré-remplit le formulaire.

Les démarches sont des **rappels**, pas un avis juridique : le télépilote reste responsable de vérifier les textes en vigueur (arrêté « espace » du 3 décembre 2020, règlement UE 2019/947, AIP / SUP AIP, arrêtés locaux).

### Lecture automatique des PDF

Menu **Importer des PDF** : on dépose ses documents officiels en vrac, l'appli reconnaît chacun et crée ou met à jour
la bonne fiche (sans doublon en cas de réimport). Formats testés sur de vrais PDF 2026 :

| Document | Ce qui est rempli |
|---|---|
| Extrait du registre AlphaTango (aéronef) | Document + aéronef créé ou complété : n° UAS-FR, constructeur, modèle, n° de série, type, plage de masse, signalement électronique, dates d'enregistrement et de fin de validité |
| Relevé de situation d'exploitant UAS | Profil : n° FRA…, SIREN, dates de validité, déclaration STS ; document archivé |
| Attestation A1/A3 (examen en ligne DGAC) | Certificat : n° FRA-RP-…, fin de validité, délivrance déduite (− 5 ans) |
| Attestation de suivi de formation (loisir) | Certificat : référence, date de formation, fin de validité |
| Fiche auto-entrepreneur URSSAF | Profil : nom, SIRET, NAF, date d'immatriculation, adresse |
| Synthèse de dépôt Guichet unique INPI | Document + profil (SIREN, SIRET, APE, nom commercial, début d'activité, description). Une **cessation** enregistre la date de fin d'activité et déclenche une alerte, sans compléter le profil |
| A2, CATT, attestations pratiques STS | Certificat (reconnaissance par mots-clés) |

Le n° de sécurité sociale, la date et le lieu de naissance et la nationalité ne sont jamais enregistrés. Les PDF scannés (images) ne sont
pas lus. Joindre un PDF directement dans un formulaire Certificat ou Document fonctionne aussi.

### Devis, factures Factur-X et compta micro (V4)

Menu **Business** (CYNEPROD est une micro-entreprise BNC en franchise en base de TVA) :

- **Clients** : professionnels, particuliers ou organismes publics (SIRET, n° de TVA, adresse).
- **Devis** (D2026-001…) : lignes forfait / heure / demi-journée / jour / km, total en direct, statut (brouillon, envoyé,
  accepté, refusé, facturé), PDF aux couleurs CYNEPROD avec « bon pour accord ». Bouton « Devis » depuis une mission.
  « Facturer » transforme le devis en facture brouillon.
- **Factures** : brouillon modifiable, puis **émission** : numéro définitif continu et sans trou (F2026-0001…), échéance
  calculée, PDF figé et archivé. Une facture émise ne se modifie plus et ne se supprime pas : on l'annule par un **avoir**
  (numéroté dans la même série). Mentions obligatoires : « EI » après le nom, SIRET, date de prestation, échéance,
  « TVA non applicable, art. 293 B du CGI », pénalités de retard et indemnité forfaitaire de 40 €, IBAN.
- **Factur-X** : chaque facture émise est un PDF/A-3 qui contient le fichier `factur-x.xml` (profil **EN 16931**, TVA
  catégorie E, motif `VATEX-FR-FRANCHISE`), vérifié contre le schéma XSD officiel avant l'émission. C'est le format à
  déposer sur la plateforme agréée (PA) pour la facturation électronique ; le dépôt sur la PA est en place (réception obligatoire au 1er septembre 2026,
  émission obligatoire pour les micro-entreprises au 1er septembre 2027). La validation complète (Schematron, veraPDF)
  reste à faire par la plateforme.
- **Encaissements** : saisis sur chaque facture émise (virement, CB, chèque, espèces) ; remboursement d'avoir en négatif.
  La facture passe « payée » quand le solde est nul ; les impayés échus remontent dans les alertes.
- **Compta micro** :
  - CA encaissé de l'année, cotisations estimées, reste après cotisations, montant à encaisser ;
  - jauges du **plafond micro** (83 600 € en services) et de la **franchise de TVA** (37 500 €, majoré 41 250 €),
    proratisées l'année de création ;
  - encaissements par mois ;
  - tableau des **déclarations URSSAF** (mensuelles ou trimestrielles) avec date limite et cotisations estimées
    (BNC SSI 25,6 % + CFP 0,2 %, versement libératoire 2,2 % en option, ACRE) ;
  - **livre des recettes** (obligatoire) affiché et exportable en CSV.
- **Paramètres** : seuils, taux, périodicité, ACRE, délai de paiement, validité des devis, IBAN/BIC, conditions de
  retard, pied de page. Les valeurs par défaut sont celles de 2026 : à vérifier chaque année sur urssaf.fr.
- Alertes : facture impayée échue, seuil de TVA franchi, plafond micro à 90 %, déclaration URSSAF dans les 10 jours.

L'émission est bloquée si le SIRET manque dans le profil exploitant ou si une cessation d'activité y est enregistrée.

### Business complet (V5)

- **Catalogue de prestations** : prix unitaires par catégorie (prise de vues, post-production, déplacement,
  démarches) ; une prestation s'ajoute en un clic dans un devis ou une facture.
- **Envoi par e-mail** des devis, factures (PDF Factur-X joint) et relances, depuis la fiche, avec un message
  pré-rempli modifiable. Chaque envoi est tracé (date, destinataire, succès ou erreur). Nécessite les réglages
  `EMAIL_*` dans `.env`.
- **Relances automatiques des impayés** (option) : chaque matin, e-mail au client aux paliers choisis
  (J+7, J+21, J+45 par défaut), ton de plus en plus ferme ; jamais deux fois le même palier.
  Devis sans réponse au bout de N jours : alerte « à relancer ».
- **Accord en ligne** : chaque devis a un lien privé (`/p/devis/…`) où le client consulte, télécharge et accepte
  (« bon pour accord », nom du signataire, date, heure et IP enregistrées) ou décline. Le devis passe « accepté ».
- **Acomptes** : facture d'acompte (type 386 en Factur-X) depuis le devis ; la facture de solde déduit
  automatiquement les acomptes (montant prépayé dans le Factur-X).
- **Clauses de contrat** imprimées au verso du devis (page sans en-tête, pour une impression recto verso) : cession de droits d'auteur, droit à l'image, autorisation du
  propriétaire, météo et report, annulation. Modèles fournis, à adapter (et à faire valider au besoin).
- **Prospects / CRM** : statut prospect / client / inactif, origine, fiche client avec CA, impayés, devis,
  factures, missions, e-mails et historique d'échanges (appel, rendez-vous, repérage…) avec prochaine action
  datée (alerte le jour venu).
- **Dépenses et rentabilité** : dépenses par catégorie avec justificatif, amortissement du matériel sur plusieurs
  années, rattachement à un aéronef ou une mission. Page Rentabilité : résultat économique et de trésorerie,
  **coût d'une heure de vol**, marge par mission (et par heure de post-production), CA par client.
- **Échéancier fiscal** : déclarations URSSAF, CFE (15 décembre, exonération l'année de création),
  déclaration des revenus (2042-C-PRO, CA de l'année précédente), échéances des documents ; alertes 10 à 15 jours avant.
- **TVA** : si la franchise est dépassée, cocher « assujetti » et renseigner le n° de TVA : les nouveaux devis et
  factures ont un taux par ligne, totaux HT / TVA / TTC, Factur-X catégorie S. Les pièces existantes gardent leur
  régime. Le CA micro reste calculé hors taxe.

### Vol et réglementation (V5)

- **Import des logs de vol** (menu *Importer des logs*) : CSV AirData, DJI Flight Log Viewer (Phantomhelp),
  Litchi, logs EdgeTX / OpenTX de la radio, blackbox Betaflight / INAV (CSV, ou brute). Date,
  durée, point de décollage, hauteur et éloignement max sont extraits, le fichier est joint au vol, un même log
  n'est jamais importé deux fois. Les .txt DJI chiffrés doivent d'abord être convertis en CSV.
  Blackbox brute (`.bbl`, `.bfl`, `.TXT` de carte SD, y compris `btfl_all.bbl` de la mémoire flash) : un vol par
  session armée, durée réelle lue dans les trames du log, sessions de moins de 10 s (armement au banc) ignorées,
  chaque session dédoublonnée même si elle revient dans un autre fichier. Si le contrôleur n'a pas d'horloge
  (date `0000-01-01`), indiquer la date des vols : les sessions sont placées à la suite à partir de 12 h.
  Si le contrôleur a un GPS, ses trames sont décodées : point de décollage, éloignement, hauteur et vitesse max,
  et **tracé du vol sur carte** (photo aérienne IGN, couleur selon la hauteur) dans la fiche du vol. Les CSV
  AirData, Litchi, DJI Flight Log Viewer et EdgeTX avec GPS donnent aussi un tracé.
- **Récence pilote** : vols et heures des 90 derniers jours par catégorie (A1/A3, A2, STS) et par type
  d'aéronef ; alerte si un titre est détenu sans vol récent dans sa catégorie (bonne pratique, pas une obligation
  en Ouverte).
- **Événements de sécurité** : compte rendu (type, gravité, causes, actions, photos), immobilisation de l'aéronef,
  calcul de l'obligation de déclaration sous 72 h (blessure grave, aéronef habité, événement grave en catégorie
  spécifique) avec alerte tant que ce n'est pas déclaré. Un vol saisi avec « incident » propose le compte rendu.
- **Météo de mission** (Open-Meteo, sans clé) : prévision heure par heure le jour de la mission (vent, rafales,
  pluie, visibilité, nuages, lever et coucher du soleil), comparée au vent max réglé sur chaque aéronef.
  Disponible 16 jours avant. Les NOTAM restent à consulter sur SOFIA Briefing.
- **Mode hors ligne** : l'appli s'installe sur le téléphone (PWA). Bouton « Préparer hors ligne » sur la mission :
  la mission et le formulaire de vol restent consultables sans réseau ; la checklist pré-vol, les démarches et la
  saisie d'un vol faites hors ligne sont gardées sur l'appareil et envoyées au retour du réseau.

### Production vidéo (V5)

- **Livrables par mission** : rushes, film monté, teaser, photos, orthophoto ; version, format, échéance, lien de
  livraison, statut (à faire, en cours, envoyé, retours, validé) ; tableau de production (kanban) et alertes de
  retard.
- **Validation client** : lien privé (`/p/livraison/…`) pour visionner, télécharger, **valider** ou **demander
  des modifications** (retours horodatés, ajoutés au suivi client). Nouvelle version en un clic.
- **Temps de post-production** : saisie manuelle ou **chrono** par tâche (dérushage, montage, étalonnage, son…),
  facturable ou non ; « Facturer le temps » crée une facture brouillon (une ligne par tâche, au taux horaire des
  paramètres) et marque le temps comme facturé.

### Profil exploitant

Nom commercial, raison sociale, télépilote, SIRET, n° d'exploitant UAS, coordonnées. Ces informations sont reprises dans les dossiers de mission, les devis et les factures (vendeur du Factur-X).
Une facture ne peut pas être émise sans SIRET, ni si l'activité est déclarée cessée.

## Feuille de route

- Double authentification (2FA).

## Développement local (Windows / Linux)

```sh
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Linux : .venv/bin/pip
export DJANGO_DEBUG=1                           # PowerShell : $env:DJANGO_DEBUG=1
python manage.py migrate
python manage.py seed_demo                      # compte de démo : demo / demo-cyneprod-2026 (DEBUG uniquement)
python manage.py runserver 8077
python manage.py test
```

## Installation en production (serveur maison)

```sh
git clone https://github.com/cynemos/drone.git ~/apps/drone && cd ~/apps/drone
cp .env.example .env    # renseigner DJANGO_SECRET_KEY, POSTGRES_PASSWORD, noms d'hôte, alertes
mkdir -p data/media data/postgres
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Générer une clé secrète : `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`.

L'appli écoute sur `127.0.0.1:8077` ; le reverse proxy nginx la publie. Le vhost est dans `/etc/nginx/sites-available/drone` (`proxy_pass http://127.0.0.1:8077;`, en-têtes `Host` et `X-Forwarded-Proto`, `client_max_body_size 50m`). Le certificat Let's Encrypt `cyneprod.org` couvre `drone.cyneprod.org`.

Les fichiers envoyés (certificats, logs, justificatifs) sont servis par Django uniquement à l'utilisateur connecté, jamais directement par nginx.

### Mise à jour

```sh
cd ~/apps/drone && git pull && docker compose up -d --build
```

Les migrations de base de données s'appliquent automatiquement au démarrage du conteneur.

### Sauvegardes

Sur lambretta, `deploy/sauvegarde_drone.sh` est installé dans `~/bin/sauvegarde_drone.sh` et lancé par cron à 4 h 30 :
dump de la base, fichiers envoyés, `.env` et config nginx, inventaire et sommes de contrôle. 7 jours gardés en local dans
`~/sauvegardes/auto-drone`, puis copie vérifiée sur le NAS (`/mnt/nas-sauvegardes/drone`, 30 jours + une par mois sur 12 mois).
Les échecs et un bilan du lundi partent sur le canal ntfy de `~/.config/lambretta-alerte`
(test : `BILAN=1 ~/bin/sauvegarde_drone.sh`).

`./backup.sh` est une alternative simple pour un autre serveur (dossier local `backups/`, 30 jours).

### Paramètres, e-mails et alertes

Menu *Réglages → Paramètres* (`/parametres/`) :

- **E-mail (SMTP)** : serveur, port, sécurité (STARTTLS ou SSL), identifiant, mot de passe, adresse d'expédition,
  adresse de réponse, copie cachée à soi-même. Pré-réglages Gmail, Outlook, OVH, IONOS, Infomaniak, Orange, Free et
  bouton **e-mail de test** (le message d'erreur du serveur s'affiche en cas d'échec). Gmail et Outlook demandent un
  mot de passe d'application. Le mot de passe est **chiffré en base** avec une clé dérivée de `DJANGO_SECRET_KEY`
  et n'est jamais réaffiché ; si cette clé change, il faut le saisir à nouveau.
- **Alertes** : canal ntfy, adresses du récapitulatif quotidien, délai d'alerte avant échéance, seuil de cycles batterie.
- **Appli** : adresse publique (liens envoyés aux clients), nom et slogan.

Sans serveur SMTP, aucun e-mail ne part (ils sont seulement écrits dans les logs du conteneur). Les réglages de la
page priment sur `.env` ; les variables `EMAIL_*`, `NTFY_URL`, `ALERT_EMAIL_TO`, `SITE_URL`, `APP_NAME` restent
utilisées quand le champ correspondant de la page est vide. Les relances automatiques s'activent dans les
paramètres micro-entreprise.

Menu *Réglages → Aide* : notice d'utilisation complète de l'appli. *À propos* : version et sources des données.

### Alertes

`NTFY_URL=https://ntfy.sh/<canal>` dans `.env` active le récapitulatif quotidien envoyé par le conteneur `scheduler` à `ALERT_HOUR` (7 h par défaut).

Le récapitulatif reprend aussi les alertes business et production : factures en retard, devis à relancer, prochaines
actions clients, seuils de TVA et plafond micro, échéances URSSAF / CFE / impôts, livrables en retard, récence pilote
et événements de sécurité à déclarer sous 72 h. Le même job envoie chaque matin les relances automatiques d'impayés.
