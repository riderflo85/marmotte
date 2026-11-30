# Marmotte : le back

Les services Python de Marmotte, qui tournent sur le Raspberry Pi : le **service web** (Django et django-ninja, servis par Uvicorn : `GET /api/health`, l'API des abonnements aux notifications et leur page de test), le service de **détection des pleurs** et le service des **notifications** Web Push. Ils partagent une base SQLite. Le reste de l'API arrive avec les lots suivants (`docs/plans/`).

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
| `MARMOTTE_APP_URL` | Adresse de l'app, sans « / » final, port compris (obligatoire) : base des liens ouverts par les notifications | `https://marmotte.example` (`.env.example`), ou `http://localhost:8000` pour essayer la page de test |
| `MARMOTTE_VAPID_SUBJECT` | Contact des jetons VAPID (facultatif) ; py_vapid refuse une adresse en `http` : sur le PC avec `http://localhost:8000`, y mettre une adresse https | `MARMOTTE_APP_URL` par défaut |
| `MARMOTTE_PUSH_TEST_PAGE` | Sert la page de test des notifications sous `/push-test/` (facultatif) | `false` par défaut |

Une variable déjà définie dans le terminal l'emporte sur le `.env`. `MARMOTTE_ENV_FILE` permet de lire un autre fichier que `backend/.env` ; vide, aucun fichier n'est lu. Sans `.env` ni variables, le back démarre en mode production et s'arrête aussitôt, faute de clé secrète. Sur le Pi, c'est systemd qui fournit les variables.

## Lancer en développement

```bash
uv run python manage.py migrate                      # crée la base (une fois, et après chaque mise à jour)
uv run uvicorn marmotte.asgi:application --reload
```

- <http://127.0.0.1:8000/api/health> : répond `{"status": "ok", "version": "0.1.0"}` ;
- <http://127.0.0.1:8000/api/docs> : documentation interactive de l'API.

Si le port 8000 est déjà pris par un autre programme, ajouter `--port 8001` (et changer l'adresse en conséquence).

Les commandes de Django passent par `manage.py`, par exemple `uv run python manage.py check`.

## Tests et qualité

```bash
uv run pytest -m "not hardware and not model and not bench"   # comme la CI
uv run ruff check          # style
uv run ruff format         # mise en forme
uv run pyright             # types
```

Les tests ne lisent jamais votre `.env` : pytest-env vide `MARMOTTE_ENV_FILE`, ce qui coupe sa lecture, et fixe leurs propres valeurs (`pyproject.toml`), même si le terminal en définit d'autres. Les marqueurs `hardware` (vrai matériel, sur le Pi), `model` (fichier YAMNet) et `bench` (banc d'essai complet) désignent les tests exclus de la CI de base. Depuis la racine du dépôt, `just lint` et `just test` lancent tout, back et front.

## Détection des pleurs

Le service de détection lit un fichier son ou le micro, et met chaque alerte dans la file d'envoi des notifications (le mode est fixé à Sieste jusqu'au lot 4). Il lui faut le `.env` et la base (`manage.py migrate`) ; avec `--print`, il écrit les alertes sur une ligne JSON chacune, sans base :

```bash
uv run python -m marmotte.detection --wav sieste.flac            # un fichier WAV ou FLAC
uv run python -m marmotte.detection --alsa micro                 # le micro partagé du Pi
uv run python -m marmotte.detection --wav sieste.flac --print    # alertes en JSON, sans base
```

Au premier lancement, le modèle YAMNet (environ 4 Mo) est téléchargé dans `models/`, d'après `models/models.toml`, et vérifié par son empreinte SHA-256 ; il est ignoré par Git et `just deploy` ne l'écrase pas sur le Pi. Sur le Pi, la lecture du micro demande PortAudio : `sudo apt install libportaudio2`.

Le banc d'essai rejoue 127 sons libres (`bench/`) et mesure les pleurs manqués et les fausses alertes :

```bash
uv run python -m marmotte.detection.bench run       # rapport ; code de sortie 1 si le garde-fou de la CI échoue
uv run python -m marmotte.detection.bench run --sensitivity high   # low, medium (par défaut) ou high
uv run pytest -m "model or bench"                   # tests avec le vrai modèle et banc complet (quelques minutes)
```

Fonctionnement, réglages et limites : `docs/features/detection-des-pleurs.md`.

## Notifications

Le service des notifications envoie les notifications Web Push de la file d'envoi aux téléphones abonnés, et la détection prend le relais si ce service est arrêté :

```bash
uv run python -m marmotte.notifications    # jusqu'à Ctrl+C ou SIGTERM
```

Sans téléphone, `MARMOTTE_PUSH_TEST_PAGE=true` sert la page `/push-test/` du serveur de dev, qui abonne un navigateur et lui envoie un test (sur le PC, avec Google Chrome : `MARMOTTE_APP_URL=http://localhost:8000` et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`). L'essai sur un iPhone demande un certificat HTTPS : `docs/runbooks/tester-les-notifications-sur-iphone.md`. Fonctionnement, réglages et limites : `docs/features/notifications.md`.

## Organisation

```
backend/
  .env.example        modèle du fichier .env
  manage.py
  pyproject.toml      dépendances et réglages des outils ; uv.lock fige les versions
  marmotte/
    __version__.py    version de Marmotte (SemVer)
    asgi.py           point d'entrée d'Uvicorn
    urls.py           sert l'API sous /api/
    api.py            l'API django-ninja, qui monte le routeur de chaque module
    settings/         réglages : base.py, dev.py, prod.py, thèmes django/ et project/
    base/             premier module
      schemas/        schémas des données de l'API (un fichier par objet)
      views/          points d'API (un fichier par objet, chacun avec son routeur)
      api_urls.py     assemble les routeurs du module
      tests/          tests du module (tests_views/, test_<sujet>.py…)
    common/           types partagés par les services (modes, catégories de sons, types de notifications)
    detection/        détection des pleurs : un fichier par sujet (audio, niveau, modèle, décision…) ; sans Django,
                      sauf queue_sink.py (file d'envoi et filet) et last_resort.py (dernier recours)
      bench/          banc d'essai : manifeste, préparation des sons, rejeu
      data/           noms des catégories de YAMNet
    phones/           les téléphones des parents (modèle Phone)
    notifications/    file d'envoi (modèles, migrations), service (python -m marmotte.notifications), API des
                      abonnements, page de test (push_test/) ; utils/ : file, envoi, textes, clé VAPID
  bench/              sons du banc (FLAC), manifest.toml, CREDITS.md
  models/             models.toml ; les modèles téléchargés n'entrent pas dans Git
```

Pour ajouter un point d'API à un module : son schéma dans `schemas/<objet>.py`, ses routes dans `views/<objet>.py` (un `Router` django-ninja), puis le routeur ajouté dans `api_urls.py`, et les tests dans `tests/tests_views/`.
