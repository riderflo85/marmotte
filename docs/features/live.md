# Fonction : le live (image, son, état de la caméra et Jour / Nuit)

Dernière vérification : 2026-12-07 · 1807bfd ; parties de l'appairage : 2026-12-24 · b5a7d2c ; parties du lot 10 : 2026-12-29 · 9ef174f

## Résumé

Le live montre et fait entendre le bébé sur le réseau local, avec un délai sous 1 seconde (F-28 : 0,34 s mesuré sur le Pi au livrable du lot). Sur le Pi, go2rtc diffuse en WebRTC l'image de `rpicam-vid` (H.264 compressé par la puce, sans recompression) et le son du micro partagé (Opus mono, canal gauche seul). `marmotte-web` ne relaie que la négociation (`POST /api/live/offer`), sait à tout moment si la caméra marche (`CameraStatus`) et commande le filtre infrarouge (Jour / Nuit). Quand la caméra ne donne pas d'image, le live s'ouvre avec le son seul. Tout se développe aussi sur le PC, avec un vrai go2rtc et une fausse caméra.

## Contexte

Les parents doivent voir et entendre le bébé tout de suite, au cadrage de la mise en place comme après une alerte (F-27, F-28). Le web doit aussi savoir si la caméra marche : le démarrage l'attend (D100) et l'app avertit d'une caméra en panne (F-60). Les décisions viennent de la conception du lot 5 : D59 à D61 (go2rtc, caméra permanente ou à la demande), D109 (Jour / Nuit à la main, bascule automatique en V2), D110 (le noir et blanc est fait par l'app, pas par la caméra), D111 (caméra en panne et micro qui marche : son seul). Le détail de la conception est dans `docs/plans/2026-12-02-lot-5-live-design.md`.

Ce que le lot 5 ne fait pas : l'écran du live de l'app, le zoom, la reconnexion automatique et l'interrupteur Jour / Nuit de l'app (lot 6), le nom et le HTTPS durable (lot 7), la protection du relais par la clé d'appareil (lot 8, faite depuis : `docs/features/appairage.md`), la relance de go2rtc ou de `rpicam-vid` en panne et la notification de la panne (lot 10), les services systemd de Marmotte (faits au lot 9) et l'image (lot 11). *Amendé le 2026-12-29 (lot 10)* : la relance et la notification sont faites (« La relance de go2rtc », `docs/features/surveillance.md`). Une panne du live (go2rtc, caméra, relais) ne touche jamais la détection ni les alertes (P34, D23).

Le relais n'envoie chaque offre à go2rtc qu'une seule fois et la nouvelle tentative est l'affaire du client : décision de l'auteur du 2026-12-04, après un essai en navigateur, qui amende le design du lot 5 par une mention datée (voir « Le relais »).

*Amendé le 2026-12-10 (construction du lot 6)* : l'écran du live de l'app, le zoom au doigt (de 1x à 4x), la reconnexion automatique et l'interrupteur Jour / Nuit existent (`docs/features/app.md`). L'app applique les règles du client de cette fiche : une `RTCPeerConnection` et une offre neuves à chaque essai, jamais la même offre deux fois ; `video` lu avant `setRemoteDescription` ; un seul nouvel essai après une première réponse sans vidéo ; les seules pistes son quand la réponse finale dit `video: false` ; `iceServers: []`, collecte ICE plafonnée à 2 s, `playsinline`, `grayscale(1)` la nuit. Elle y ajoute ses propres règles de reconnexion (image figée après 3 s, essai sans aucune donnée au bout de 10 s, un essai toutes les 5 s) et la fermeture du live quand l'écran est quitté ou l'app cachée.

## Architecture

```mermaid
flowchart TD
    subgraph Pi["Raspberry Pi"]
        CAM["Caméra"] --> RPI["rpicam-vid<br/>H.264 matériel"]
        MIC["Micro"] --> DS["ALSA dsnoop"]
        DS --> FF["ffmpeg vers Opus"]
        DS --> DET["marmotte-detection"]
        subgraph GO["go2rtc, service systemd"]
            STREAM["Flux baby"]
        end
        subgraph WEB["marmotte-web"]
            RELAY["Relais<br/>POST /api/live/offer"]
            WATCH["CameraWatcher<br/>tâche asyncio"]
            LOOP["Boucle du web"]
        end
        RPI --> STREAM
        FF --> STREAM
        RELAY -- "offre, une seule fois" --> STREAM
        WATCH -- "état du flux, préchargement" --> STREAM
        LOOP -- "pinctrl" --> GPIO["GPIO 17<br/>filtre IR-Cut"]
    end
    PH["Téléphone"] -- "offre SDP" --> RELAY
    STREAM -- "WebRTC, port 8555" --> PH
    WEB -- "SSE : état, Jour / Nuit" --> PH
```

*L'image et le son vont directement de go2rtc au téléphone ; le web ne voit que la négociation, surveille le flux et pose le filtre.*

Le code est réparti ainsi :

