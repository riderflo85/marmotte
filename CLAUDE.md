# Marmotte

Babyphone vidéo fait maison sur Raspberry Pi 4 : live image et son sur le réseau local, détection des pleurs par IA (YAMNet), notifications Web Push vers une app PWA.
L'image et le son du bébé ne quittent jamais le réseau local ; aucun enregistrement, aucun cloud, aucun compte.
Back : Python 3.14, Django 6 + django-ninja, Uvicorn, SQLite. Front : React 19, TypeScript, Vite. Dépôt public sur GitHub.

## Commandes

Python est installé et géré par **uv** (version figée dans `backend/.python-version`) ; Node.js 24 par **nvm** (`nvm use` dans `frontend/`, qui lit `.nvmrc`).

| Besoin | Commande |
|---|---|
| Installer le back | `cd backend && uv sync` |
| Configurer le back | `cd backend && cp .env.example .env`, puis y mettre une clé générée (commande dans le fichier) |
| Tests back (ceux de la CI, en parallèle) | `cd backend && uv run pytest -n 5 --maxschedchunk 1 -m "not hardware and not model and not bench"` (pytest-xdist, une base par processus ; la CI les lance l'un après l'autre) |
| Style et types du back | `uv run ruff check`, `uv run ruff format`, `uv run pyright` (dans `backend/`) |
| Serveur de dev | `just web` (= `cd backend && uv run uvicorn marmotte.asgi:application --reload --timeout-graceful-shutdown 3`) : l'API, le flux SSE et la boucle du web ; `/api/health`, `/api/docs` |
| Installer le front | `cd frontend && npm ci` |
| Front | `npm run dev`, `npm run lint`, `npm run typecheck`, `npm run format:check`, `npx vitest --run`, `npm run build` (dans `frontend/`) |
| App (PC) | `cd frontend && nvm use && npm run dev` (Vite, port 5173, qui relaie `/api` vers `just web` ; **pas de service worker**) ; pour essayer l'app construite, son service worker et les notifications : `npm run build`, puis `npm run preview` (Vite, port 4173, qui relaie `/api` vers `just web`, sert les mêmes en-têtes que nginx) ; `just web` ne sert plus aucune page de l'app ; fonctionnement : `docs/features/app.md`, essai sur le PC et sur les appareils : `docs/runbooks/tester-l-app.md` |
| Client d'API de l'app | `just api` (= `cd backend && uv run python manage.py export_api_schema`, qui écrit le schéma dans `frontend/openapi.json`, puis `cd frontend && npm run api:generate`, qui génère le client dans `frontend/src/api/generated/`) : à lancer après tout changement de l'API du back, de ses routes ou de sa version, et à commiter avec ; la CI échoue sinon |
| Parcours Playwright | `cd frontend && npm run build && npm run e2e` (l'app construite, un faux babyphone dans la page, iPhone et iPad avec WebKit, PC avec Chromium) ; une fois : `npx playwright install chromium webkit`, puis, pour les bibliothèques système de WebKit, `sudo npx playwright install-deps webkit` (depuis `frontend/`) |
| Tout le lint, tous les tests | `just lint`, `just test` |
| Appairage | `cd backend && uv run python manage.py create_label_code` (code de l'étiquette, affiché une fois ; `--replace` pour un neuf) ; fonctionnement : `docs/features/appairage.md`, essai sur le Pi : `docs/runbooks/tester-l-appairage.md` |
| Détection des pleurs | `cd backend && uv run python -m marmotte.detection --wav <fichier>` (ou `--alsa micro` sur le Pi) ; ses alertes vont dans la file des notifications (base requise), `--print` les écrit en JSON sans base ; `--realtime` (avec `--wav`) lit le fichier au rythme réel, comme un micro |
| Notifications | `cd backend && uv run python manage.py migrate`, puis `uv run python -m marmotte.notifications` (le service ; comme la détection sans `--print`, il refuse de démarrer si une migration manque) ; page de test : `MARMOTTE_PUSH_TEST_PAGE=true`, puis `/push-test/` (essai sur iPhone : `docs/runbooks/tester-les-notifications-sur-iphone.md`) |
| Live (PC) | `just go2rtc` (go2rtc 1.9.15 avec une fausse caméra et un bip, téléchargé au premier lancement ; **ffmpeg** avec libx264 et libopus requis sur le PC), à côté de `just web` ; page d'essai : `MARMOTTE_LIVE_TEST_PAGE=true`, puis `/live-test/` ; fonctionnement : `docs/features/live.md` |
| Simulation (PC) | `MARMOTTE_SIMULATION=true`, puis `cd backend && uv run python manage.py simulate show`, `simulate reboot`, `simulate camera ok\|failed`, `simulate cable online\|offline\|unplugged`, `simulate home-wifi on\|off`, `simulate setup-phone on\|off`, `simulate reset-button` (imite le bouton tenu, qui efface le nid et les Wi-Fi) ; la caméra simulée passe par go2rtc (`just go2rtc` dans un autre terminal, sinon elle est `failed` et le démarrage attend 2 min) ; la détection lancée avec `--wav <fichier> --loop --realtime` donne un micro `ok` ; parcours complet : `docs/features/modes-et-etat.md` |
| Banc de la détection | `cd backend && uv run python -m marmotte.detection.bench run`, tests `uv run pytest -m "model or bench"` |
| Hooks pre-commit | `uvx pre-commit install` (une fois : contrôles avant le commit, pré-remplissage et contrôle du message), `uvx pre-commit run --all-files` |
| Préparer le Pi de dev | `just prepare-pi` (mêmes arguments que `just deploy`, dans l'ordre) : envoie `system/` et lance `system/prepare-pi.sh` avec `sudo` (ffmpeg, go2rtc et son utilisateur, micro partagé `dsnoop`, lignes de `config.txt`, puis nginx, le pare-feu nftables, le réglage `tcp_retries2`, le dossier `/srv/marmotte/frontend`, certbot et sa minuterie, nos trois services, `/run/marmotte`, la règle polkit, puis le réseau : `iw`, `dnsmasq-base`, pays FR, radio allumée, redirection des noms), relançable sans risque ; avant le premier passage, arrêter la détection et tout go2rtc lancé à la main ; l'étape nginx est sautée, en le disant, tant que `MARMOTTE_APP_URL` ou le premier certificat manque ; essai du live : `docs/runbooks/tester-le-live-sur-le-pi.md`, du nom et du HTTPS : `docs/runbooks/tester-le-nom-et-le-https.md` |
| Déployer sur le Pi de dev | `just deploy` (par défaut `marmotte-dev.local`, clé `~/.ssh/id_ed25519_raspi`), `just deploy <hôte>`, `just deploy <hôte> <clé ssh>` : arguments dans l'ordre, sans `nom=` (`host=x` serait pris comme nom d'hôte) ; s'arrête d'abord si `/srv/marmotte/frontend` n'est pas modifiable ou si les services manquent sur le Pi (lancer `just prepare-pi`), puis construit l'app sur le PC (`npm ci` et `npm run build` : **Node dans le shell**, `nvm use` dans `frontend/`) et l'envoie dans ce dossier, d'où nginx la sert, puis arrête les trois services, envoie le back, applique les migrations et les relance ; le `.env` du Pi doit contenir `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` et `MARMOTTE_APP_URL` (`https://<nom>`, sans port) avant ; depuis un Mac : GNU rsync 3.2.3 ou plus (`brew install rsync`, avant `/usr/bin` dans le `PATH`), car openrsync refuse `--mkpath` et `--chmod` |
| Services sur le Pi | `marmotte-web`, `marmotte-detection`, `marmotte-notifications` (systemd ; `systemctl stop\|start\|restart` sans `sudo`, journal : `journalctl -u`) ; Uvicorn n'écoute que sur `127.0.0.1:8000` (nginx est devant, sur 80 et 443) |
| Réseau | `docs/features/reseau.md` (fonctionnement), `docs/runbooks/tester-le-reseau.md` (essais ; simulation sur le PC). Sur le Pi : `just setup-wifi [hôte] [clé] [--replace]` crée le Wi-Fi de configuration et affiche une seule fois son mot de passe et son QR code (Node dans le shell ; `--replace` en tire un neuf), par le câble ou le réseau de la maison, jamais par le Wi-Fi du Pi |
| Nom et HTTPS | `docs/features/nom-et-https.md` (fonctionnement) et `docs/runbooks/tester-le-nom-et-le-https.md` (premier certificat, essais sur le Pi, retour en arrière) ; `uv run pytest marmotte/naming/tests/test_nginx.py` lance un vrai nginx (sautés sur un Mac ou sans nginx, jamais dans la CI) |

Marqueurs pytest : `hardware` (vrai matériel, sur le Pi seulement), `model` (fichier YAMNet requis), `bench` (banc d'essai complet). La CI de base les exclut.

Réglages lus dans l'environnement, ou dans `backend/.env` (chargé par python-dotenv, qui ne remplace jamais une variable déjà définie) : `DJANGO_SETTINGS_MODULE` (`marmotte.settings.dev` sur le PC, `marmotte.settings.prod` sur le Pi et par défaut), `DJANGO_SECRET_KEY` (obligatoire), `DJANGO_ALLOWED_HOSTS` (obligatoire, séparés par des virgules), `MARMOTTE_DATA_DIR` (par défaut `backend/.data/`), `MARMOTTE_APP_URL` (obligatoire : adresse de l'app, `https://<nom>` sans port sur le Pi, `http://localhost:4173` sur le PC), `MARMOTTE_VAPID_SUBJECT` (facultatif, par défaut l'adresse de l'app ; py_vapid refuse une adresse en `http` comme identité VAPID, donc sur le PC avec `http://localhost:4173`, `https://marmotte.example`), `MARMOTTE_PUSH_TEST_PAGE` (page de test des notifications, `false` par défaut), `MARMOTTE_GO2RTC_URL` (API de go2rtc, `http://127.0.0.1:1984` par défaut), `MARMOTTE_LIVE_TEST_PAGE` (page d'essai du live sous `/live-test/`, `false` par défaut), `MARMOTTE_DNS_ZONE` (zone chez Infomaniak, vide par défaut : le web ne tient à jour le nom que si elle est remplie ; le nom de `MARMOTTE_APP_URL` doit en être un sous-nom), `MARMOTTE_DNS_CREDENTIALS` (fichier du jeton, celui de certbot, `~/.config/marmotte/infomaniak.ini` par défaut), `MARMOTTE_RUN_DIR` (dossier d'exécution en mémoire vive : état en direct de la détection, verrou du web, fichier de simulation ; par défaut `/run/marmotte` s'il existe, sinon `$XDG_RUNTIME_DIR/marmotte`, sinon `DATA_DIR/run`), `MARMOTTE_SIMULATION` (horloge du démarrage, caméra et réseau simulés, `false` par défaut ; PC seulement). `MARMOTTE_ENV_FILE` désigne un autre fichier que `backend/.env` ; vide, aucun fichier n'est lu. Les tests ne lisent jamais le `.env` du développeur : pytest-env vide `MARMOTTE_ENV_FILE` et fixe leurs valeurs, `DJANGO_SETTINGS_MODULE` compris (`backend/pyproject.toml`).

## Organisation

- `backend/` : paquet Python `marmotte` à plat (`backend/marmotte/`, à côté de `manage.py`). Détail et commandes : `backend/README.md`.
  - `marmotte/settings/` : `base.py` assemble les thèmes `django/` (un fichier par sujet) et `project/` (réglages propres à Marmotte) ; `dev.py` et `prod.py` par-dessus (`DEBUG` fixé là, pas de variable). Chaque valeur se lit avec `get_config_value` (`marmotte/settings/__init__.py`), qui arrête le démarrage si une variable obligatoire manque. `import *` seulement dans ce dossier.
  - Un module par domaine (`marmotte/base/`, puis `detection`, `nest` pour le nid et l'appairage (personnes, invitations, clé d'appareil, code de l'étiquette, bouton de réinitialisation), `phones` pour les appareils des parents et leurs règles de destinataires et de retrait, `notifications` pour la file d'envoi, le service, l'API des abonnements et la page de test, `modes` pour le mode du babyphone (`ModeState`, `effective_mode`, les actions, le démarrage), `preferences` pour les réglages, `status` pour l'état complet, le micro, la boucle du web et le flux SSE, `live` pour la caméra (go2rtc, `CameraStatus`), le filtre Jour / Nuit, le relais du live, la page d'essai et la fausse caméra du PC, `naming` pour le nom et le certificat (`NameWatcher` qui tient les enregistrements DNS à jour, `CertificateWatcher` qui lit le certificat servi, le client de l'API d'Infomaniak, le test du DNS64), `network` pour le réseau (décision d'ouvrir le Wi-Fi de configuration, tâche `NetworkWatcher`, réseau simulé, API `/api/networks` et `/api/setup-wifi`), `common` pour ce que plusieurs modules partagent (dont la tâche des surveillants `watch_task.py` et la lecture de l'adresse du Pi) ; `base` porte aussi la commande `export_api_schema`, qui écrit `frontend/openapi.json`…) : `apps.py`, `models/`, `schemas/` (schémas django-ninja, l'équivalent des serializers), `views/` (un fichier par objet, chacun avec son `Router` ninja), `api_urls.py` (assemble les routeurs du module), `admin.py`, `utils/`, `management/commands/`, `tests/` (`tests_models/`, `tests_schemas/`, `tests_views/`, `test_<sujet>.py`). Un fichier par objet dans chaque dossier.
  - `marmotte/api.py` monte le routeur de chaque module ; `marmotte/urls.py` le sert sous `/api/` ; `marmotte/asgi.py` est le point d'entrée d'Uvicorn.
- `frontend/` : l'app PWA (React 19, TypeScript, Vite, TanStack Router et Query, client d'API généré par hey-api). Détail : `frontend/README.md` et `docs/features/app.md`. `frontend/src/` :
  - `api/` : configuration du client généré (délais, refus), textes des refus ; `api/generated/` est généré ;
  - `state/` : flux d'état SSE, règles de l'ouverture, « en service », décomptes ;
  - `live/` : session du live (WebRTC), image figée, son, zoom ;
  - `connection/` : diagnostic des coupures, alarme, moniteur, écran gardé allumé ;
  - `device/` : identité de l'appareil, installation, notifications ;
  - `pwa/` : mise à jour du service worker, lecture d'un push (`sw.ts` est le service worker) ;
  - `network/` : signal, mot de passe, textes et gestes des réseaux ; `wifi/` : la page de configuration (seconde entrée Vite, `frontend/wifi.html`) ;
  - `components/` : les écrans et leurs pièces ; `routes/` : une route par fichier (`routeTree.gen.ts` est généré) ;
  - `test/` : les faux (API, `EventSource`, `RTCPeerConnection`…) des tests ; `styles/` : variables et styles communs ;
  - `frontend/e2e/` (hors de `src/`) : les parcours Playwright.
- `system/` : préparation du Pi, services, go2rtc, image A/B. `hardware/` : modèles 3D en code, câblage. `docs/` : documentation.
- Version SemVer définie une seule fois dans `backend/marmotte/__version__.py` (`__version__`) ; la version de l'image est celle de l'app.

## Règles d'architecture

- **Services séparés** (D82) : `marmotte-web` (app, API, SSE), `marmotte-detection`, `marmotte-notifications`, plus go2rtc pour le live. Ils partagent la base SQLite (mode WAL).
- **Mode et état** (lot 4) : seul le web écrit le mode, les réglages et les destinataires ; la détection relit la base chaque seconde et calcule le mode avec la même fonction pure (`effective_mode`, sans Django) ; ce qui change sans arrêt (niveau du micro, signes de vie) passe par un fichier de `RUN_DIR`, jamais par la base ; les délais se mesurent avec `CLOCK_BOOTTIME` et l'identifiant du démarrage, jamais avec l'heure du jour (le Pi la perd éteint). Détail : `docs/features/modes-et-etat.md`.
- **Live** (lot 5) : go2rtc n'est joignable que depuis le Pi (API sur `127.0.0.1`, seul le port WebRTC 8555 est ouvert), `marmotte-web` relaie la négociation et suit la caméra par une tâche `asyncio` (jamais d'appel à go2rtc dans un fil de vue synchrone ni dans un tour de la boucle du web) ; le noir et blanc de la nuit est fait par l'app, pas par la caméra ; GPIO 17 (filtre IR-Cut, 1,8 V) n'est jamais mis au niveau haut. Détail : `docs/features/live.md`.
- **App** (lot 6) : la logique délicate (flux d'état, live, diagnostic, alarme, écran allumé, appareil, service worker) vit dans des modules sans React (`src/state/`, `live/`, `connection/`, `device/`, `pwa/`), dépendances injectées (horloge, `fetch`, `EventSource`, `RTCPeerConnection`, `navigator`, `Storage`), testés avec `vi.useFakeTimers()` : aucun test n'attend en temps réel. Aucune requête vers internet depuis l'app (ni police, ni script, ni image, ni STUN). Le schéma OpenAPI et le client généré sont versionnés et la CI les compare. Détail : `docs/features/app.md`.
- **Nom et HTTPS** (lot 7) : nginx (80 et 443) sert l'app construite depuis `/srv/marmotte/frontend/` et relaie `/api` vers Uvicorn, qui n'écoute que sur `127.0.0.1:8000` ; nginx et le pare-feu (table nftables `inet marmotte`, qui ne touche jamais à SSH) limitent les abus, **par adresse** (jamais une limite commune à tous : un inconnu ne doit pas bloquer un parent), et la détection et les notifications ne passent pas par nginx. `marmotte-web` porte deux tâches `asyncio` de la même forme que `CameraWatcher` : `NameWatcher` (le nom suit l'adresse du Pi chez Infomaniak et relance go2rtc quand l'IPv4 du Pi change) et `CertificateWatcher` (lit le certificat que nginx sert) ; certbot renouvelle par une minuterie systemd. Détail : `docs/features/nom-et-https.md`.
- **Réseau** (lot 9) : NetworkManager garde seul les réseaux et leurs mots de passe (rien en base ni dans `DATA_DIR`) ; un mot de passe Wi-Fi n'est jamais en argument, journalisé ni renvoyé ; la décision est une fonction pure (`network/utils/decide.py`), une seule opération à la fois ; sans le profil du Wi-Fi de configuration, rien n'est changé. Sur le Pi, `NmcliControl` (`nmcli`, `iw`), essayé en partie (résultats : « Lot 9 », « Livrable »). Détail : `docs/features/reseau.md`.
- **Appairage** (lot 8) : l'API est **fermée par défaut** (`DeviceKeyAuth` sur `MarmotteApi`) ; une route publique est déclarée (`auth=None` en lecture, `auth=PublicSameOrigin()` en écriture) et ajoutée à `PUBLIC_ROUTES` (`nest/tests/test_auth.py`) ; les quatre routes `/api/setup-wifi*` sont publiques avec `SetupWifiAuth()` (seulement sur le Wi-Fi de configuration). La détection et les notifications ne passent pas par l'authentification. Détail : `docs/features/appairage.md`.
- **Matériel derrière une interface Python** avec une version réelle et une version simulée (P63) : tout se développe et se teste sur PC ; les tests du vrai matériel sont marqués `hardware`.
- **File d'envoi et filet des notifications** (P73) : chaque notification est écrite en base avec un identifiant unique avant l'envoi ; si une alerte de pleur n'est pas envoyée en ~2 s (~10 s si le service s'est figé en plein envoi), la détection l'envoie elle-même, et depuis une copie en mémoire des abonnements si la base refuse l'écriture (D99).
- **Aucun secret dans le dépôt** (clés VAPID, jeton Infomaniak, mots de passe, clés d'appareil, clé de signature) : ils sont générés ou stockés sur le Pi, ou dans les secrets de GitHub Actions.
- **Aucune dépendance sous licence non commerciale** ; du code **GPL** seulement comme programme séparé, jamais importé ni intégré.
- **Typage** : toute fonction écrite ou modifiée a ses paramètres et son retour typés (`-> None` compris), en syntaxe moderne (`list[str]`, `X | None`). pyright (mode `standard`, API dépréciées refusées) tourne dans la CI ; la règle `ANN` de ruff refuse une fonction non annotée.
- **Style** : ruff pour le back (`backend/pyproject.toml` : 120 colonnes, un import par ligne, règles `E`, `W`, `F`, `I`, `UP`, `B`, `SIM`, `C4`, `PTH`, `RUF`, `N`, `PT`, `DJ`, `LOG`, `ANN`, `TID`, `ERA`, `DTZ`, `ASYNC`, `S` ; `S101` permis dans les tests, `S603` et `S607` coupés partout), Prettier pour le front (120 colonnes). Pas de black, isort ni flake8 : ruff les remplace. Exception ponctuelle : `# pyright: ignore[<règle>]` ou `# noqa: <code>`, jamais un `ignore` ni un `noqa` nu.
- **Commentaires** : une constante de module ou un champ de dataclass se décrit par une docstring placée juste en dessous (`"""…"""`), que l'éditeur affiche au survol partout où il est utilisé ; un champ de modèle Django se décrit par son `help_text` (en anglais, affiché dans l'admin), pas par une docstring ; `#` explique le code (le pourquoi d'une ligne ou d'un choix) et décrit ce qui ne peut pas porter de docstring (entrée de dictionnaire, ligne d'une liste). **Front** : chaque usage notable de TanStack (route, `beforeLoad`, `validateSearch`, `queryOptions`, `setQueryData`, invalidation, `useMutation`) porte un commentaire `//` avec le lien de la page précise de sa documentation (`tanstack.com/…/docs/…`), et chaque API notable du navigateur (service worker, Push, Notification, `RTCPeerConnection`, Wake Lock, Web Audio, `EventSource`, `visibilitychange`) un lien MDN (`developer.mozilla.org/…`).

## Conventions

- Code, identifiants et messages de commit **en anglais** ; interface et documentation **en français**.
- Commits au format Conventional Commits : `type(module): description`, types `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci` ; module = `backend`, `frontend`, `system`, `hardware`, `docs`, `claude` (`.claude/`, `CLAUDE.md`), `deps` (Dependabot) ou un sous-module (`detection`, `notifications`…) ; facultatif pour un changement de tout le dépôt.
- Les crochets Git (`scripts/git_hooks/commit_message.py`) **pré-remplissent** `type(module): ` d'après la branche et les fichiers indexés quand le message n'a pas d'en-tête, et **refusent** un message hors format (type inconnu, description en majuscule ou avec un point final, titre de plus de 72 caractères, mention de Claude). La CI applique le même contrôle au titre des PR. Exemple : `feat(backend): add Django project with health endpoint`.
- **Aucune mention de Claude** dans les commits et les pull requests : ni ligne `Co-Authored-By`, ni « Generated with Claude Code », ni signature (`attribution` vide dans `.claude/settings.json`).
- GitHub Flow : branches courtes `type/<numéro d'issue>-<slug>` (ex. `feat/3-cry-detection`) ; une petite tâche sans issue (doc, dépendance, réglage d'outil) se fait sur `type/<slug>` (ex. `docs/fix-readme-typo`) ; pull request, fusion par **squash** (le titre de la PR devient le commit sur `main` : il suit le même format).
- Suivi des tâches dans les **issues GitHub** (D83), une par lot du plan directeur.

## Skills et règles

Les skills (`.claude/skills/`) se lancent à la demande ; les règles (`.claude/rules/`) se chargent selon les fichiers touchés.

| Skill | Pour |
|---|---|
| `commit` | un commit par changement logique, au format `type(module): description`, après confirmation |
| `pre-push` | la checklist avant de pousser une branche, sans pousser |
| `pr-create` | créer la pull request (synthèse en français, `Closes #<n>`, assignée à l'auteur, seul relecteur) et la fusionner par squash |
| `review-diff` | relire une PR, une branche ou un diff, avec un verdict |
| `ticket` | lire une issue GitHub, créer sa branche, suivre son état |
| `ticket-create` | créer les issues à partir de `docs/backlog.md`, puis synchroniser |
| `write-test` | écrire des tests au format du dépôt et les lancer |
| `write-doc` | écrire une doc de fonction (`docs/features/`) ou une procédure (`docs/runbooks/`) |

Règles : `tests.md` (tests du back), `api.md` (django-ninja), `migrations.md`.

## Garde-fous

- **Confirmation de l'auteur avant chaque commit** (une approbation = un commit) et **avant toute fusion de PR**.
- **Rien de personnel dans le dépôt public** : ni prénom, ni famille, ni date liée à la vie privée, ni domaine réel, ni identifiant de compte ; le nom de l'auteur n'apparaît que dans les licences. Écrire « l'auteur ».
- Accord explicite avant toute action publique : push, création ou modification du dépôt GitHub, issues, publications.
- Ne jamais contourner les hooks (`--no-verify`).

## Backlog

Tout bug, problème d'architecture ou remarque repéré en passant et **hors du périmètre demandé** se note dans `docs/backlog.md` au lieu d'être corrigé. Ce fichier est **local** (ignoré par Git) ; il sert à créer les issues GitHub (skill `ticket-create`).

- Une entrée par sujet, au format décrit en tête du fichier : titre, type (`bug`, `architecture`, `remarque`), statut, user story, description, critères d'acceptation, fichiers.
- Vérifier le constat avant de l'écrire (lire le code, lancer un test) et dire ce qui n'a pas été reproduit. Chercher d'abord si le sujet existe déjà : pas de doublon.
- Ne pas corriger sans demande : l'ajout au backlog ne remplace pas la décision de l'auteur.
- Relire le backlog avant de créer une PR, au début d'un travail sur un sujet proche, et à la demande : une entrée réglée passe à « Traité » avec la date et la PR ou le commit, après vérification dans le code (une issue fermée ne suffit pas). Ne jamais supprimer une entrée ; ne jamais deviner un numéro d'issue.

## Documentation

- Specs : `docs/fonctionnel/specs-fonctionnelles.md` (exigences F-xx, NF-xx), `docs/technique/choix-techniques-et-architecture.md` (architecture, raison des choix), `docs/technique/modelisation-3d.md`.
- Décisions (D*) et propositions (P*) : `docs/brainstorming/notes-brainstorming.md`, journal des décisions, **privé** (ignoré par Git, jamais publié). Pour corriger une décision, demander d'abord à l'auteur, puis ajouter une mention datée « Amendé le … » plutôt que réécrire.
- Plans : `docs/plans/` (plan directeur en 15 lots, un plan détaillé par lot). Résultats des tests sur le vrai matériel et pièges connus (go2rtc, micro, filtre IR-Cut) : `docs/plans/resultats-tests-prealables.md`.

## Pièges connus

- Une variable lue par les réglages pendant les tests se fixe dans `env` de pytest-env (`backend/pyproject.toml`), pas dans un `conftest.py` : pytest-django charge les réglages avant les `conftest.py`.
- Mac Intel : `ai-edge-litert` n'a pas de wheel pour lui (marqueur dans `backend/pyproject.toml`), donc ni la vraie détection ni les tests `model` et `bench` n'y tournent ; `YamnetClassifier` importe LiteRT à sa création, pas en tête de fichier, pour que le reste se charge. Sur tout Mac, le web demande `MARMOTTE_SIMULATION=true` (l'horloge réelle du démarrage lit `/proc` et `CLOCK_BOOTTIME`, propres à Linux) ; un test qui la lit porte `@needs_linux` (`marmotte/base/tests/linux_only.py`), et pyright vérifie le code comme sous Linux (`pythonPlatform`).
- uv ne charge pas le `.env` tout seul : c'est `load_env()` (`marmotte/settings/__init__.py`) qui le fait, appelé par `settings/base.py` et par `prepare_environment()`. Tout programme Marmotte (`manage.py`, `asgi.py`, futurs services) appelle `prepare_environment()` avant Django : elle charge le `.env` puis choisit `marmotte.settings.prod` si aucun mode n'est donné.
- Commiter une partie de l'index avec `git commit -- <fichiers à commiter>` échoue au crochet pyright, qui vérifie tout l'arbre, fichiers non commités compris : mettre le reste de côté avec `git stash push -- <le reste>`, commiter, puis restaurer avec `git checkout stash@{0} -- <le reste>` et `git stash drop` (`git stash pop --index` échoue).
- Un serveur lancé en arrière-plan pour un essai : `curl --max-time`, et un port libre (le 8000 peut être pris par un autre programme, `curl` attend alors sans fin).
- Un seul processus Uvicorn (`--workers 1`, la valeur par défaut) : la boucle du web et l'état du flux SSE vivent dans le processus (une seconde instance sert l'API sans la boucle, verrou `RUN_DIR/web.lock`). Une connexion SSE ne finit jamais seule : sans `--timeout-graceful-shutdown 3` (posé par `just web`), l'arrêt et le rechargement attendent le téléphone.
- Un routeur django-ninja dont la vue a le chemin `""` reçoit son préfixe dans l'`api_urls.py` du module et se monte sous `""` dans `api.py` : un préfixe donné dans `api.py` fait générer une barre oblique finale par ninja, et `/api/…` répond 301.
- Un réglage ajouté à `backend/.env` n'est lu qu'au démarrage de chaque service : relancer le web (le `--reload` de `just web` surveille le code, pas `.env`), la détection et les notifications (un `MARMOTTE_SIMULATION` non lu se voit sur le PC : `simulate reboot` ne change rien, et le web journalise une erreur `IR-cut filter could not be set`, `pinctrl` n'existant pas sur le PC).
- pytest-xdist : jamais `--dist loadfile` ni `loadscope`, qui mêlent les tests qui vident la base (`transaction=True`) aux autres, et font échouer ceux qui lisent les lignes créées par les migrations ; deux `pytest` lancés en même temps sans xdist se partagent le même fichier de base et se gênent.
- Un test qui simule une migration en attente utilise `unapply_leaf_migration(app_label)` (`marmotte/base/tests/migration_leaf.py`), jamais un nom de migration écrit à la main : il casserait à la prochaine migration du module.
- go2rtc 1.9.15 retire de ses réponses toute adresse `172.16.0.0/12` (il la prend pour une adresse de Docker) : le partage de connexion d'un iPhone donne du `172.20.10.x`, donc le relais du live ajoute lui-même les candidats de cette adresse (`marmotte/live/utils/candidates.py`).
- go2rtc n'ouvre ses sockets que sur les adresses présentes à son démarrage : le web le relance (`POST /api/exit?code=0`, systemd le remet en route) quand l'IPv4 du Pi change (go2rtc n'a d'UDP qu'en IPv4, son TCP écoute partout), et `/api/exit` doit rester dans `api.allow_paths` de ses deux configurations.
- Câble direct entre le PC et le Pi, sans box : SSH par `marmotte-dev.local` marche tout de suite, mais la session tombe au bout de quelques minutes (cause probable : NetworkManager du Pi, sans adresse à recevoir, lâche le lien) ; rebrancher le câble, ou faire distribuer une adresse par le PC (`docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`).
- nginx : un `add_header` dans une `location` efface tous ceux du niveau au-dessus ; ceux de `system/nginx/nginx.conf` sont au niveau du serveur, et une `location` qui pose une limite doit reposer toutes ses `limit_req`. La CI a nginx 1.24, le Pi 1.26 : seulement des directives que les deux connaissent. Les tests de nginx (`naming/tests/test_nginx.py`) sont sautés sur un Mac ou sans nginx, jamais dans la CI (`CI` défini) : les lancer sur le Pi.
- nft résout l'utilisateur `go2rtc` de `system/nftables/nftables.conf` en lisant le fichier, et refuse tout le fichier s'il n'existe pas : la CI le crée avant `nft -c`, `prepare-pi.sh` à l'étape 3, avant le pare-feu (étape 11).
- Le jeton d'Infomaniak (`dns_infomaniak_token = <jeton>`) s'écrit nu : ni guillemets ni commentaire sur la ligne, sinon l'API répond 401.
- Ne jamais poster deux fois la même offre WebRTC à go2rtc : la session sans réponse prend l'adresse du navigateur et le live meurt vers 30 s ; une nouvelle tentative est une `RTCPeerConnection` neuve côté client (le relais envoie chaque offre une fois).
- go2rtc lance une source `ffmpeg:` comme `exec:ffmpeg` : `ffmpeg` doit figurer dans `exec.allow_paths` (comparé au premier mot de la commande), sinon `PUT /api/preload` répond 500.
- `manage.py shell -c` écrit « N objects imported automatically » sur la sortie standard : `-v 0` quand un script lit sa sortie (la recette `just go2rtc` le fait).
- Une migration ajoutée sur la branche : `cd backend && uv run python manage.py migrate` sur la base de développement avant d'essayer le web, sinon `/api/state` répond 500.
- Un changement de l'API du back (une route, un champ, un code de refus) ou de sa version (`__version__.py`) change `frontend/openapi.json` : lancer `just api` et commiter `openapi.json` et `src/api/generated/` avec le changement ; la CI échoue sinon (« Le schéma de l'API est à jour », « Le client de l'API est à jour »).
- `src/routeTree.gen.ts` et `src/api/generated/` sont générés et versionnés : jamais retouchés à la main, exclus d'ESLint et de Prettier ; `npm run dev` ou `npm run build` réécrit l'arbre des routes (la CI le compare).
- `just deploy` construit l'app sur le PC : Node doit être dans le shell (`nvm use` dans `frontend/`) ; sans Node, la recette s'arrête à `npm ci` ; une autre version que celle de `.nvmrc` n'est qu'un avertissement, mais n'est pas celle de la CI. Le Pi n'a pas besoin de Node.
- Brave a besoin de « Utiliser les services Google pour la messagerie Push » (`brave://settings/privacy`) pour le Web Push ; sans lui, l'abonnement échoue (entrée 26 du backlog).
- Aucune mutation de l'app n'écrit l'état du babyphone dans le cache de TanStack Query (ni mise à jour optimiste, ni nouvelle lecture HTTP de l'état) : seul le flux SSE et la lecture de l'ouverture l'écrivent, et l'alarme lit « l'état à la dernière nouvelle » dans ce cache.
- Playwright (`npm run e2e`) lance lui-même `npm run preview` sur le port 4173 et ne réutilise jamais un serveur déjà lancé : un port occupé arrête le run ; WebKit demande ses bibliothèques système (`sudo npx playwright install-deps webkit`, une fois).
- Playwright : `boundingBox()` ne réessaie pas, contrairement aux `expect`, et rend `null` si l'élément est redessiné pendant la mesure : attendre d'abord l'écran final (« Appareils » redessine sa liste quand `GET /api/nest` répond).
- Le Wi-Fi du Pi en 2,4 GHz (connecté ou en recherche) fige la caméra : essayer le live en 5 GHz, ou par le câble avec internet (lot 9 déployé et `marmotte-setup` créé, le web lâche alors le Wi-Fi ; une radio coupée par `sudo nmcli radio wifi off`, le web ne peut pas la rallumer) ; entrée 39 du backlog.
- `certbot renew` lancé hors d'un terminal attend au hasard jusqu'à 8 min avant d'agir : `--no-random-sleep-on-renew` pour s'en passer.
- Un service lancé par SSH avec `cd … && setsid nohup … &` laisse un sous-shell tenir la session : `setsid nohup sh -c 'cd … && exec …' >> log 2>&1 < /dev/null &`.
- Un `curl` sur l'API demande le cookie d'un appareil appairé, et `-H 'Sec-Fetch-Site: same-origin'` pour une écriture (sinon 401 puis 403) : `docs/features/appairage.md`, « Appeler l'API à la main ».
- Un `Phone` créé à la main sans personne casse `GET /api/phones` : en test et en essai, utiliser `make_phone` (`notifications/tests/factories.py`), avec `endpoint=` explicite dans un `shell` (son compteur repart à 1 à chaque processus : doublon refusé).

- Sur le Pi, les trois programmes tournent en services : `systemctl stop marmotte-<nom>` (sans `sudo`) avant d'en lancer un à la main ; un `pkill` ne suffit pas, le service repart.
- `nmcli connection edit` garde les lignes tapées, mot de passe compris, dans `$XDG_CACHE_HOME/nmcli-history` : viser un dossier privé de `RUN_DIR`, effacé aussitôt.
- `nmcli connection edit` rend 0 même sans rien enregistrer : chercher « Error: » dans sa sortie, qui répète le mot de passe (jamais journalisée).
- `dnsmasq` du Wi-Fi de configuration : `address=/#/10.42.0.1` ne détourne que l'IPv4 ; sans `local=/#/` et `no-resolv`, les demandes `AAAA` et `HTTPS` partent vers internet.
- NetworkManager compte les octets d'un mot de passe Wi-Fi, pas ses caractères (63 « é » sont refusés).

## Faire évoluer ce fichier

Chaque piège rencontré devient une ligne ici, courte et précise.
