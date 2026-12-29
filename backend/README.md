# Marmotte : le back

Les services Python de Marmotte, qui tournent sur le Raspberry Pi : le **service web** (Django et django-ninja, servis par Uvicorn : `GET /api/health`, le mode du babyphone et son état complet par SSE, les réglages, les destinataires des alertes, l'API des abonnements aux notifications et leur page de test, le relais du live et l'état de la caméra, la surveillance des pannes, le redémarrage, la température, l'app construite), le service de **détection des pleurs** et le service des **notifications** Web Push. Ils partagent une base SQLite. Le reste de l'API arrive avec les lots suivants (`docs/plans/`).

## Prérequis

- [uv](https://docs.astral.sh/uv/getting-started/installation/). Il installe lui-même **Python 3.14** (version figée dans `.python-version`) : rien d'autre à installer.

## Installation

```bash
cd backend
uv sync
```

`uv sync` crée l'environnement `.venv/` et y installe les dépendances, outils de développement compris, aux versions exactes de `uv.lock`.

## Configuration

Les réglages viennent de variables d'environnement. Sur le PC, on les écrit dans un fichier `.env` (ignoré par Git), lu au démarrage :

```bash
cp .env.example .env
```

Puis remplacer `change-me` par une vraie clé, générée avec :

```bash
uv run python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

| Variable | Rôle | Valeur sur le PC |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | Mode : développement ou production | `marmotte.settings.dev` |
| `DJANGO_SECRET_KEY` | Clé secrète de Django (obligatoire) | Une clé générée |
| `DJANGO_ALLOWED_HOSTS` | Noms acceptés par le serveur, séparés par des virgules | `127.0.0.1,localhost` |
| `MARMOTTE_DATA_DIR` | Dossier des données du babyphone : base SQLite, clé VAPID (facultatif) | `backend/.data/` par défaut |
| `MARMOTTE_APP_URL` | Adresse de l'app, sans « / » final, port compris s'il n'est pas 443 (obligatoire) : base des liens ouverts par les notifications ; sur le Pi, `https://<nom>` sans port | `https://marmotte.example` (`.env.example`), ou `http://localhost:4173` (`npm run preview`) pour essayer l'app construite |
| `MARMOTTE_VAPID_SUBJECT` | Contact des jetons VAPID (facultatif) ; py_vapid refuse une adresse en `http` : sur le PC avec `http://localhost:4173`, y mettre une adresse https | `MARMOTTE_APP_URL` par défaut |
| `MARMOTTE_PUSH_TEST_PAGE` | Sert la page de test des notifications sous `/push-test/` (facultatif) | `false` par défaut |
| `MARMOTTE_GO2RTC_URL` | API de go2rtc, qui diffuse l'image et le son du live (facultatif) | `http://127.0.0.1:1984` par défaut |
| `MARMOTTE_LIVE_TEST_PAGE` | Sert la page d'essai du live sous `/live-test/` (facultatif) | `false` par défaut |
| `MARMOTTE_DNS_ZONE` | Zone chez Infomaniak (facultatif) : remplie, le web tient à jour les enregistrements du nom de `MARMOTTE_APP_URL`, qui doit en être un sous-nom | vide par défaut (le PC) |
| `MARMOTTE_DNS_CREDENTIALS` | Fichier du jeton d'Infomaniak, celui de certbot (facultatif) | `~/.config/marmotte/infomaniak.ini` par défaut |
| `MARMOTTE_RUN_DIR` | Dossier d'exécution, en mémoire vive : état en direct de la détection, verrou du web, fichier de simulation (facultatif) | `/run/marmotte` s'il existe, sinon `$XDG_RUNTIME_DIR/marmotte`, sinon `.data/run` |
| `MARMOTTE_SIMULATION` | Simule l'horloge du démarrage et l'heure, la caméra, le réseau et le capteur (facultatif ; PC seulement ; requis sur un Mac par le web, le service des notifications et la détection sans `--print`) | `false` par défaut ; `true` pour essayer les modes |

Une variable déjà définie dans le terminal l'emporte sur le `.env`. `MARMOTTE_ENV_FILE` permet de lire un autre fichier que `backend/.env` ; vide, aucun fichier n'est lu. Sans `.env` ni variables, le back démarre en mode production et s'arrête aussitôt, faute de clé secrète. Sur le Pi, c'est systemd qui fournit les variables.

## Lancer en développement

```bash
uv run python manage.py migrate                      # crée la base (une fois, et après chaque mise à jour)
just web                                             # à la racine du dépôt
```

`just web` lance `uv run uvicorn marmotte.asgi:application --reload --timeout-graceful-shutdown 3` (dans `backend/`) : l'API, le flux SSE et la boucle du web, rechargés à chaque changement du code.

- <http://127.0.0.1:8000/api/health> : répond `{"status": "ok", "version": "0.1.0"}` ;
- <http://127.0.0.1:8000/api/docs> : documentation interactive de l'API ;
- <http://localhost:8000/api/state> : l'état complet du babyphone ; `/api/state/events` le pousse en SSE. Les deux demandent un appareil appairé : `curl --max-time 30 -N -b /tmp/marmotte-cookie http://localhost:8000/api/state/events`, avec le cookie obtenu comme dans `docs/features/appairage.md`, « Appeler l'API à la main » (il vaut pour `localhost`, pas pour `127.0.0.1`).

Si le port 8000 est déjà pris par un autre programme, lancer Uvicorn à la main avec `--port 8001` (et changer l'adresse en conséquence). Un seul processus Uvicorn (`--workers 1`) : la boucle du web et l'état du flux vivent dans le processus. L'option `--timeout-graceful-shutdown 3` est nécessaire parce qu'une connexion SSE ne se termine jamais seule : sans elle, l'arrêt attend le téléphone.

Les commandes de Django passent par `manage.py`, par exemple `uv run python manage.py check`.

## Tests et qualité

```bash
uv run pytest -n 5 --maxschedchunk 1 -m "not hardware and not model and not bench"   # ceux de la CI, en parallèle
uv run ruff check          # style
uv run ruff format         # mise en forme
uv run pyright             # types
```

Les tests ne lisent jamais votre `.env` : pytest-env vide `MARMOTTE_ENV_FILE`, ce qui coupe sa lecture, et fixe leurs propres valeurs (`pyproject.toml`), même si le terminal en définit d'autres. Les marqueurs `hardware` (vrai matériel, sur le Pi), `model` (fichier YAMNet) et `bench` (banc d'essai complet) désignent les tests exclus de la CI de base. Depuis la racine du dépôt, `just lint` et `just test` lancent tout, back et front.

## Détection des pleurs

Le service de détection lit un fichier son ou le micro, et met chaque alerte dans la file d'envoi des notifications. Il suit le mode du babyphone et les réglages de l'app (relus dans la base chaque seconde ; sans lecture possible, il écoute en Sieste) et écrit son état dans `RUN_DIR`. Il lui faut le `.env` et la base (`manage.py migrate`) ; avec `--print`, il écrit les alertes sur une ligne JSON chacune, sans base, le mode fixé à Sieste :

```bash
uv run python -m marmotte.detection --wav sieste.flac            # un fichier WAV ou FLAC
uv run python -m marmotte.detection --alsa micro                 # le micro partagé du Pi
uv run python -m marmotte.detection --wav sieste.flac --print    # alertes en JSON, sans base
uv run python -m marmotte.detection --wav sieste.flac --loop --realtime   # au rythme réel, comme un micro (simulation)
```

Au premier lancement, le modèle YAMNet (environ 4 Mo) est téléchargé dans `models/`, d'après `models/models.toml`, et vérifié par son empreinte SHA-256 ; il est ignoré par Git et `just deploy` ne l'écrase pas sur le Pi. Sur le Pi, la lecture du micro demande PortAudio : `sudo apt install libportaudio2`.

Le banc d'essai rejoue 127 sons libres (`bench/`) et mesure les pleurs manqués et les fausses alertes :

```bash
uv run python -m marmotte.detection.bench run       # rapport ; code de sortie 1 si le garde-fou de la CI échoue
uv run python -m marmotte.detection.bench run --sensitivity high   # low, medium (par défaut) ou high
uv run pytest -m "model or bench"                   # tests avec le vrai modèle et banc complet (quelques minutes)
```

Fonctionnement, réglages et limites : `docs/features/detection-des-pleurs.md`.

## Appairage

L'API est fermée par défaut : seuls les appareils du nid l'utilisent. Le premier appairage demande le code de l'étiquette :

```bash
uv run python manage.py create_label_code         # affiché une seule fois ; --replace pour en faire un neuf
uv run python manage.py simulate reset-button     # PC : imite le bouton caché, qui efface le nid
```

Une route nouvelle est fermée ; les routes publiques sont listées dans `marmotte/nest/tests/test_auth.py`. Fonctionnement : `docs/features/appairage.md`.

## Modes, état et simulation

Le web garde le mode du babyphone (démarrage, mise en place, compte à rebours, Sieste, Surveillance silencieuse, Maintenance), teste le micro, signale les pannes (détection, notifications, micro, caméra), mesure la température, redémarre le Pi à la demande, et pousse l'état complet à l'app par SSE. Sur le PC, `MARMOTTE_SIMULATION=true` simule l'horloge du démarrage, la caméra (la fausse caméra de go2rtc : `just go2rtc`, voir « Live ») et le réseau ; la détection lancée avec `--loop --realtime` sur un fichier donne un micro `ok`.

```bash
uv run python manage.py simulate show            # le démarrage simulé, la caméra, le câble et le Wi-Fi
uv run python manage.py simulate reboot          # simule un redémarrage (la détection n'est pas à relancer)
uv run python manage.py simulate camera failed   # ou ok
uv run python manage.py simulate cable unplugged # ou online, offline ; aussi home-wifi, wifi-internet et setup-phone on|off
uv run python manage.py simulate climate 21.5 75  # ou none ; aussi board 82 (la puce) et clock synced|unsynced
curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST -H 'Content-Type: application/json' -d '{"countdown_s": 10}' http://localhost:8000/api/modes/sieste
```

L'API demande la clé d'un appareil appairé : sans elle, ce `curl` répond 401 (voir `docs/features/appairage.md`, « Appeler l'API à la main »). Fonctionnement, routes, réglages, parcours complet en simulation et limites : `docs/features/modes-et-etat.md`. Pannes et redémarrage : `docs/features/surveillance.md` (sur un PC sous Linux sans `MARMOTTE_SIMULATION=true`, le bouton redémarre vraiment le PC) ; température : `docs/features/temperature.md`.

## Live

Le live montre et fait entendre le bébé en moins d'une seconde, sur le réseau local : go2rtc diffuse l'image de la caméra et le son du micro, `marmotte-web` relaie la négociation WebRTC (`POST /api/live/offer`), suit l'état de la caméra (`ok`, `failed`, `unknown`, `standby`) et commande le filtre infrarouge (Jour / Nuit, `PATCH /api/preferences`). Sur le PC, un vrai go2rtc sert une fausse caméra (**ffmpeg** avec libx264 et libopus requis) :

```bash
just go2rtc    # à la racine du dépôt : go2rtc 1.9.15 (téléchargé au premier lancement) et la fausse caméra
just web       # dans un autre terminal ; avec MARMOTTE_LIVE_TEST_PAGE=true, la page d'essai est sur /live-test/
uv run python manage.py simulate camera failed   # la fausse caméra s'arrête ; ok la relance (MARMOTTE_SIMULATION=true)
```

Sur le Pi, `just prepare-pi` installe go2rtc, le micro partagé et le reste de ce qu'il faut (relançable sans risque), et le runbook déroule le livrable : `docs/runbooks/tester-le-live-sur-le-pi.md`. L'API du live n'est ouverte qu'aux appareils appairés. Fonctionnement, réglages et limites : `docs/features/live.md`.

## Notifications

Le service des notifications envoie les notifications Web Push de la file d'envoi aux téléphones abonnés, et la détection prend le relais si ce service est arrêté :

```bash
uv run python -m marmotte.notifications    # jusqu'à Ctrl+C ou SIGTERM
```

Sans téléphone, `MARMOTTE_PUSH_TEST_PAGE=true` sert la page `/push-test/` du serveur de dev, qui abonne un navigateur déjà appairé et lui envoie un test (sur le PC, avec Google Chrome : `MARMOTTE_APP_URL=http://localhost:4173` et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`). Sur un iPhone, elle n'est plus utilisable depuis l'appairage : essayer avec l'app (`docs/runbooks/tester-les-notifications-sur-iphone.md`). Fonctionnement, réglages et limites : `docs/features/notifications.md`.

## Réseau

Le web suit et pilote le réseau (module `network`) ; sur le PC, des réseaux fictifs avec `MARMOTTE_SIMULATION=true`. Sur le Pi, il passe par `nmcli` (essayé en partie sur le Pi) ; `manage.py create_setup_wifi` crée le Wi-Fi de configuration (`just setup-wifi` depuis le PC). Fonctionnement : `docs/features/reseau.md` ; essai : `docs/runbooks/tester-le-reseau.md`.

## L'app et le client de l'API

`marmotte-web` ne sert plus aucune page de l'app (`GET /` répond 404) : sur le Pi, nginx la sert (`/srv/marmotte/frontend/`, où `just deploy` l'envoie) et relaie `/api/` vers Uvicorn, qui n'écoute que sur `127.0.0.1:8000` ; sur le PC, l'app construite (`npm run build`) s'essaie avec `npm run preview` (port 4173, qui relaie `/api` vers `just web`). Le module `webapp/` et `MARMOTTE_FRONTEND_DIR` ont été retirés au lot 7. `just deploy` demande GNU rsync 3.2.3 ou plus (`--mkpath`, `--chmod`) : le `rsync` d'un Mac (openrsync) ne convient pas, `brew install rsync` puis `/usr/local/bin` (ou `/opt/homebrew/bin`) avant `/usr/bin` dans le `PATH`. Sur le Pi, les trois programmes sont des services systemd (`marmotte-web`, `marmotte-detection`, `marmotte-notifications`) ; en lancer un à la main demande d'arrêter d'abord son service. Le nom, le certificat, nginx et le pare-feu : `docs/features/nom-et-https.md`.

Le client de l'app est généré à partir du schéma OpenAPI de l'API. `just api`, à la racine du dépôt, écrit le schéma puis génère le client :

```bash
uv run python manage.py export_api_schema    # écrit frontend/openapi.json (--output <fichier> pour un autre fichier)
just api                                     # le schéma, puis le client de l'app (npm run api:generate)
```

Un changement de l'API (une route, un champ, un code de refus) ou de sa version change le schéma : relancer `just api` et commiter `frontend/openapi.json` et `frontend/src/api/generated/` avec lui, sinon la CI échoue. Les routes portent le nom de leur fonction de vue (`get_state`, `post_sieste`…), qu'un test vérifie unique. Fonctionnement : `docs/features/app.md`.

## Organisation

```
backend/
  .env.example        modèle du fichier .env
  manage.py
  pyproject.toml      dépendances et réglages des outils ; uv.lock fige les versions
  marmotte/
    __version__.py    version de Marmotte (SemVer)
    asgi.py           point d'entrée d'Uvicorn
    urls.py           sert l'API sous /api/, les pages de test et, en dernier, l'app
    api.py            l'API django-ninja, qui monte le routeur de chaque module
    settings/         réglages : base.py, dev.py, prod.py, thèmes django/ et project/
    base/             premier module (santé de l'API, cycle de vie ASGI, commandes simulate et export_api_schema)
      schemas/        schémas des données de l'API (un fichier par objet)
      views/          points d'API (un fichier par objet, chacun avec son routeur)
      api_urls.py     assemble les routeurs du module
      tests/          tests du module (tests_views/, test_<sujet>.py…)
    common/           types et outils partagés par les services, sans Django (modes, catégories de sons, types de
                      notifications ; horloge du démarrage, simulation, fichier en direct)
    detection/        détection des pleurs : un fichier par sujet (audio, niveau, modèle, décision…) ; sans Django,
                      sauf queue_sink.py (file d'envoi et filet), last_resort.py (dernier recours) et
                      mode_reader.py (mode et réglages lus dans la base, imports faits à la lecture)
      bench/          banc d'essai : manifeste, préparation des sons, rejeu
      data/           noms des catégories de YAMNet
    modes/            le mode du babyphone : ModeState, calcul du mode (utils/machine.py), actions et démarrage,
                      API /api/modes
    preferences/      les réglages de l'app (modèle Preferences, API /api/preferences)
    status/           l'état complet (StateOut), le micro et ses tests, la boucle du web, le flux SSE, les pannes et le
                      redémarrage ; API /api/state, /api/mic-test, /api/camera, /api/reboot
    live/             le live : client de go2rtc, état de la caméra (CameraWatcher), filtre Jour / Nuit,
                      relais de la négociation (API /api/live/offer), page d'essai (live_test/), fausse caméra du PC
    nest/             le nid : personnes, invitations, clé d'appareil (authentification de toute l'API), code de
                      l'étiquette, bouton de réinitialisation ; API /api/pairing et /api/nest
    climate/          température et humidité : capteur SHT31-D et puce du Pi (réels et simulés), tâche
                      ClimateWatcher ; pas de modèle ni d'API
    phones/           les appareils des parents (modèle Phone), règles et API des destinataires et du retrait
                      (/api/phones)
    notifications/    file d'envoi (modèles, migrations), service (python -m marmotte.notifications), API des
                      abonnements, page de test (push_test/) ; utils/ : file, envoi, textes, clé VAPID
    network/          le réseau : décision (ouvrir le Wi-Fi de configuration…), tâche NetworkWatcher, réseau simulé ;
                      API /api/networks et /api/setup-wifi
    naming/           le nom et le certificat : NameWatcher (enregistrements DNS chez Infomaniak), CertificateWatcher
                      (certificat servi par nginx), client de l'API d'Infomaniak, test du DNS64 ; pas de modèle ni d'API
  bench/              sons du banc (FLAC), manifest.toml, CREDITS.md
  models/             models.toml ; les modèles téléchargés n'entrent pas dans Git
```

Pour ajouter un point d'API à un module : son schéma dans `schemas/<objet>.py`, ses routes dans `views/<objet>.py` (un `Router` django-ninja), puis le routeur ajouté dans `api_urls.py`, et les tests dans `tests/tests_views/`.