- `marmotte/live/` (module Django) : `utils/go2rtc.py` (client asynchrone de l'API de go2rtc, sans Django), `utils/camera_watch.py` (`CameraWatcher`), `utils/candidates.py` (l'adresse que go2rtc retire, lot 7), `utils/ircut.py` (le filtre, réel et simulé), `utils/relay.py` et `views/offer.py` (le relais), `views/live_test.py` et `live_test/index.html` (la page d'essai), `fake_camera.py` (la fausse caméra du PC, sans Django).
- `marmotte/status/` (lot 4, retouché) : `runtime.py` (`WebRuntime` porte le client de go2rtc, le `CameraWatcher` et le filtre), `utils/web_loop.py` (la boucle pose le filtre), `utils/loop_task.py` (lance et arrête la surveillance avec la boucle), `utils/probes.py` (le `CameraProbe` est le `CameraWatcher`).
- `marmotte/common/enums.py` : `CameraStatus`, `DayNight`, `RefusalCode.LIVE_UNAVAILABLE` ; `marmotte/common/watch_task.py` (la tâche qui fait tourner le `CameraWatcher`, déplacée là au lot 7 : elle sert aussi les surveillants du nom et du certificat) et `common/local_address.py` (l'adresse du Pi) ; `marmotte/preferences/` : le champ `day_night`.
- `system/` : `prepare-pi.sh`, `go2rtc/go2rtc.yaml` (Pi), `go2rtc/go2rtc.dev.yaml` (PC), `go2rtc/go2rtc.service`, `alsa/asound.conf` ; `justfile` : les recettes `go2rtc` et `prepare-pi`.

## Flux / Comportement

### go2rtc et sa configuration

go2rtc 1.9.15 (la version de l'essai d'endurance du lot 0), binaire officiel vérifié par son empreinte SHA-256 (celle que GitHub donne pour le fichier de la version, écrite dans le script et dans la recette). La configuration du Pi est `system/go2rtc/go2rtc.yaml`, copiée par le script dans `/var/lib/go2rtc/go2rtc.yaml`.

| Clé | Valeur | Pourquoi |
|---|---|---|
| `app.modules` | `[api, exec, ffmpeg, rtsp, webrtc]` | Ni interface web, ni `srtp` (qui prendrait le port 8443 du HTTPS du web), ni les autres protocoles. *Amendé le 2026-12-20 (lot 7)* : le 8443 n'est plus celui du web (nginx sert sur 443), mais `srtp` reste retiré : un port ouvert inutile de moins |
| `api.listen`, `api.allow_paths` | `127.0.0.1:1984`, `[/api/webrtc, /api/streams, /api/preload, /api/exit]` | L'API n'est joignable que depuis le Pi ; `/api/config` répond 404 (vérifié sur le Pi). `/api/exit` (lot 7) : le web relance go2rtc quand l'IPv4 du Pi change (voir « Après un changement de réseau ») |
| `rtsp.listen` | `127.0.0.1:8554` | Nécessaire : la source `ffmpeg:` du son y publie sa piste ; fermé au réseau |
| `webrtc.listen` | `:8555` | Le seul port de go2rtc ouvert au réseau local (TCP et UDP) ; depuis le lot 7, le pare-feu du Pi ne laisse entrer que les adresses privées (`docs/features/nom-et-https.md`) |
| `webrtc.ice_servers` | `[]` | Aucun STUN (par défaut go2rtc contacte ceux de Cloudflare et de Google) : rien ne sort du réseau local, et la réponse n'attend pas. Aucun trafic STUN vu |
| `exec.allow_paths` | `[rpicam-vid, ffmpeg]` | Comparé au premier mot de la commande, tel qu'écrit (pas un chemin). go2rtc lance une source `ffmpeg:` par `exec:ffmpeg`, donc `ffmpeg` doit y être ; sur le PC : `[uv, ffmpeg]` |
| `ffmpeg.alsa` | `-f alsa -i {input}` | Gabarit nommé (piège du lot 0) |
| `streams.baby` | une source vidéo, une source son | Un seul flux pour l'image et le son |
| `preload.baby` | `""` | La caméra tourne en permanence (D61) |

La source vidéo est `exec:rpicam-vid -t 0 -n --inline --flush --codec h264 --width 1920 --height 1080 --framerate 25 --bitrate 3000000 --profile baseline --intra 50 -o -#killsignal=2#killtimeout=1` : celle du lot 0, plus `--flush` (chaque image sort dès qu'elle est prête). `#killsignal=2` fait envoyer SIGINT à `rpicam-vid` (sortie propre) ; `#killtimeout=1` est en **secondes** : SIGKILL après 1 s, pour libérer vite la caméra quand le dernier téléphone part. La source son est `ffmpeg:micro#input=alsa#audio=opus#raw=-af pan=mono|c0=c0` : le micro (INMP441, L/R à GND) n'émet que sur son canal gauche, lu en stéréo par ALSA ; `pan=mono|c0=c0` garde ce canal, alors qu'une lecture en mono ferait la moyenne avec le canal muet et perdrait 6 dB (c'est ce qui faisait perdre 6 dB au lot 0 ; au livrable, le son était clair, mais son niveau n'a pas été mesuré).

go2rtc **réécrit son fichier de configuration** quand le préchargement change par l'API : le fichier vit dans un dossier où l'utilisateur `go2rtc` peut écrire, et le script le remet comme dans le dépôt à chaque passage. Le préchargement du fichier est appliqué environ 1 s après le démarrage de go2rtc.

### Ce que le web demande à go2rtc

Un client asynchrone (`Go2rtcClient`, `httpx`) à l'adresse `MARMOTTE_GO2RTC_URL`, sans passer par un proxy d'environnement (`trust_env=False` : l'offre contient les adresses du réseau de la maison).

| Appel | Pour | À savoir |
|---|---|---|
| `POST /api/webrtc?src=baby`, `{"type": "offer", "sdp": …}` | Le relais | La réponse contient déjà tous les candidats (pas d'échange au fil de l'eau) ; délai `LIVE_OFFER_TIMEOUT_S` |
| `GET /api/streams?src=baby` | La surveillance | **Jamais** avec `video` ou `audio` dans l'adresse : go2rtc ajouterait un spectateur et allumerait la caméra. Flux inconnu : 404 sans corps |
| `GET`, `PUT`, `DELETE /api/preload?src=baby` | Caméra permanente ou à la demande | `DELETE` sans préchargement : 500 ; `PUT` met à la fois l'image et le son |
| `POST /api/exit?code=0` | `NameWatcher`, quand l'IPv4 du Pi change (lot 7) ; `CameraWatcher`, pour une caméra figée (lot 10) ; le retrait d'un appareil | go2rtc sort sans répondre : une connexion coupée est le résultat normal (`Go2rtcApi.restart` ne la lève pas), et systemd le relance (`Restart=always`, `RestartSec=2`) ; un refus HTTP, lui, sort |

Dans `/api/streams`, les sources se reconnaissent à leurs `medias` (la vidéo : `"video, recvonly, H264"`), pas à leur adresse, car le son passe aussi par un `exec:`. Une source qui tourne porte `source`, `medias` et `bytes_recv` ; une source arrêtée seulement `url`. Une caméra qui se fige laisse `bytes_recv` immobile ; une source relancée repart d'un compteur plus bas. Le préchargement est un consommateur dont `format_name` vaut `preload` ; un spectateur du navigateur est un consommateur `webrtc/json` **dont la connexion est établie** : go2rtc écrit alors son `remote_addr` (l'adresse du téléphone, `… host` ou `… prflx`) et un `protocol` en `http+udp` ou `http+tcp`. Une session jamais connectée (la première tentative que la page abandonne, ou un client qui a disparu avant d'appliquer la réponse) est listée dès que go2rtc répond à l'offre, **sans `remote_addr`** et en `http` seulement, jusqu'à l'expiration de son ICE (environ 30 s) : elle n'est pas un spectateur (`parse_stream` ne compte que les consommateurs qui ont un `remote_addr`, préchargement exclu). Vérifié sur go2rtc 1.9.15 (captures `streams_viewer.json` et `streams_unconnected.json`). `consumers` (et toute liste jamais remplie) peut être `null` en JSON : le client le lit comme une liste vide. Un appel qui échoue donne `Go2rtcUnavailable` (injoignable, trop lent, réponse illisible) ou `Go2rtcRefused` (statut HTTP d'erreur) : aucune erreur de `httpx` ne sort du client, et aucun appel ne se fait dans le fil des vues synchrones ni dans un tour de la boucle du web.

### La caméra : états et règles

`CameraStatus` (`ok`, `failed`, `unknown`, `standby`) est l'état réel de la caméra, lu par la boucle du web, par `GET /api/state` et par le flux SSE (`camera.status`). `ComponentStatus` reste pour le réseau.

| Valeur | Sens |
|---|---|
| `ok` | Des images arrivent : les octets de la source vidéo ont changé dans les 5 dernières secondes (`CAMERA_STALE_S`) |
| `failed` | Une caméra qui devrait tourner n'envoie rien depuis `CAMERA_STALE_S`, une fois la grâce passée ; ou, à la demande, une ouverture du live n'a donné aucune image |
| `unknown` | Pas encore de preuve : la grâce de `CAMERA_GRACE_S` (15 s) n'est pas finie ; ou instance du web sans le verrou de la boucle |
| `standby` | Caméra à la demande sans image récente, tant qu'aucune ouverture n'a échoué : personne ne regarde, ou un spectateur vient d'arriver et la première image n'est pas là (les premières secondes d'une ouverture). Une veille n'est pas une panne |

```mermaid
stateDiagram-v2
    [*] --> unknown : web lancé
    unknown --> ok : une image arrive
    unknown --> failed : grâce finie, pas d'image
    ok --> failed : permanente, plus d'image depuis 5 s
    failed --> ok : une image arrive
    ok --> standby : à la demande, plus de spectateur, plus d'image
    standby --> ok : un spectateur et des images
    standby --> failed : un spectateur depuis 5 s sans image
```

*Les transitions de l'état de la caméra. `standby` n'existe qu'en caméra à la demande ; `ok` redevient `unknown` pendant la grâce quand une image manque, et toute instance sans le verrou revient à `unknown`.*

Règles du tour (`CameraWatcher`, code et docstrings dans `live/utils/camera_watch.py`) :

- **Une image** : les octets du producteur vidéo qui tourne ont changé depuis le tour d'avant (un compteur plus bas aussi : la source a été relancée). Un tour sans réponse de go2rtc garde le dernier compteur, pour qu'un compteur figé ne passe pas pour une image neuve. Le premier compte lu n'est pas une image : après un redémarrage du web, il peut être celui d'une image figée.
- **Permanente** : `ok` avec une image récente, `unknown` pendant la grâce, `failed` après. La grâce part du premier tour du web (go2rtc et la caméra démarrent après lui) et **repart quand le réglage passe de « à la demande » à « permanente »** : sans cela, une caméra en veille depuis des heures s'afficherait en panne quelques secondes.
- **À la demande, avec un spectateur** (une connexion établie, voir plus haut) : `ok` avec une image récente ; `failed` si une ouverture a échoué ; sinon `standby` (les premières secondes d'une ouverture). **Sans spectateur** : `failed` si une ouverture a échoué, `ok` tant que la source envoie encore des images, sinon `standby`.
- **Une ouverture qui échoue** n'est notée que par cette règle : un spectateur présent depuis `CAMERA_STALE_S` sans image récente (par exemple une caméra qui se fige sous les yeux d'un parent). Le relais n'en note aucune. L'échec **reste après la fermeture du live**, jusqu'à la prochaine image. Un spectateur qui part avant `CAMERA_STALE_S` ne prouve rien, et une réouverture rapide en caméra à la demande, quand la caméra n'est pas encore libérée, n'est jamais une panne.
- **go2rtc injoignable, ou sans le flux `baby`** : l'état lu au dernier tour qui a pu l'interroger, `ok` ou `standby`, est **gardé pendant `CAMERA_STALE_S` (5 s) au plus** après ce tour : une relance de go2rtc (`systemctl restart go2rtc`, un second `just prepare-pi`) ne montre pas un `failed` de quelques secondes à une caméra en veille. Ensuite, « aucune image ce tour » : `ok` tant que la dernière image a moins de 5 s, puis `unknown` pendant la grâce, puis `failed`. `standby` n'est gardé que tant que le réglage est « à la demande » ; un go2rtc jamais lu (le web vient de démarrer) n'est jamais `standby`.
- **Seule la source vidéo compte** : le son du live suit le micro, déjà surveillé par la détection.

Un `CameraWatcher.video_stuck()` dit qu'une piste vidéo est coincée : la source vidéo tourne encore chez go2rtc alors que la caméra est `failed` (voir « Le relais »).

### Le préchargement et sa relance

go2rtc ne réessaie jamais une caméra qui a échoué quand le préchargement a été posé : sans aide, une caméra lente au démarrage resterait éteinte. Chaque tour du `CameraWatcher`, quand go2rtc répond, corrige le préchargement :

| Situation | Action | Journal |
|---|---|---|
| Permanente, pas de préchargement depuis `PRELOAD_GRACE_S` (5 s), ou tout de suite au passage en permanente | `PUT` | `Camera preload on` |
| À la demande, préchargement présent | `DELETE` (seulement s'il existe : sinon go2rtc répond 500) | `Camera preload off` |
| Permanente, `failed` depuis `PRELOAD_RETRY_S` (30 s), pas de relance depuis autant, préchargement présent depuis 5 s | `DELETE` puis `PUT` | `Camera preload restarted` |

Un changement de réglage est suivi au tour suivant. Le délai de 5 s laisse go2rtc poser son propre préchargement, environ 1 s après son démarrage : un second `PUT` arrêterait la caméra qu'il vient de lancer.

### La relance de go2rtc (lot 10)

Quand la caméra est `failed` depuis 10 s avec un spectateur, ou que go2rtc ne répond plus, le web relance go2rtc (son API, sinon `systemctl restart go2rtc`), puis espace les relances. Remettre le préchargement ne suffit pas tant qu'un parent regarde. Règles, délais et limites : `docs/features/surveillance.md`. La caméra donne aussi `last_image_age_s` à l'état.

```mermaid
flowchart LR
    A["failed depuis 10 s<br/>avec un spectateur"] --> B{"go2rtc répond ?"}
    B -- oui --> C["POST /api/exit"]
    B -- non --> D["systemctl restart go2rtc"]
```

*La relance, qu'un go2rtc arrêté à la main subit aussi.*

### Après un changement de réseau (lot 7)

Un Pi qui passe de la box d'une maison au partage de connexion d'un téléphone change d'adresse. go2rtc n'ouvre ses sockets UDP qu'à son démarrage, sur les adresses d'alors : sans relance, il proposerait aux téléphones l'ancienne (entrée 22 du backlog, lue dans le code de la 1.9.15). Deux choses y répondent :

- **La relance** : `NameWatcher` appelle `Go2rtcApi.restart()` quand le réseau qu'il confirme (une adresse lue deux fois de suite) a une IPv4 différente du précédent, sauf au tout premier tour. Un changement d'IPv6 seul (adresse qui tourne, préfixe nouveau) ne relance rien : go2rtc n'a d'UDP qu'en IPv4 et son TCP écoute partout (vérifié sur le Pi le 2026-12-22 avec une IPv6 ajoutée à la main ; le live d'un invité après un vrai changement d'IPv6 seul n'a pas été rejoué). Un live ouvert au moment d'un vrai changement est coupé, et l'app le rouvre seule (`LIVE_RETRY_MS`, 5 s). Quand la relance échoue, le journal le dit (`go2rtc could not be restarted for the new network`) et le nom est tout de même corrigé.
- **L'adresse retirée** : voir « Le relais », l'adresse en `172.16.0.0/12`.

Le détail du nom, du délai total et de ce que l'alarme de 2 minutes en fait : `docs/features/nom-et-https.md`.

### La tâche de surveillance

Une tâche `asyncio` du web fait tourner `CameraWatcher.tick()` toutes les `CAMERA_POLL_S` (1 s). Elle démarre et s'arrête avec la boucle du web (`LifespanApp`, définie dans `marmotte/base/utils/lifespan.py` et branchée dans `marmotte/asgi.py`) et **suit son verrou** (`RUN_DIR/web.lock`) : seule l'instance qui le tient interroge go2rtc ; une seconde instance sert l'API sans surveiller, sa caméra reste `unknown` (le watcher oublie tout). `CameraProbe.status()` lit l'état gardé, sans appel réseau. Une erreur de tour (la base, surtout) est journalisée, au plus une fois par minute, et la tâche continue ; à l'arrêt, elle attend le tour en cours, puis ferme la connexion vers go2rtc.

Effets sur le lot 4 (détail dans `docs/features/modes-et-etat.md`) : au démarrage du babyphone, `standby` compte comme prête ; la panne acceptée par un parent n'est acceptable que si la caméra est `failed`, et n'est effacée que quand la caméra repasse `ok`.

### Jour / Nuit

- **Le réglage** `Preferences.day_night` (`DayNight` : `day` par défaut, `night`), changé par `PATCH /api/preferences` comme les autres (valeur inconnue : 422). Il est gardé après un redémarrage. Une énumération plutôt qu'un booléen : la V2 y ajoutera `auto` (D109).
- **Le filtre IR-Cut** (`IrCutFilter.apply(day_night)`) : `PinctrlIrCutFilter` lance une des deux seules commandes permises, **`pinctrl set 17 op dl`** (nuit : la ligne est une sortie au niveau bas, le filtre sort) ou **`pinctrl set 17 ip pn`** (jour : la ligne est relâchée en entrée sans tirage, la caméra la remonte elle-même et le filtre entre). La ligne du filtre est en 1,8 V : **GPIO 17 n'est jamais mis au niveau haut** (`op dh` enverrait 3,3 V et l'abîmerait). `pinctrl` a `PINCTRL_TIMEOUT_S` (2 s) pour répondre. Sur le PC (`MARMOTTE_SIMULATION=true`), `SimulatedIrCutFilter` garde la position en mémoire et l'écrit au journal.
- **Qui l'applique** : l'étape 5 de chaque tour de la boucle du web (toutes les 0,5 s) compare le réglage à la position appliquée en mémoire (`WebRuntime.applied_day_night`) et n'appelle le filtre qu'en cas d'écart. Au démarrage du web la position est inconnue : le premier tour applique le réglage. Un échec est journalisé (au plus une fois par minute), la position reste inconnue et le tour suivant réessaie, sans reculer. La broche garde sa position quand le web s'arrête.
- **Au démarrage du Pi** : la ligne `gpio=17=ip,pn` de `/boot/firmware/config.txt` met le filtre en position jour jusqu'au premier tour du web.
- **Sur le Pi** (vérifié le 2026-12-04) : `pinctrl get 17` affiche la nuit `17: op -- pn | lo // GPIO17 = output` (la colonne de commande indique `--`, pas `dl`) et le jour `17: ip    pn | hi // GPIO17 = input` (la caméra remonte la ligne).
- **Le noir et blanc** est fait par l'écran, pas par la caméra (D110) : `StateOut.camera.day_night` porte le réglage, et l'écran du live applique `filter: grayscale(1)` à la vidéo la nuit. Le flux n'est jamais touché : le passage est immédiat et ne coupe pas le live. La nuit, le flux brut est rose ou violet : il n'est gris que dans nos écrans.

### Le relais

`POST /api/live/offer` est une vue asynchrone, ouverte dans tous les modes, réservée aux appareils appairés (401 sinon) ; retirer un appareil relance go2rtc pour couper son live (`docs/features/appairage.md`). Corps `{"sdp": "<offre>"}` (non vide, sinon 422) ; réponse 200 `{"sdp": "<réponse>", "video": true | false}` ; 503 `live_unavailable` quand go2rtc ne répond pas, répond par une erreur ou répond après `LIVE_OFFER_TIMEOUT_S` (20 s : en caméra à la demande, go2rtc ne répond qu'une fois les sources lancées, ce qui prend quelques secondes). Le relais ne voit que les deux SDP : ensuite le téléphone et go2rtc se parlent directement.

```mermaid
sequenceDiagram
    participant P as Téléphone
    participant W as marmotte-web
    participant G as go2rtc
    P->>P: nouvelle RTCPeerConnection, offre complète
    P->>W: POST /api/live/offer
    W->>G: POST /api/webrtc?src=baby, une seule fois
    G-->>W: réponse SDP
    W->>W: vidéo dans la réponse ? piste coincée ?
    W-->>P: 200, sdp et video
    alt video vrai
        P->>G: WebRTC direct, port 8555
    else video faux, premier essai
        P->>P: ferme la connexion, attend 1,5 s
        P->>W: nouvelle offre, nouvelle connexion
    else video faux, deuxième essai
        P->>G: WebRTC direct, son seul, message
    end
```

*Chaque offre part une seule fois chez go2rtc ; la nouvelle tentative est celle du client, avec une connexion neuve.*

- **`video`** est faux quand la réponse n'apporte pas de vidéo : pas de section `m=video` avec un port non nul et une direction où go2rtc envoie (`sendonly` ou `sendrecv`, celle de la section ou, à défaut, celle de la session). Caméra en panne à la demande, go2rtc répond 200 avec la section vidéo en `a=inactive` et le son en `sendonly` (D111 : il ne refuse que si aucune piste ne répond).
- **L'adresse que go2rtc retire** (lot 7) : go2rtc 1.9.15 enlève de ses réponses toute adresse `172.16.0.0/12`, qu'il prend pour une adresse de Docker (issue AlexxIT/go2rtc#1859, sans réglage pour l'éviter, 1.10.0 comprise). Or le partage de connexion d'un iPhone donne des adresses en `172.20.10.x` : sans correction, le téléphone ne saurait jamais où est le Pi. Le relais lit l'adresse IPv4 du Pi (`read_ipv4`) et, si elle est dans `172.16.0.0/12` et que la réponse ne l'annonce pas, ajoute à la fin de la première section `m=` deux lignes `a=candidate`, en UDP puis en TCP passif, sur le port 8555 (`with_dropped_candidate`, `live/utils/candidates.py`). Pour toute autre adresse, la réponse passe telle quelle.
- **Une piste coincée** : quand la caméra tombe alors que go2rtc fait tourner encore sa source vidéo (caméra permanente, ou un autre spectateur présent), go2rtc garde le producteur mort dans sa boucle de reconnexion et répond quand même par une piste vidéo `sendonly` qui ne portera jamais d'image. Le relais interroge `CameraWatcher.video_stuck()` (source vidéo qui tourne et caméra `failed`) et répond alors `video: false`, avec la réponse de go2rtc telle quelle ; le journal dit `Live opened (video: no, the camera's track is stuck)`.
- **Pourquoi une seule fois** (décision de l'auteur du 2026-12-04, vérifiée avec les journaux de go2rtc et de pion dans Firefox) : poster deux fois la même offre fait tenir à go2rtc 1.9.15 deux sessions WebRTC avec les mêmes identifiants ICE du navigateur sur le même port UDP (8555). La session que personne ne répond résout le candidat mDNS du navigateur et prend son adresse dans la table de pion/ice (le dernier arrivé l'emporte) : les vérifications de consentement du navigateur sont rejetées et le live meurt vers +30 s.
- **La nouvelle tentative est celle du client** : sur `video: false` au premier essai, il ferme sa `RTCPeerConnection`, attend 1,5 s (plus que `#killtimeout`), ouvre une connexion neuve et propose une nouvelle offre, **une seule fois**. Utile en caméra à la demande : un parent qui ferme puis rouvre aussitôt trouve la caméra encore prise, la source est sautée et la première réponse n'a pas de vidéo ; la seconde tentative trouve la caméra libre. La première connexion, fermée avant que le navigateur ne l'établisse, reste listée par go2rtc environ 30 s (expiration d'ICE) : sans gravité, elle a ses propres identifiants ICE et n'est pas comptée comme spectateur. Un second `video: false` : « Caméra indisponible, son seul », avec le son. La page d'essai applique la règle (`NO_VIDEO_RETRY_DELAY_MS`) ; **l'app du lot 6 doit la suivre**, et ne jamais reposter la même offre.
- **Son seul : ne brancher que la piste son** (règle du client, vue sur l'iPhone) : quand la réponse finale dit `video: false`, le client n'attache à l'élément vidéo que la ou les pistes audio de la connexion et laisse de côté la piste vidéo. Safari ne joue pas le son d'un flux dont une piste vidéo ne reçoit aucune image (écran noir et silence, un toucher sur la vidéo n'y change rien), alors que Chrome joue le son du même flux. Le cas se présente avec une piste coincée (la réponse garde une ligne vidéo `a=sendonly`) ; une caméra absente (`a=inactive`) ne donne aucune piste vidéo, donc rien à écarter. La page d'essai le fait dans `ontrack`, en lisant `video` de la réponse avant `setRemoteDescription` (c'est lui qui déclenche les pistes) ; **l'app du lot 6 doit faire de même**. Avec `video: true`, rien ne change.

  *Amendé le 2026-12-10 (construction du lot 6)* : l'app suit ces deux règles (la nouvelle tentative du client et le son seul), dans `LiveSession` (`frontend/src/live/session.ts`). Elle demande de plus à la session de retrouver l'image quand la caméra repasse `ok` pendant un live au son seul (`cameraIsBack()`), **une seule fois par épisode de caméra `ok`** : une caméra `ok` dont le relais répond encore sans vidéo ferait sinon une offre neuve toutes les 3 ou 4 s, et chaque essai abandonné reste listé par go2rtc environ 30 s.

### La page d'essai (`/live-test/`)

Servie quand `MARMOTTE_LIVE_TEST_PAGE=true` (404 sinon, comme `/push-test/`), un seul fichier écrit à la main (`marmotte/live/live_test/index.html`, sans étape de construction), en attendant l'écran du live de l'app. Elle :

- ouvre le live au toucher du bouton « Ouvrir le live » (le son ne démarre qu'après un geste sur iPhone), avec `playsinline` ; une `RTCPeerConnection` sans serveur ICE (`iceServers: []`), deux transceivers en réception seule (vidéo et son), une collecte ICE plafonnée à 2 s ;
- affiche « Première image : X s après le toucher » (le délai d'ouverture, D61), l'état de la connexion, et la dernière réponse SDP dans un volet (utile pour voir `a=inactive` ou `a=sendonly` sur la ligne vidéo) ;
- applique la nouvelle tentative du client (message « Caméra pas encore prête, nouvel essai… ») et affiche « Caméra indisponible, son seul » sur un second `video: false`, en ne branchant alors que la piste son à la vidéo ; les refus du relais en clair ; « Fermer » et « Rouvrir » ;
- suit l'état par le flux SSE (mode, état de la caméra, Jour / Nuit) et applique `grayscale(1)` la nuit ;
- propose l'interrupteur Jour / Nuit et la case « Caméra à la demande » (`PATCH /api/preferences`).

*Amendé le 2026-12-24 (lot 8)* : la page s'ouvre toujours, mais ses appels à l'API demandent un navigateur appairé : faire d'abord **rejoindre le nid dans ce navigateur**, par l'app (sur le PC, le cookie de `localhost` vaut pour tous les ports ; sur le Pi, ouvrir l'app, rejoindre, puis la page, dans le même navigateur ; un onglet Safari de l'iPhone ne partage pas l'appairage de l'app installée).

Elle est servie par le même serveur que l'API : sur le Pi, derrière nginx, en HTTPS sur le port 443 (`https://sentinelle.<domaine>.fr/live-test/`, voir `docs/runbooks/tester-le-live-sur-le-pi.md`). *Amendé le 2026-12-20 (lot 7)* : elle était servie par Uvicorn en HTTPS sur le port 8443 (installation du lot 3) ; nginx ne lui met pas la `Content-Security-Policy` de l'app, car elle a ses scripts dans la page.

*Amendé le 2026-12-10 (construction du lot 6)* : l'écran du live de l'app existe ; la page d'essai reste un outil de diagnostic, qui ne dépend pas de l'app (un seul fichier, sans construction).

### Sur le PC

- **`just go2rtc`** lance un vrai go2rtc 1.9.15 sur le PC. Au premier lancement, la recette télécharge le binaire amd64 dans `backend/.data/bin/` (empreinte vérifiée avant de le rendre exécutable) ; à chaque lancement, elle copie `system/go2rtc/go2rtc.dev.yaml` dans `backend/.data/go2rtc.yaml` en y mettant le dossier du back et `RUN_DIR` (lu avec `manage.py shell -v 0`), puis lance go2rtc avec cette copie. Cette copie existe parce que go2rtc réécrit sa configuration quand le préchargement change : le fichier suivi par Git reste propre. **ffmpeg** (avec libx264 et libopus) est un prérequis du PC.
- **La fausse caméra** (`python -m marmotte.live.fake_camera --run-dir <dossier>`, lancée par go2rtc comme `rpicam-vid` sur le Pi) écrit sur sa sortie une mire animée (ffmpeg `testsrc2`, 1280x720, 25 images par seconde au rythme réel, H.264 `baseline`, une image clé toutes les 2 s). Elle relit toutes les 0,5 s le fichier de simulation de `RUN_DIR`, celui des services : avec la caméra `failed` elle ne démarre pas, ou s'arrête, comme une caméra débranchée ; go2rtc la relance à son rythme. Elle s'arrête sur SIGINT (le `#killsignal=2`) et SIGTERM.
- **Le son d'essai** : généré par ffmpeg (`sine=frequency=440:beep_factor=4`), une tonalité continue à 440 Hz dans laquelle un court bip, quatre fois plus aigu (1760 Hz), revient chaque seconde.
- **`simulate camera ok|failed`** garde son sens, mais passe par le même chemin que sur le Pi : l'état de la caméra vient du `CameraWatcher`, donc de go2rtc. `simulate show` affiche la caméra **du fichier**, ce que lit la fausse caméra, pas l'état vu à travers go2rtc. Sans `just go2rtc`, la caméra du PC est `failed` et le démarrage simulé attend 2 min.
- Le filtre IR-Cut est simulé (journal) ; la mire reste en couleur, la page d'essai la passe en gris la nuit.

### Le script de préparation du Pi

`system/prepare-pi.sh`, lancé avec `sudo` sur le Pi (depuis le PC : `just prepare-pi [hôte] [clé ssh]`, qui envoie `system/` puis lance le script), **relançable sans risque** : chaque étape vérifie avant d'agir et dit ce qu'elle a fait ou « déjà … ». Il refuse de s'exécuter hors d'un Pi 64 bits (`aarch64`), sans root, ou si un fichier de `system/` manque. Il ne fait aucune mise à jour du système (`apt-get install --no-upgrade`, D71).

1. **ffmpeg** : installé s'il manque (si les listes de paquets sont périmées, le script le dit : `sudo apt-get update`, puis relancer).
2. **Binaire** : go2rtc 1.9.15 arm64 dans `/usr/local/bin/go2rtc`, remplacé seulement si l'empreinte diffère ; un téléchargement dont l'empreinte est inattendue est jeté.
3. **Utilisateur** : `go2rtc`, utilisateur système sans connexion, dans les groupes `video` (la caméra) et `audio` (le micro).
4. **Configuration** : `/var/lib/go2rtc/` (propriétaire `go2rtc`) et `go2rtc.yaml` copié depuis le dépôt s'il diffère.
5. **Micro partagé** : `/etc/asound.conf` : `dsnoop` sur la carte désignée par son nom (`hw:CARD=sndrpigooglevoi,DEV=0`), avec `ipc_gid audio` et `ipc_perm 0660`, car go2rtc et la détection tournent sous deux utilisateurs et partagent la mémoire de `dsnoop`. Le périphérique reste nommé `micro` (`--alsa micro` pour la détection, `ffmpeg:micro` pour go2rtc). L'ancien fichier est gardé une fois dans `/etc/asound.conf.bak`.
6. **`/boot/firmware/config.txt`** : `dtparam=i2s=on`, `dtoverlay=googlevoicehat-soundcard` et `gpio=17=ip,pn`, ajoutées si absentes, derrière une ligne `[all]` (un `config.txt` qui finirait par un filtre de modèle, `[cm5]` par exemple, ne les réserverait pas à ce modèle ; pas de nouvelle ligne `[all]` quand rien n'est ajouté) ; un redémarrage est alors demandé.
7. **Service** : `go2rtc.service` (`User=go2rtc`, `Restart=always`, `RestartSec=2`), activé au démarrage et relancé si le binaire, la configuration, l'unité, les groupes ou le micro ont changé.

*Amendé le 2026-12-20 (lot 7)* : le script a sept étapes de plus, pour nginx, le pare-feu, certbot et sa minuterie (`docs/features/nom-et-https.md`, « Préparation du Pi »), et l'unité de go2rtc attend `network-online.target` (go2rtc n'ouvre ses sockets que sur les adresses présentes à son démarrage).

Depuis le lot 9, `prepare-pi.sh` installe aussi nos trois services (web, détection, notifications), lancés par systemd. Il prépare aussi le réseau (`docs/features/reseau.md`, essayé en partie sur le Pi). Le reste (l'utilisateur dédié de Marmotte, les droits sur le GPIO, l'image) vient au lot 11.

### Le journal

Les lignes INFO n'apparaissent sous Uvicorn qu'avec la configuration des journaux du lot 11 ; les WARNING et ERROR s'affichent déjà. Un tour sans changement n'écrit rien.

| Événement | Niveau | Ligne |
|---|---|---|
| État de la caméra | INFO | `Camera ok`, `Camera standby`, `Camera unknown`, `Camera failed: no image for 5 s` (ou `no answer from go2rtc about the stream`, `the live opened without an image`) |
| go2rtc relancé pour une caméra sans image | WARNING | `The camera stayed without an image: go2rtc restarted through its API` (ou `restarting go2rtc with systemctl (…)`) ; en INFO en simulation |
| Préchargement corrigé | INFO | `Camera preload on`, `Camera preload off`, `Camera preload restarted` |
| Position du filtre | INFO | `IR-cut filter set to night` (ou `day`) ; en simulation aussi `Simulated IR-cut filter set to night` |
| Filtre refusé | ERROR, au plus une fois par minute | `IR-cut filter could not be set to night: …` |
| Live ouvert | INFO | `Live opened (video: yes)`, `(video: no)`, `(video: no, the camera's track is stuck)` |
| Relais refusé | WARNING | `Live refused: …` |
| go2rtc ne répond pas, flux absent, préchargement refusé | WARNING, au plus une fois par minute pour chacun | `go2rtc could not be asked: …`, `go2rtc has no stream baby`, `The preload of the camera could not be corrected: …` |
| Tour de surveillance en erreur | ERROR, au plus une fois par minute | `A round of the camera watcher failed` |

## Configuration & Utilisation

Variables d'environnement (voir `backend/.env.example`), en plus de celles de `docs/features/modes-et-etat.md` :

| Réglage | Défaut | Effet |
|---|---|---|
| `MARMOTTE_GO2RTC_URL` | `http://127.0.0.1:1984` | Adresse de l'API de go2rtc (un « / » final est retiré) ; celle sur laquelle il écoute, sur la même machine |
| `MARMOTTE_LIVE_TEST_PAGE` | `false` | Sert la page d'essai sous `/live-test/` (404 sinon) |
| `MARMOTTE_SIMULATION` | `false` | Sur le PC : caméra simulée par la fausse caméra de go2rtc, filtre simulé |

Constantes (dans le code, sans variable) :

| Constante | Valeur | Effet |
|---|---|---|
| `CAMERA_POLL_S` (`camera_watch.py`) | 1 s | Un tour de la surveillance |
| `CAMERA_STALE_S` | 5 s | Âge d'une image qui n'est plus récente ; durée d'attente d'un spectateur avant une ouverture ratée |
| `CAMERA_GRACE_S` | 15 s | Une caméra sans image est `unknown` avant d'être `failed` |
| `PRELOAD_GRACE_S` | 5 s | Préchargement absent avant d'être posé, et présent avant d'être remis |
| `PRELOAD_RETRY_S` | 30 s | Panne avant de remettre le préchargement, et écart minimal entre deux remises |
| `GO2RTC_TIMEOUT_S` (`go2rtc.py`) | 1 s | Délai d'une question à go2rtc (hors offre) |
| `LIVE_OFFER_TIMEOUT_S` (`relay.py`) | 20 s | Délai de la réponse à une offre |
| `PINCTRL_TIMEOUT_S` (`ircut.py`) | 2 s | Délai d'une commande `pinctrl` |
| `#killtimeout` (`go2rtc.yaml`) | 1 s | Délai avant SIGKILL de `rpicam-vid` |
| `NO_VIDEO_RETRY_DELAY_MS` (page d'essai) | 1500 ms | Pause avant la nouvelle tentative du client |

Les valeurs `CAMERA_*`, `PRELOAD_RETRY_S`, `#killtimeout` et `--intra` sont des valeurs de départ, à ajuster sur le Pi (résultats : `docs/plans/resultats-tests-prealables.md`, section « Lot 5 »).

**Sur le PC**, trois terminaux à la racine du dépôt, avec `MARMOTTE_SIMULATION=true` et `MARMOTTE_LIVE_TEST_PAGE=true` dans `backend/.env` et la base migrée (`cd backend && uv run python manage.py migrate`) :

```bash
just go2rtc    # go2rtc et la fausse caméra (le premier lancement télécharge le binaire)
just web       # l'API, le flux SSE, la boucle du web et la surveillance
cd backend && uv run python manage.py simulate camera failed   # la fausse caméra s'arrête ; `ok` la relance
```

Puis, avec un navigateur appairé (`docs/features/appairage.md`), ouvrir `http://localhost:8000/live-test/` : « Ouvrir le live » donne la mire et le bip ; « Nuit » passe l'image en gris sans couper le live ; `curl --max-time 5 -b /tmp/marmotte-cookie http://localhost:8000/api/state` (cookie : `docs/features/appairage.md`) montre `camera.status` et `camera.day_night`. Le réglage se change aussi à la main :

```bash
curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X PATCH -H 'Content-Type: application/json' -d '{"day_night": "night"}' http://localhost:8000/api/preferences
```

**Sur le Pi**, la préparation, le HTTPS et le parcours du livrable sont dans `docs/runbooks/tester-le-live-sur-le-pi.md`.

## Points d'attention

Limites connues du lot 5 :

- **Le live n'est ouvert qu'aux appareils du nid** ; go2rtc, lui, ne vérifie rien : après un retrait, c'est sa relance qui coupe la session WebRTC.
- **Changement d'IP en pleine sieste** : avec `listen: ":8555"`, go2rtc ouvre ses sockets UDP une fois par adresse à son démarrage ; après un changement d'adresse, l'UDP ne marche plus jusqu'à une relance de go2rtc (le TCP continue). Lu dans le code de go2rtc, non reproduit sur 1.9.15 ; piste pour le lot 7 (entrée 22 du backlog).

  *Amendé le 2026-12-20 (lot 7)* : le web relance go2rtc à chaque changement de réseau du Pi (`NameWatcher`, `POST /api/exit?code=0`, systemd le remet en route), et le relais ajoute l'adresse en `172.16.0.0/12` que go2rtc retire. Le choix de la relance plutôt que d'une plage de ports UDP vient de la lecture du code de go2rtc 1.9.15 ; la panne n'a pas été reproduite sur le Pi. Pendant la relance, la caméra peut passer par « en panne » quelques secondes (la grâce de 15 s ne protège que le premier tour du web).

  *Mesuré le 2026-12-21/22 (lot 7, tâche 11)* : le web a relancé go2rtc 11 s après le retrait du câble et 4 s après un changement d'adresse, et son UDP 8555 était ensuite sur la nouvelle adresse ; sur le partage en 2,4 GHz, une session de l'iPhone qui partage s'est établie en UDP (son reçu, image figée par la caméra) : on en déduit (réponse du relais non relue) que l'adresse `172.20.10.x` du Pi y était ; au changement d'adresse, la caméra n'est pas passée par « en panne » (l'app a dit le Pi « injoignable »).

  *Amendé le 2026-12-22 (relecture finale, décision de l'auteur)* : go2rtc n'est relancé que si l'IPv4 du Pi change (voir « Après un changement de réseau »).
- **`rpicam-vid` figé n'est pas relancé** : go2rtc le lit sans délai d'attente, donc un `rpicam-vid` vivant qui n'écrit plus n'est jamais remplacé. La surveillance l'affiche `failed` (compteur figé) ; la relance attend le lot 10 (entrée 23). *Amendé le 2026-12-29 (lot 10)* : le web relance go2rtc quand un parent regarde ; une caméra à la demande figée sans spectateur ne l'est pas. `POST /api/restart` de go2rtc peut laisser un `rpicam-vid` orphelin : préférer `systemctl restart go2rtc`.
- **La caméra se fige quand le Pi émet en Wi-Fi 2,4 GHz** (constat du lot 7, pas encore corrigé : `docs/plans/resultats-tests-prealables.md`, section « Lot 7 : nom et HTTPS », entrée 39 du backlog) ; en attendant, 5 GHz, ou le câble avec internet : une fois le lot 9 déployé et le profil `marmotte-setup` créé, le web lâche alors le Wi-Fi (vu sur le Pi le 2026-12-27).
- **Le flux brut est rose la nuit** : le gris n'existe que dans nos écrans (CSS). Tout autre lecteur du flux le verrait rose.
- **Un `pinctrl` qui échoue est réessayé à chaque tour, sans pause** : l'erreur n'est journalisée qu'une fois par minute, mais un `pinctrl` qui se bloque retarde chaque tour de la boucle jusqu'à 2 s (`PINCTRL_TIMEOUT_S`).
- **Sans STUN**, un navigateur cache ses adresses derrière mDNS ; la connexion passe par les adresses vues en chemin (candidats `prflx`) ou par le nom mDNS du navigateur (`….local`, candidat `host`). C'est le cas dans Firefox, sur Safari (iPhone) et dans Chrome (MacBook) ; un vrai Android n'a pas été essayé. Si un navigateur ne s'y prêtait pas : un STUN **local** (celui que go2rtc répond sur son port 8555) ou un candidat fixe, jamais un STUN externe.

  *Amendé le 2026-12-10 (construction du lot 6)* : l'app ne contacte aucun serveur STUN non plus (`iceServers: []`). L'essai sur un vrai Android passe à la recette finale (lot 13) ; en attendant, Chrome sur un PC ou un MacBook tient lieu du chemin de Google.
- **Un client qui reposte la même offre casse le live** : la règle est « une offre, une `RTCPeerConnection` » ; deux sessions de go2rtc aux mêmes identifiants ICE sur le même port se volent l'adresse du navigateur. Une réouverture est toujours une connexion neuve. La première tentative d'une nouvelle tentative du client est, elle, **abandonnée** : go2rtc la garde environ 30 s, sans gravité (identifiants ICE à elle, jamais connectée, donc sans `remote_addr` et pas comptée comme spectateur).
- **Une caméra qui vient de revenir** peut être signalée coincée pendant un tour (`video: false`) ; la nouvelle tentative du client la rattrape.
- **Une offre mal formée** donne 500 chez go2rtc, donc 503 `live_unavailable` : on la croirait une panne.
- **go2rtc 1.10** (sortie le 2026-11-29, gros changements du WebRTC) : passage à faire plus tard, avec un nouvel essai d'endurance (entrée 24).
- **La fausse caméra** produit environ 6,8 Mb/s : sans conséquence sur un PC en local.
- **Les journaux INFO** de `marmotte.*` n'apparaissent pas sous Uvicorn avant le lot 11 : l'état de la caméra se lit dans l'état (`/api/state`, page d'essai), pas dans le journal du web.

À savoir pour l'exploitation :

- **Avant le premier `just prepare-pi`**, arrêter la détection, le web et tout go2rtc lancé à la main. Si `asound.conf` est remplacé, un programme qui tenait l'ancien `dsnoop` garde un segment de mémoire partagée (clé `0x00001092`) aux droits 600 que l'utilisateur `go2rtc` ne peut pas ouvrir : arrêter ce programme, ou redémarrer le Pi (le script prévient). L'utilisateur qui lance la détection doit être dans le groupe `audio` (`ipc_gid audio`).
- **Un second passage de `just prepare-pi` ne change rien**, sauf si go2rtc a réécrit sa configuration entre-temps (le web change le préchargement) : le script la remet et relance go2rtc.
- **Une migration ajoutée sur la branche** : lancer `cd backend && uv run python manage.py migrate` sur la base de développement avant d'essayer le web, sinon `/api/state` répond 500.
- **`manage.py shell -c` écrit « N objects imported automatically » sur la sortie standard** : `-v 0` quand un script lit sa sortie (la recette `just go2rtc` le fait).
- **Un chemin du dépôt avec une espace** (le dossier de travail de l'auteur en a) : les chemins de la commande de la fausse caméra sont entre guillemets dans `go2rtc.dev.yaml`, car go2rtc découpe la commande lui-même.

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/live marmotte/status marmotte/preferences marmotte/base -m "not hardware and not model and not bench"
uv run pytest -m hardware marmotte/live      # sur le Pi, après just prepare-pi, web arrêté ou caméra permanente : 3 tests
```

Tout passe dans la CI de base, sans go2rtc ni matériel ni attente réelle (horloges, sommeils et `httpx.MockTransport` injectés, `MARMOTTE_GO2RTC_URL` fixé à une adresse qui refuse par pytest-env) :

- **le client de go2rtc** : lecture des réponses réelles capturées (`live/tests/fixtures/go2rtc/`, `fixtures/sdp/` ; dont une session jamais connectée, qui ne compte pas comme spectateur), erreurs, `answer_has_video` ;
- **la surveillance** : table de cas du `CameraWatcher` (permanente, à la demande, grâce, go2rtc injoignable, état gardé 5 s pendant une relance de go2rtc, première tentative abandonnée jamais comptée comme spectateur (sur les captures réelles), spectateur parti avant 5 s, ouverture sans image qui reste `failed` jusqu'à l'image, source relancée, correction et relance du préchargement avec son rythme, instance sans verrou, piste coincée) et la tâche qui le fait tourner ;
- **le relais** : réponse avec vidéo, sans vidéo (une seule offre envoyée), piste coincée, go2rtc injoignable, lent ou en erreur, corps invalide ;
- **le filtre** : seules les deux commandes permises sont lancées (jamais `op dh`), la boucle n'applique qu'en cas d'écart, applique au premier tour, réessaie après un échec ;
- **les réglages et l'état** : `day_night` (PATCH, valeur refusée), `camera.day_night`, `is_ready` avec `standby`, panne acceptée effacée sur `ok` seulement, 503 `live_unavailable`, les deux variables d'environnement ;
- **la page d'essai** (404 sans le réglage, 200 avec), **la fausse caméra** (s'arrête quand la simulation dit `failed`, ne démarre pas si elle le dit déjà ; la commande de l'encodeur est injectée, la CI n'a pas besoin de ffmpeg) et **les configurations** go2rtc (PyYAML : mêmes clés de sécurité sur le Pi et sur le PC).

Les tests `hardware` (sur le Pi) : la caméra est listée par `rpicam-hello --list-cameras` (`ov5647`) ; `pinctrl` met puis relâche GPIO 17 (relu par `pinctrl get 17`) ; go2rtc reçoit de la vidéo (son compteur d'octets monte en 2 s). Le web arrêté, ou la caméra permanente : avec la caméra à la demande, la surveillance du web retire le préchargement que le test met, et le test peut échouer. Ils ont passé sur le Pi de dev le 2026-12-04. Le script de préparation passe `shellcheck` (crochet pre-commit), a été contrôlé dans un bac à sable puis exécuté sur le Pi de dev le 2026-12-04 (premier passage complet sans redémarrage, second passage sans changement, service actif, ports 1984 et 8554 sur `127.0.0.1` seulement, 8555 en TCP et UDP, `/api/config` en 404, flux préchargé avec H.264 et Opus, détection qui lit `micro` pendant que go2rtc tourne).

Relevés sur le PC pendant la construction (fausse caméra, sondage de `/api/state` toutes les secondes) : `failed` environ 6 s après `simulate camera failed` et `ok` de nouveau 3 s après `simulate camera ok` ; `standby` 3 s après le passage à la caméra à la demande, et, au retour en permanente, `unknown` 2 s puis `ok` 3 s, jamais `failed` ; go2rtc arrêté : `failed` à 5 s, et `ok` 1 s après son redémarrage ; une seconde instance du web (sans le verrou) : `unknown`.

Essais à la main déjà faits sur le PC par l'auteur (Firefox, fausse caméra) : ouverture du live (mire et bip), Nuit en gris aussitôt et Jour en couleur sans coupure, réouverture en caméra à la demande en 0,32 s, nouvelle tentative du client, son seul pendant plus d'une minute en caméra permanente comme à la demande, « Rouvrir ». Sur le Pi, le 2026-12-07, par l'auteur (iPhone avec Safari, et Chrome sur un MacBook à la place d'un Android) : tout le parcours du runbook, délai de 0,34 s ; résultats dans `docs/plans/resultats-tests-prealables.md`, section « Lot 5 : live (essai sur le Pi) ».

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/live/utils/go2rtc.py` | Client asynchrone de l'API de go2rtc, `StreamInfo`, `parse_stream`, `answer_has_video` |
| `backend/marmotte/live/utils/camera_watch.py` | `CameraWatcher` : état de la caméra, préchargement, `video_stuck()` |
| `backend/marmotte/live/utils/camera_repair.py` | Quand et comment relancer go2rtc (lot 10) |
| `backend/marmotte/common/watch_task.py` | Tâche de la surveillance (celle de la caméra, du nom et du certificat), suit le verrou de la boucle |
| `backend/marmotte/live/utils/candidates.py` | `with_dropped_candidate` : l'adresse en `172.16.0.0/12` que go2rtc retire |
| `backend/marmotte/live/utils/ircut.py` | `IrCutFilter`, `PinctrlIrCutFilter`, `SimulatedIrCutFilter` |
| `backend/marmotte/live/utils/relay.py`, `backend/marmotte/live/views/offer.py` | Le relais de la négociation, `POST /api/live/offer` |
| `backend/marmotte/live/schemas/offer.py` | `LiveOfferIn`, `LiveOfferOut` |
| `backend/marmotte/live/live_test/index.html`, `backend/marmotte/live/views/live_test.py` | La page d'essai `/live-test/` |
| `backend/marmotte/live/fake_camera.py` | La fausse caméra du PC |
| `backend/marmotte/settings/project/live.py` | `GO2RTC_URL`, `LIVE_TEST_PAGE` |
| `backend/marmotte/status/runtime.py`, `utils/web_loop.py`, `utils/loop_task.py`, `utils/probes.py` | Le web : runtime, filtre posé par la boucle, tâche de surveillance, sonde de caméra |
| `backend/marmotte/common/enums.py` | `CameraStatus`, `DayNight`, `RefusalCode.LIVE_UNAVAILABLE` |
| `backend/marmotte/preferences/` | Le champ `day_night` et sa migration |
| `system/prepare-pi.sh`, `system/go2rtc/`, `system/alsa/asound.conf` | La préparation du Pi, les configurations et l'unité de go2rtc, le micro partagé |
| `justfile` | `just go2rtc`, `just prepare-pi` |

## Références

- Issue #7 (lot 5) ; plan : `docs/plans/2026-12-02-lot-5-live.md`, conception : `docs/plans/2026-12-02-lot-5-live-design.md`.
- Décisions et propositions : D59 à D61, D100, D104, D109 à D111, P34, P63, P64 ; exigences F-27, F-28, F-31, F-60.
- Voir aussi : `docs/features/app.md` (l'app qui applique les règles du client du live), `docs/runbooks/tester-l-app.md`, `docs/runbooks/tester-le-live-sur-le-pi.md`, `docs/features/modes-et-etat.md`, `docs/technique/choix-techniques-et-architecture.md` (§ 7), `docs/plans/resultats-tests-prealables.md` (tâches 4 et 5, vision nocturne, configuration retenue), `docs/features/detection-des-pleurs.md`.
