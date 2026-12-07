# Lot 5 : live — design

> **Statut** : du 2026-12-02, relu (questions d'un constructeur réglées), à valider par l'auteur. Plan d'exécution : à écrire après validation. Issue : #7.

## Intention

Permettre aux parents de **voir et d'entendre le bébé en moins d'une seconde**, depuis le réseau local, à la mise en place (cadrage) comme après une alerte. go2rtc diffuse l'image de la caméra, compressée par la puce H.264, et le son du micro partagé, en WebRTC. `marmotte-web` relaie la négociation et sait à tout moment si la caméra marche, ce qui sert au démarrage (D100) et à l'avertissement de caméra en panne (F-60). Le parent choisit **Jour** ou **Nuit** dans l'app ; la nuit, le filtre infrarouge est retiré et l'image s'affiche en noir et blanc. Livrable : live de moins d'une seconde sur les deux téléphones, depuis le Pi.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - go2rtc sur le Pi : image de `rpicam-vid` sans recompression, son du micro partagé (`dsnoop`) en Opus mono, un seul flux ; caméra allumée en permanence (`preload`, D61) ;
  - relais de la négociation WebRTC par `marmotte-web` (`POST /api/live/offer`) ; go2rtc n'est joignable que depuis le Pi, sauf son port WebRTC ;
  - **caméra en panne, micro qui marche : le live s'ouvre avec le son seul** (D111), et la réponse du relais le dit ;
  - **état réel de la caméra** : `ok`, `failed`, `unknown`, et `standby` (« en veille ») en caméra à la demande ; il remplace la sonde du lot 4 qui répondait toujours `unknown` sur le Pi ;
  - **caméra à la demande** (F-31) : le réglage `camera_on_demand` existe déjà ; activé, la caméra ne tourne que quand un téléphone regarde, et la veille n'est pas une panne ;
  - **Jour / Nuit à la main** (D109) : un seul interrupteur ; Jour = filtre en place, couleur ; Nuit = filtre retiré, noir et blanc fait par l'app (D110) ; le choix est gardé après un redémarrage ;
  - une **page d'essai du live** (`/live-test/`), comme `/push-test/` au lot 3, en attendant l'écran du lot 6 ;
  - une **fausse caméra sur le PC** (mire animée et son d'essai, servis par un vrai go2rtc) ;
  - le **début du script de préparation du Pi** (P64) : ce dont le live a besoin ;
  - le son du seul canal gauche du micro (fin des -6 dB du lot 0).
- **Non-objectifs** (autres lots ou V2) :
  - écran du live dans l'app, zoom, reconnexion automatique, interrupteur Jour / Nuit dans la mise en place : lot 6 ;
  - protection du relais par la clé d'appareil (F-27) : lot 8 (entrée 13 du backlog) ;
  - nom, HTTPS durable et changement d'IP en pleine sieste : lot 7 ;
  - relance de go2rtc ou de `rpicam-vid` en panne, et notification de la panne : lot 10 ;
  - nos services systemd, l'utilisateur dédié de Marmotte, l'image : lot 11 ;
  - **bascule automatique jour/nuit** : V2 (D109) ;
  - passage à go2rtc 1.10 : plus tard, après un nouvel essai d'endurance.
- **Anti-objectifs** :
  - une panne du live (go2rtc, caméra, relais) touche la détection ou les alertes (P34, D23) ;
  - l'API de go2rtc, son serveur RTSP ou son interface web joignables depuis le réseau local ;
  - une connexion vers internet pour le live (serveurs STUN de Google ou Cloudflare, configurés par défaut dans go2rtc) : rien ne sort du réseau local (D6, D9) ;
  - une caméra débranchée ou figée affichée `ok` ; une caméra en veille affichée en panne ;
  - le passage Jour / Nuit qui coupe ou fige le live ;
  - **GPIO 17 mis au niveau haut** : la ligne du filtre est en 1,8 V, 3,3 V l'abîmerait (seuls « sortie au niveau bas » et « entrée sans tirage » sont permis) ;
  - un appel lent à go2rtc qui bloque les vues synchrones ou la boucle du web.

## Contraintes

- go2rtc **1.9.15** (version des essais du lot 0, 2 h d'endurance) ; binaire officiel vérifié par son empreinte SHA-256 (l'auteur de go2rtc ne publie pas de fichier d'empreintes : celle que GitHub calcule pour chaque fichier de la version, lue une fois et écrite dans le script).
- `rpicam-vid` lancé par go2rtc comme au lot 0 (1080p, 25 i/s, 3 Mb/s, profil `baseline`, `--intra 50`), plus `--flush` (sortie vidée à chaque image).
- Python 3.14, Django 6, django-ninja ; pyright `standard`, ruff ; un fichier par objet ; matériel derrière une interface avec une version simulée (P63).
- **Une dépendance nouvelle** : `httpx` (licence BSD) pour parler à l'API de go2rtc en asynchrone ; son `MockTransport` permet de tester sans go2rtc.
- Le filtre IR-Cut se commande par `pinctrl` (programme séparé, licence BSD, celui des essais du lot 0) : `pinctrl set 17 op dl` (nuit) et `pinctrl set 17 ip pn` (jour).
- Aucun `apt upgrade` sur le Pi (D71) ; le script installe sans mettre à jour le reste.
- Une seule instance du web pilote go2rtc et le filtre (celle qui tient le verrou de la boucle, lot 4).

## Approches

### Jour, nuit et couleur

| | Principe | Pour | Contre |
|---|---|---|---|
| Toujours en noir et blanc, filtre toujours retiré | Aucune bascule | Le plus simple ; l'image se voit dans le noir comme en plein jour | Jamais de couleur |
| **Jour / Nuit à la main** (retenu, D109) | Le parent choisit dans l'app | Couleur le jour ; peu de code | Si la pièce s'assombrit en pleine sieste, image presque noire jusqu'à ce qu'un parent bascule |
| Bascule automatique et forçage à la main | Luminosité ou gain lus dans les métadonnées de la caméra, avec hystérésis | Le plus complet | Filtre retiré, les LED infrarouges éclairent la scène : la caméra ne sait plus simplement quand le jour revient (risque d'aller-retour) ; mesures dans le noir à faire avant d'écrire la règle. Reporté en V2 |

### Qui fait le noir et blanc

| | Principe | Pour | Contre |
|---|---|---|---|
| A. La caméra | Un programme intermédiaire lancé par go2rtc lit le choix dans un fichier et lance `rpicam-vid`, avec `--saturation 0` la nuit ; il s'arrête quand le choix change, go2rtc le relance | Flux déjà en noir et blanc pour tout le monde | Une pièce de plus entre go2rtc et la caméra ; image figée 1 à 2 s à chaque passage ; état « changement en cours » et son message ; maintien des téléphones connectés à vérifier sur le Pi |
| **B. L'app** (retenue, D110) | Le flux reste en couleur ; la nuit, l'app affiche la vidéo avec un filtre CSS `grayscale(1)`, d'après le choix reçu par le flux temps réel | Passage immédiat ; chaîne de la caméra exactement celle du lot 0 ; pas d'état « changement en cours » | La nuit, le flux brut est rose ou violet ; chaque écran du live applique le filtre (page d'essai, puis app du lot 6) |

Écartées :

- **réécrire la configuration et relancer go2rtc** : tous les téléphones sont déconnectés à chaque passage ; le web aurait besoin du droit de relancer un service du système ; `POST /api/restart` de go2rtc peut laisser un `rpicam-vid` orphelin ;
- **notre propre programme de caméra avec Picamera2** (réglages changés sans relance) : la bibliothèque n'existe que pour le Python du système (3.13, paquet apt), pas pour notre 3.14 ; on remplacerait `rpicam-vid`, testé 2 h au lot 0.

## Décisions de l'auteur (2026-12-02)

À consigner dans le journal privé des décisions :

- **D109** : le jour et la nuit se choisissent **à la main** dans l'app, avec **un seul interrupteur Jour / Nuit** : Jour = filtre IR-Cut en place, image en couleur ; Nuit = filtre retiré, image en noir et blanc. La **bascule automatique** est reportée en **V2**. Le choix est gardé après un redémarrage (proposition de Claude acceptée). Raison : la couleur le jour compte ; l'automatique demande des mesures et risque des allers-retours.
- **D110** (option B, choisie contre « noir et blanc par la caméra, avec relance de `rpicam-vid` ») : le **noir et blanc est fait par l'app** (filtre CSS) ; le flux reste en couleur. Raison : passage immédiat, moins de code, chaîne de la caméra inchangée.
- **D111** (choisie contre « refuser le live ») : si la caméra ne démarre pas mais que le micro marche, le live s'ouvre **avec le son seul**, et l'app affiche que la caméra est indisponible. Raison : le parent entend au moins le bébé ; une caméra en panne ne bloque rien (esprit de D104). C'est aussi ce que fait go2rtc 1.9.15 de lui-même : une source qui ne démarre pas est sautée, et il ne refuse que si aucune piste ne répond (`internal/streams/add_consumer.go`).
- **Pas d'essai sur Brave** : l'app installée sur l'iPhone tourne dans le moteur de Safari (installation depuis Safari, D84). La ligne « Live sur Brave (iPhone) » des résultats du lot 0 est close.
- Accepté tel que proposé (« Tout est ok ») : états `standby` ; fausse caméra du PC servie par go2rtc ; contenu du début du script de préparation ; canal gauche seul ; périmètre et livrable ci-dessus.

## Vue d'ensemble

```mermaid
flowchart LR
    subgraph Pi
        CAM["Caméra"] --> RPI["rpicam-vid<br/>H.264 matériel"]
        MIC["Micro"] --> DS["ALSA dsnoop"]
        RPI --> G["go2rtc<br/>flux « baby »"]
        DS --> FF["ffmpeg → Opus"] --> G
        DS --> DET["marmotte-detection"]
        WEB["marmotte-web"] -- "API locale<br/>127.0.0.1:1984" --> G
        WEB -- "pinctrl" --> GPIO["GPIO 17<br/>filtre IR-Cut"]
    end
    TEL["Téléphone"] -- "offre SDP" --> WEB
    G -- "WebRTC, port 8555<br/>réseau local" --> TEL
    WEB -- "SSE : état, Jour / Nuit" --> TEL
```

Nouveau module **`marmotte/live/`** : le client de go2rtc, la surveillance de la caméra, le filtre IR-Cut (réel et simulé), le relais, la fausse caméra du PC et la page d'essai. Les sondes et l'état restent dans `marmotte/status/` (lot 4) ; la sonde de caméra y lit ce que la surveillance garde en mémoire.

## go2rtc

### Configuration du Pi (`system/go2rtc/go2rtc.yaml`)

Esquisse, à vérifier sur go2rtc 1.9.15 (noms des clés, versions qui les ont introduites) :

```yaml
app:
  modules: [api, exec, ffmpeg, rtsp, webrtc]   # pas d'interface web, pas de srtp (port 8443), ni le reste
api:
  listen: "127.0.0.1:1984"
  allow_paths: [/api/webrtc, /api/streams, /api/preload]
rtsp:
  listen: "127.0.0.1:8554"          # nécessaire : la source ffmpeg du son publie par lui
webrtc:
  listen: ":8555"
  ice_servers: []                   # aucun STUN : rien ne sort du réseau local, réponse sans attente
exec:
  allow_paths: [rpicam-vid]
ffmpeg:
  alsa: "-f alsa -i {input}"        # gabarit nommé (piège du lot 0)
streams:
  baby:
    - "exec:rpicam-vid -t 0 -n --inline --flush --codec h264 --width 1920 --height 1080 --framerate 25 --bitrate 3000000 --profile baseline --intra 50 -o -#killsignal=2"
    - "ffmpeg:micro#input=alsa#audio=opus#raw=-af pan=mono|c0=c0"
preload:
  baby: ""
```

> **Amendé le 2026-12-04** (construction) : `exec.allow_paths` est `[rpicam-vid, ffmpeg]` (go2rtc lance une source `ffmpeg:` par `exec:ffmpeg` et la refuse sinon, vérifié) ; la source vidéo porte `#killsignal=2#killtimeout=1` (en secondes) ; la configuration réelle est `system/go2rtc/go2rtc.yaml`.

- **Flux `baby`** (identifiant en anglais ; « sentinelle » pendant les essais du lot 0).
- **Son** : `pan=mono|c0=c0` ne garde que le canal gauche ; à vérifier à l'oreille. Repli : un module ALSA `route` dans `asound.conf`.
- `#killsignal=2` : `rpicam-vid` reçoit SIGINT (sortie propre) au lieu de SIGKILL. Le délai avant SIGKILL (`#killtimeout`) reste court (environ 1 s) : pendant ce délai, un téléphone qui arrive en caméra à la demande lance un second `rpicam-vid` alors que la caméra est encore prise ; cette source-là est sautée et le live s'ouvre sans image (go2rtc ne la réessaie pas pour ce téléphone). Le relais redemande une fois dans ce cas (voir « Le relais »). *Amendé le 2026-12-04 : le relais ne redemande plus ; la nouvelle tentative est celle du client (voir « Le relais »).*
- La configuration est **réécrite par go2rtc** quand le web change le préchargement par l'API : le fichier vit dans un dossier où go2rtc peut écrire (voir le script). Le script la remet à chaque passage ; le web rétablit ensuite le préchargement voulu.

### Ce que le web demande à go2rtc

Un client asynchrone (`httpx.AsyncClient`), adresse `MARMOTTE_GO2RTC_URL` (défaut `http://127.0.0.1:1984`) :

| Appel | Pour |
|---|---|
| `POST /api/webrtc?src=baby`, corps JSON `{"type": "offer", "sdp": …}` | Le relais ; la réponse contient déjà tous les candidats (pas d'échange au fil de l'eau) |
| `GET /api/streams?src=baby` | Surveillance : sources lancées, octets reçus, téléphones connectés. **Jamais** avec `video` ou `audio` dans l'adresse (go2rtc ajouterait un spectateur et allumerait la caméra) |
| `GET`, `PUT`, `DELETE /api/preload?src=baby` | Caméra permanente ou à la demande |

## La caméra

### États (`CameraStatus`, nouvelle énumération)

`ComponentStatus` reste pour le réseau ; la caméra a la sienne :

| Valeur | Sens |
|---|---|
| `ok` | Des images arrivent : les octets de la source vidéo ont augmenté dans les `CAMERA_STALE_S` dernières secondes |
| `failed` | Elle devrait tourner et rien n'arrive depuis `CAMERA_STALE_S` ; ou go2rtc ne répond pas ; ou, à la demande, la dernière ouverture du live n'a donné aucune image |
| `unknown` | Pas encore de preuve dans un sens ou dans l'autre (premières secondes du web) ; ou instance du web sans le verrou de la boucle |
| `standby` | Caméra à la demande, personne ne regarde, et la dernière ouverture n'a pas échoué |

Règles :

- **Permanente** : `ok` si les octets de la source vidéo (`exec:rpicam-vid…`) augmentent ; sinon `failed`, mais seulement après `CAMERA_GRACE_S` depuis le démarrage du web (avant : `unknown`). go2rtc injoignable compte comme « rien n'arrive ».
- **À la demande** : sans spectateur et sans source lancée, `standby` ; avec un spectateur, `ok` si les octets de la source vidéo augmentent. Une **ouverture sans image** met `failed` : le relais a rendu une réponse sans vidéo (après sa seconde demande), ou un spectateur est resté `CAMERA_STALE_S` sans qu'aucun octet vidéo n'arrive. Ce `failed` **reste après la fermeture du live**, jusqu'à la prochaine image reçue. Un spectateur parti avant `CAMERA_STALE_S` sans image ne prouve rien : la caméra reste `standby`. Ainsi une panne vue à l'ouverture reste affichée, mais une veille normale ou une réouverture rapide n'est jamais une panne (F-31, F-60).
- Le passage d'un réglage à l'autre est suivi au tour suivant.
- Seule la source vidéo compte. Le son du live suit le micro, déjà surveillé par la détection.

> **Amendé le 2026-12-04** (construction) : ce qui compte comme « ouverture sans image » change avec le relais (voir « Le relais ») : le relais n'en note aucune, seule la règle du spectateur présent `CAMERA_STALE_S` sans image récente la note, et elle reste jusqu'à la prochaine image. go2rtc injoignable ou sans le flux = « aucune image ce tour » : `ok` tant que la dernière image a moins de `CAMERA_STALE_S`, puis `unknown` pendant la grâce, puis `failed`, jamais `standby`. La grâce repart quand le réglage passe de « à la demande » à « permanente ».

> **Amendé le 2026-12-07** (relecture de la branche) : deux précisions. 1. **Un spectateur est un consommateur dont la connexion est établie.** go2rtc liste une session WebRTC dès qu'il répond à l'offre et la garde environ 30 s (expiration d'ICE) même si le téléphone l'a abandonnée ; la première tentative de la nouvelle tentative du client (réponse sans vidéo, connexion fermée avant que le navigateur ne l'établisse) est dans ce cas. Vérifié sur go2rtc 1.9.15 : une session jamais connectée n'a pas de `remote_addr` (protocole `http`), une session connectée l'a aussitôt, en UDP comme en TCP (protocole `http+udp` ou `http+tcp`). `parse_stream` ne compte donc comme spectateurs que les consommateurs, préchargement exclu, qui ont un `remote_addr` ; sans cela, une réouverture rapide en caméra à la demande se terminait par `failed` une fois le vrai spectateur parti. 2. **go2rtc injoignable, ou sans le flux** : l'état lu au dernier tour qui a pu interroger go2rtc, `ok` ou `standby`, est gardé pendant `CAMERA_STALE_S` au plus après ce tour (une relance de go2rtc ne montre plus un `failed` de deux ou trois secondes en veille) ; ensuite la règle du 2026-12-04 s'applique (`unknown` pendant la grâce, puis `failed`). `standby` n'est gardé que tant que le réglage est « à la demande ».

### Préchargement et sa relance

go2rtc ne réessaie **jamais** un préchargement qui a échoué à son démarrage (lu dans son code) : une caméra lente au démarrage resterait éteinte. La surveillance s'en charge :

- caméra permanente et préchargement absent : `PUT` ; caméra à la demande et préchargement présent : `DELETE` ;
- caméra permanente et `failed` depuis `PRELOAD_RETRY_S` : retirer puis remettre le préchargement (relance), au plus une fois par `PRELOAD_RETRY_S`.

Ce n'est pas la surveillance du lot 10 (relance de go2rtc lui-même, notification) : juste ce qu'il faut pour qu'une caméra prête un peu tard soit vue au démarrage.

### La surveillance (`CameraWatcher`)

Une tâche `asyncio` du web, lancée et arrêtée avec la boucle du web (même verrou, `LifespanApp`), un tour toutes les `CAMERA_POLL_S` :

1. lit `Preferences.camera_on_demand` ;
2. interroge go2rtc (`/api/streams`, `/api/preload`), avec un délai court (`GO2RTC_TIMEOUT_S`) ;
3. calcule l'état (règles ci-dessus) avec l'horloge monotone, et le garde en mémoire dans le `WebRuntime` ;
4. corrige le préchargement si besoin.

Les appels HTTP restent dans la boucle `asyncio` : jamais dans le fil des vues synchrones ni dans un tour de la boucle du web. La sonde `CameraProbe.status()` (lot 4) lit l'état gardé, sans appel réseau. Sur une instance sans le verrou, `unknown`.

Valeurs de départ, à ajuster sur le Pi : `CAMERA_POLL_S` = 1 s, `CAMERA_STALE_S` = 5 s, `CAMERA_GRACE_S` = 15 s, `PRELOAD_RETRY_S` = 30 s, `GO2RTC_TIMEOUT_S` = 1 s.

### Effets sur le lot 4

- **Démarrage** (`is_ready`) : `standby` compte comme prête (D61 : en caméra à la demande, elle n'est vérifiée qu'à l'ouverture du live).
- **Panne acceptée** : refusée sauf `failed` (inchangé) ; effacée quand la caméra redevient `ok` (pas sur `standby`).
- `CameraOut.status` devient un `CameraStatus` ; la sonde simulée par fichier (`SimulatedCameraProbe`) disparaît : en simulation aussi, l'état vient de go2rtc (voir « Sur le PC »).

## Jour / Nuit

- **Réglage** `Preferences.day_night` (`DayNight` : `day`, `night` ; défaut `day`), par `PATCH /api/preferences` comme les autres ; migration de `preferences`. Une énumération plutôt qu'un booléen : la V2 pourra ajouter `auto`.
- **Filtre IR-Cut** : interface `IrCutFilter.apply(day_night)` ; version réelle `PinctrlIrCutFilter` (les deux seules commandes permises : `pinctrl set 17 op dl` pour la nuit, `pinctrl set 17 ip pn` pour le jour) ; version simulée qui garde la position en mémoire et l'écrit au journal. Choix par `MARMOTTE_SIMULATION`, comme les autres sondes.
- **Qui l'applique** : la boucle du web, à chaque tour, compare le réglage à la position appliquée (gardée en mémoire) et n'appelle `pinctrl` qu'en cas d'écart. Au démarrage du web, la position est inconnue : le premier tour applique le réglage. Un échec est écrit au journal (avec `LogLimiter`) et retenté au tour suivant. La broche garde sa position si le web s'arrête.
- **Au démarrage du Pi** : `gpio=17=ip,pn` dans `config.txt` met le filtre en position jour, jusqu'au premier tour du web.
- **Noir et blanc** : `StateOut.camera.day_night` porte le réglage ; l'écran du live applique `filter: grayscale(1)` la nuit. go2rtc n'est jamais touché.

## Le relais (`POST /api/live/offer`)

- Vue **asynchrone** django-ninja ; corps `{"sdp": "<offre>"}` ; réponse 200 `{"sdp": "<réponse>", "video": true|false}`.
- Le web transmet l'offre à go2rtc (`POST /api/webrtc?src=baby`, JSON) et renvoie sa réponse. Délai `LIVE_OFFER_TIMEOUT_S` (20 s) : go2rtc ne répond qu'une fois les sources lancées, ce qui prend quelques secondes en caméra à la demande.
- **Son seul** (D111) : si la caméra ne démarre pas, go2rtc rend quand même une réponse, avec le son seul. Le relais regarde si la réponse contient une piste vidéo active :
  - sans vidéo, il **redemande une fois** après `LIVE_RETRY_DELAY_S` (environ 1,5 s, plus que `#killtimeout`) : une réouverture rapide trouve alors la caméra libérée ; la première session, jamais connectée, est abandonnée par go2rtc à l'expiration de sa connexion ;
  - toujours sans vidéo, il rend la réponse avec `"video": false` : l'app ouvre le son et affiche « Caméra indisponible, son seul » ; en caméra à la demande, la caméra passe `failed` (ouverture sans image).
- Erreurs (codes lisibles par l'app, `ErrorOut`) : 503 `live_unavailable` (go2rtc injoignable, trop lent, ou aucune piste, ni image ni son) ; 422 pour un corps invalide.
- Ouvert dans tous les modes. **Sans protection jusqu'au lot 8**, comme le reste de l'API.
- Le relais ne voit que la négociation ; l'image et le son vont directement de go2rtc au téléphone.

> **Amendé le 2026-12-04** (décision de l'auteur, après un essai dans Firefox) : ce qui précède sur la seconde demande du relais est remplacé. Le relais n'envoie **chaque offre à go2rtc qu'une seule fois** (`LIVE_RETRY_DELAY_S` disparaît). Raison, vérifiée avec les journaux de go2rtc et de pion : poster deux fois la même offre fait tenir à go2rtc 1.9.15 deux sessions WebRTC avec les mêmes identifiants ICE du navigateur sur le même port UDP (8555) ; la session que personne ne répond résout le candidat mDNS du navigateur et prend son adresse dans la table de pion/ice (le dernier arrivé l'emporte), les vérifications de consentement du navigateur sont rejetées et le live meurt vers +30 s.
>
> **La nouvelle tentative est l'affaire du client** : quand `video` est faux au premier essai, la page d'essai (et l'app du lot 6) ferme sa `RTCPeerConnection`, attend 1,5 s (plus que `#killtimeout`) et en ouvre une neuve, **une seule fois** ; un second `video: false` donne « Caméra indisponible, son seul », avec le son. Le relais ne note plus aucun échec (`note_opening` disparaît) : une ouverture ratée n'est notée que par la règle du surveillant (un spectateur présent depuis `CAMERA_STALE_S` sans image récente), si bien qu'une réouverture rapide en caméra à la demande, quand la caméra n'est pas encore libérée, ne montre jamais de panne. Cas nouveau, la **piste vidéo coincée** : quand la caméra tombe alors que go2rtc fait tourner encore sa source vidéo (caméra permanente, ou un autre spectateur présent), go2rtc garde le producteur mort dans sa boucle de reconnexion et répond quand même par une piste vidéo `sendonly` ; le surveillant (`video_stuck()` : source qui tourne et caméra `failed`) fait alors répondre `video: false` au relais. Voir `docs/features/live.md`.

## Page d'essai (`/live-test/`)

Servie quand `MARMOTTE_LIVE_TEST_PAGE=true` (404 sinon), fichiers écrits à la main sans étape de construction, comme `/push-test/` (`marmotte/live/live_test/`). Elle :

- ouvre le live au toucher d'un bouton (le son ne démarre qu'après un geste, sur iPhone), avec `playsinline` ;
- affiche le temps entre le toucher et la première image (mesure du délai d'ouverture, D61) ;
- suit l'état par le flux SSE : mode, état de la caméra, Jour / Nuit ; applique `grayscale(1)` la nuit ;
- propose l'interrupteur Jour / Nuit et la caméra à la demande (`PATCH /api/preferences`) ;
- affiche « Caméra indisponible, son seul » quand la réponse dit `"video": false`, et les refus du relais en clair ; un bouton pour rouvrir le live.

Sur le Pi de dev, elle est servie en HTTPS par l'installation du lot 3 (uvicorn sur le port 8443, certificat obtenu à la main) ; le module `srtp` de go2rtc, qui prendrait aussi le 8443, est retiré par `app.modules`.

## Sur le PC

- **go2rtc tourne aussi sur le PC** : `just go2rtc` télécharge go2rtc 1.9.15 (amd64, empreinte vérifiée) dans `backend/.data/bin/` au premier lancement, copie `system/go2rtc/go2rtc.dev.yaml` dans `backend/.data/` (go2rtc réécrit sa configuration quand le préchargement change : le fichier suivi par Git reste propre), puis le lance avec cette copie. ffmpeg (avec libx264) devient un prérequis du PC.
- **Fausse caméra** (`marmotte/live/fake_camera.py`, sans Django, lancée par go2rtc en `exec:`) : une mire animée (ffmpeg `testsrc2`, H.264 `baseline`, 25 i/s, au rythme réel) sur sa sortie. Elle lit le fichier de simulation du même `RUN_DIR` que les services : `camera` à `failed`, elle s'arrête (ou ne démarre pas), comme une caméra débranchée ; go2rtc la relance selon son propre rythme. `simulate camera ok|failed` garde donc son sens, mais passe par le même chemin que sur le Pi. La recette `just go2rtc` lui transmet `RUN_DIR`.
- **Son d'essai** : un bip régulier généré par ffmpeg (pas de micro sur le PC).
- **Filtre IR-Cut** simulé (journal). La mire reste en couleur ; la page d'essai la passe en gris la nuit.
- Sans go2rtc lancé, la caméra du PC est `failed` (le démarrage simulé attend donc 2 min) : le parcours du lot 4 dans `docs/features/modes-et-etat.md` ajoute ce terminal.

## Début du script de préparation (`system/`)

`system/prepare-pi.sh`, lancé avec `sudo` sur le Pi, **relançable sans risque** (chaque étape vérifie avant d'agir), et une recette `just prepare-pi <hôte> <clé ssh>` qui envoie `system/` et le lance. Il installe ce dont le live a besoin :

- `ffmpeg` (`apt-get install --no-upgrade`, D71) ;
- go2rtc 1.9.15 arm64 dans `/usr/local/bin/go2rtc`, empreinte vérifiée, remplacé seulement si l'empreinte diffère ;
- les lignes de `/boot/firmware/config.txt` (`dtparam=i2s=on`, `dtoverlay=googlevoicehat-soundcard`, `gpio=17=ip,pn`), ajoutées si absentes ; le script dit quand un redémarrage est nécessaire ;
- `/etc/asound.conf` : `dsnoop` sur la carte désignée par son nom (`hw:CARD=sndrpigooglevoi,DEV=0`), avec `ipc_gid audio` et `ipc_perm 0660`, car go2rtc et la détection tournent sous deux utilisateurs différents et partagent la mémoire de `dsnoop` ;
- un utilisateur système `go2rtc` (groupes `video`, `audio`), sa configuration dans `/var/lib/go2rtc/go2rtc.yaml` (où il peut écrire) et un service systemd `go2rtc.service` (`Restart=always`).

Le reste du script (nos trois services, l'utilisateur de Marmotte, les droits sur le GPIO, NetworkManager, l'image) vient au lot 11. Le web, la détection et les notifications restent lancés à la main sur le Pi de dev, comme aux lots 3 et 4.

## API et état

| Changement | Détail |
|---|---|
| `POST /api/live/offer` | Nouveau (relais) |
| `PATCH /api/preferences` | Nouveau champ `day_night` |
| `StateOut.camera` | `status` en `CameraStatus` (`standby` en plus) ; nouveau `day_night` |
| `RefusalCode` | `live_unavailable` |

Le flux SSE envoie un message quand `camera.status` ou `camera.day_night` change (comparaison d'état du lot 4, rien à ajouter).

## Réglages de l'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `MARMOTTE_GO2RTC_URL` | `http://127.0.0.1:1984` | API de go2rtc |
| `MARMOTTE_LIVE_TEST_PAGE` | `false` | Page `/live-test/` |

## Journal

INFO à chaque changement d'état de la caméra (`Camera ok`, `Camera failed: no image for 5 s`, `Camera standby`…), à chaque correction du préchargement et à chaque position du filtre appliquée ; WARNING pour un refus du relais ; ERROR (limité) pour un `pinctrl` qui échoue. Un tour sans changement n'écrit rien.

## Tests automatiques

- **Surveillance** : table de cas avec un go2rtc simulé (`httpx.MockTransport`) et une horloge injectée : permanente (octets qui montent, figés, go2rtc injoignable, période de grâce), à la demande (veille, spectateur avec ou sans images, spectateur parti avant 5 s, ouverture sans image qui reste `failed` après la fermeture puis image reçue), correction et relance du préchargement (rythme compris), instance sans verrou.
- **Relais** : réponse avec vidéo transmise ; réponse sans vidéo puis avec vidéo à la seconde demande ; deux réponses sans vidéo (`"video": false`, et `failed` à la demande) ; go2rtc injoignable, trop lent, en erreur ; corps invalide. *Amendé le 2026-12-04 : une seule offre envoyée par appel ; plus de seconde demande ; piste coincée (`video: false`) ; plus de `failed` noté par le relais.*
- **Filtre** : seules les deux commandes permises sont lancées (jamais `op dh`) ; la boucle n'applique qu'en cas d'écart, applique au premier tour, retente après un échec.
- **Réglages et état** : `day_night` (PATCH, valeur refusée), `StateOut.camera`, `is_ready` avec `standby`, panne acceptée effacée sur `ok` seulement.
- **Page d'essai** : 404 sans le réglage, 200 avec.
- **Fausse caméra** : s'arrête quand la simulation dit `failed`, ne démarre pas si elle le dit déjà ; la commande de l'encodeur est injectée, la CI n'a pas besoin de ffmpeg.
- **Matériel** (marqués `hardware`, sur le Pi) : la caméra est listée par `rpicam-hello --list-cameras` ; `pinctrl` met et relâche GPIO 17 (relu par `pinctrl get 17`) ; go2rtc répond et la source vidéo produit des octets.
- Aucun test n'attend vraiment 5, 15 ou 30 s.

## Livrable sur le vrai matériel

Procédure dans un runbook (`docs/runbooks/tester-le-live-sur-le-pi.md`), résultats dans `docs/plans/resultats-tests-prealables.md` (section « Lot 5 ») :

1. préparation par `just prepare-pi`, puis redémarrage si demandé ; go2rtc tourne sous son utilisateur, la détection lit toujours le micro (partage `dsnoop` entre deux utilisateurs) ;
2. **délai** : chronomètre filmé devant la caméra, sur l'iPhone (Safari) et l'Android (Chrome) en même temps : moins d'une seconde, son compris et synchronisé ;
3. **son** : canal gauche seul, niveau comparé au lot 0 ;
4. **Jour / Nuit** dans une pièce sombre : le filtre bascule, la page passe en noir et blanc aussitôt, le live ne se coupe pas ;
5. **caméra à la demande** : veille sans spectateur (pas d'avertissement), délai d'ouverture mesuré, extinction quand le dernier téléphone part, fermeture puis réouverture aussitôt (l'image revient, pas de panne) ;
6. **panne** : go2rtc arrêté (`systemctl stop go2rtc`) donne `failed`, son retour `ok` ; démarrage du Pi caméra débranchée **hors tension** (jamais de nappe débranchée sous tension) : mise en place avec la caméra en panne au bout de 2 min, et le live s'ouvre **avec le son seul** et le message ;
7. **ports** : depuis un autre appareil du réseau, seul 8555 répond (1984 et 8554 fermés) ; aucune connexion vers internet pendant le live (capture rapide) ;
8. **première image** : temps relevé à l'ouverture depuis une caméra permanente (avec `--intra 50`, jusqu'à 2 s d'attente de l'image complète suivante) ; `--intra 25` à essayer si l'ouverture paraît lente.

## Documentation à mettre à jour

- `docs/features/live.md` (nouvelle, skill `write-doc`) : chaîne, états de la caméra, Jour / Nuit, relais, page d'essai, PC, script, limites.
- `docs/features/modes-et-etat.md` : `CameraStatus`, `standby` au démarrage, go2rtc dans la simulation et le parcours.
- `docs/runbooks/tester-le-live-sur-le-pi.md` (nouveau).
- `docs/technique/choix-techniques-et-architecture.md`, § 7.1 à 7.3 (mentions datées) : Jour / Nuit à la main et noir et blanc par l'app, flux `baby`, `--flush`, `pan`, `ice_servers: []`, modules et chemins permis, préchargement piloté par l'API, utilisateur `go2rtc`, droits de `dsnoop`.
- `docs/fonctionnel/specs-fonctionnelles.md`, F-28 (mention datée : Jour / Nuit à la main, noir et blanc la nuit par l'app, automatique en V2).
- `docs/plans/resultats-tests-prealables.md` : section « Lot 5 » ; ligne « Live sur Brave (iPhone) » close (D84).
- `docs/plans/2026-11-19-plan-directeur-v1.md` (§ 3, plan du lot 5), `CLAUDE.md` (commandes `just go2rtc` et `just prepare-pi`, variables, ffmpeg sur le PC), `backend/README.md`, `backend/.env.example`.

## Laissé au constructeur

- Le découpage exact en fichiers dans `marmotte/live/` et les retouches de `marmotte/status/`, selon les règles de `CLAUDE.md`.
- Les clés exactes de go2rtc 1.9.15 (`app.modules`, `api.allow_paths`, `exec.allow_paths`) et le format exact de `/api/streams` et `/api/preload`, à vérifier sur la version installée.
- Les valeurs de `CAMERA_*`, `PRELOAD_RETRY_S`, `#killtimeout` et `--intra`, à ajuster sur le Pi.
- Le détail de la page d'essai et de la mire (horloge incrustée, bip synchronisé à un flash…).
- La façon dont `just go2rtc` trouve `RUN_DIR` et le chemin du dépôt (go2rtc lit les variables d'environnement dans sa configuration).
- La façon de reconnaître une piste vidéo active dans la réponse SDP de go2rtc (à relever sur une vraie réponse, caméra en marche et en panne).
- Les droits de `pinctrl` sur le Pi de dev (groupe `gpio`), vérifiés sur place.

## Reports et risques connus

- **Relais sans protection jusqu'au lot 8** : n'importe qui sur le réseau local peut ouvrir le live (et changer Jour / Nuit). À ajouter à l'entrée 13 du backlog.
- **Changement d'IP en pleine sieste** (lu dans le code de go2rtc, non reproduit) : avec `listen: ":8555"`, les sockets UDP sont ouverts une fois par adresse au démarrage de go2rtc ; après un changement d'IP, l'UDP ne marche plus jusqu'à une relance (TCP continue). Pistes pour le lot 7 : `":8555/tcp"` et des ports UDP aléatoires bornés, ou une relance de go2rtc à chaque changement d'adresse. Nouvelle entrée du backlog.
- **`rpicam-vid` figé** : go2rtc ne le voit pas (lecture sans délai d'attente) ; la surveillance l'affiche `failed`, la relance attend le lot 10. Nouvelle entrée du backlog.
- **ICE sans STUN** : le téléphone, côté Safari, masque ses propres adresses ; la connexion doit passer par les adresses du Pi (candidats découverts en chemin). À confirmer au livrable ; sinon, un STUN **local** (celui que go2rtc répond sur son port 8555) ou un candidat fixe, jamais un STUN externe.
- **Session abandonnée** : quand le relais redemande (réponse sans vidéo), la première session reste chez go2rtc jusqu'à l'expiration de sa connexion jamais établie ; en caméra à la demande, elle garde le son allumé quelques secondes de plus. Sans gravité ; à observer au livrable. *Amendé le 2026-12-04 : sans objet, le relais n'envoie plus chaque offre qu'une fois (voir « Le relais »), aucune session n'est abandonnée.* *Amendé le 2026-12-07 : cet amendement est faux pour la nouvelle tentative du client. Le relais n'envoie bien chaque offre qu'une fois, mais la première tentative est abandonnée par la page, qui ferme sa connexion avant que le navigateur ne l'établisse : go2rtc la garde environ 30 s (expiration d'ICE, 5 s de pion puis 25 s). Elle est sans gravité, car elle a ses propres identifiants ICE (ce que la double offre du 2026-12-04 n'avait pas) et elle n'est pas comptée comme spectateur (voir l'amendement du 2026-12-07 de « La caméra »).*
- **`dsnoop` entre deux utilisateurs** : sans `ipc_gid` et `ipc_perm`, le second lecteur échoue. Vérifié au livrable.
- **go2rtc 1.10.0** (sortie le 2026-11-29, gros changements du WebRTC) : passage à évaluer plus tard, avec un nouvel essai d'endurance.
- **La nuit, le flux brut est rose** : tout autre lecteur que nos écrans (aucun prévu) le verrait ainsi.
