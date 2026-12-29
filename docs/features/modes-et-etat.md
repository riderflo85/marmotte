# Fonction : modes, état du babyphone et simulation

Dernière vérification : 2026-12-07 · 0fe40fb ; parties de l'appairage : 2026-12-24 · b5a7d2c ; parties du lot 10 : 2026-12-29 · 9ef174f

## Résumé

Le cœur de `marmotte-web` (lot 4) garde le mode du babyphone et le dit à l'app : démarrage, mise en place, compte à rebours, Sieste, Surveillance silencieuse, Maintenance. Il teste le micro (sans personne, puis avec un bruit du parent), signale les pannes du micro et de la caméra, porte les réglages et les destinataires des alertes, et pousse l'état complet vers l'app par SSE. La détection suit le vrai mode et les réglages, et une Sieste en cours continue sans le web. Tout fonctionne en simulation sur le PC, sans caméra ni réseau réels (depuis le lot 5, la caméra simulée est la fausse caméra d'un vrai go2rtc : voir `docs/features/live.md`).

## Contexte

Les parents doivent toujours savoir dans quel mode est le babyphone et s'il peut les prévenir. L'anti-objectif du lot est qu'un arrêt ou un plantage du web coupe les alertes, ou rejoue un compte à rebours pendant une Sieste. D'où le partage retenu (approche A, D95) : **la base garde le mode, les réglages et les destinataires, et seul le web les écrit** ; la détection les relit chaque seconde et calcule le mode elle-même avec la même fonction pure, `effective_mode`. Ce qui change sans arrêt (niveau du micro, signes de vie) passe par un petit fichier en mémoire vive et n'est jamais écrit sur la carte SD.

Les décisions viennent de la conception du lot (D100 à D108, P74, D88 complété) ; elles sont reportées dans les specs (F-08, F-11 à F-14, F-32 à F-35, F-56 à F-60). Le détail de la conception est dans `docs/plans/2026-11-30-lot-4-web-socle-design.md`.

Ce que le lot 4 ne fait pas : les écrans de l'app (lot 6), la vraie caméra (faite au lot 5 : `docs/features/live.md`), le vrai état du réseau (lot 9 : `docs/features/reseau.md`), la relance des services en panne et la notification « IA en panne » (lot 10), les services systemd (lot 9), la protection de l'API par la clé d'appareil (lot 8), l'entrée en Maintenance par une mise à jour (lot 11), le capteur de température (lot 10). Le réseau était simulé à ce lot ; la caméra l'était au lot 4, et vient de go2rtc depuis le lot 5.

*Amendé le 2026-12-29 (lot 10)* : les pannes sont surveillées, réparées et notifiées (`docs/features/surveillance.md`), et le capteur est lu (`docs/features/temperature.md`).

*Amendé le 2026-12-24 (lot 8)* : l'API demande la clé d'un appareil appairé, les écritures viennent de la même origine, et les destinataires sont les appareils du nid (`docs/features/appairage.md`).

## Architecture

```mermaid
flowchart TD
    subgraph Detection["marmotte-detection"]
        MIC["Boucle du micro"]
        READER["Fil de lecture<br/>toutes les secondes"]
    end
    subgraph Web["marmotte-web"]
        API["API ninja<br/>modes, réglages, destinataires"]
        LOOP["Boucle du web<br/>toutes les 0,5 s"]
        SSE["GET /api/state/events<br/>SSE"]
    end
    LIVE[("RUN_DIR/detection.json<br/>mémoire vive")]
    DB[("SQLite<br/>ModeState, Preferences, Phone")]
    QUEUE[("File d'envoi<br/>Notification, Delivery")]
    APP["App des parents"]
    MIC -- "chaque pas" --> LIVE
    READER -- "lit" --> DB
    READER -- "instantané en mémoire" --> MIC
    API -- "écrit" --> DB
    API -- "met en file" --> QUEUE
    LOOP -- "lit" --> LIVE
    LOOP -- "lit et écrit" --> DB
    LOOP -- "met en file" --> QUEUE
    LOOP -- "état" --> SSE
    SSE --> APP
```

*Seul le web écrit en base ; la détection lit, et écrit seulement son fichier d'état en mémoire vive ; les messages passent par la file d'envoi du lot 3.*

Le code est réparti ainsi :

- `marmotte/modes/` : `ModeState` (une ligne), `utils/machine.py` (`effective_mode`, sans Django), `utils/actions.py` (lancer, terminer, démarrage, Maintenance), API `/api/modes/…`.
- `marmotte/preferences/` : `Preferences` (une ligne) et l'API `/api/preferences`.
- `marmotte/status/` : l'état complet (`StateOut`), le micro (`utils/mic.py`, `mic_test.py`, `mic_incidents.py`), les sondes caméra et réseau (`probes.py` ; la sonde de caméra est le `CameraWatcher` du module `live`), la boucle du web (`web_loop.py`, `loop_task.py`), le flux SSE (`stream.py`, `views/events.py`) et les routes `/api/state`, `/api/mic-test`, `/api/camera/…`.
- `marmotte/live/` (lot 5) : la caméra (`CameraStatus`, `CameraWatcher`, go2rtc), le filtre Jour / Nuit et le relais du live : `docs/features/live.md`.
- `marmotte/phones/` : les règles des destinataires (`utils/recipients.py`) et l'API `/api/phones`.
- `marmotte/common/` (sans Django) : `boot.py` (horloge du démarrage), `live_status.py` (fichier en direct), `simulation.py`, `files.py`, `log_limit.py`, `enums.py`.
- `marmotte/detection/mode_reader.py` et `live_writer.py` : le côté détection. `marmotte/base/utils/lifespan.py`, `errors.py` et `marmotte/asgi.py` : le cycle de vie du serveur et les refus ; `marmotte/base/management/commands/simulate.py` : la simulation.

## Flux / Comportement

### Les modes

Deux notions séparées. Le **service** (`Service` : `none`, `sieste`, `silent`) est ce que les parents ont lancé ; il est gardé en base et survit à un redémarrage. Le **mode** (`Mode`) est ce que fait le babyphone maintenant, calculé à partir du service, de l'identifiant du démarrage et du temps écoulé depuis l'allumage :

| Mode | Sens |
|---|---|
| `starting` | Démarrage : attente du réseau, de la caméra et du micro, 2 min au plus |
| `setup` | Mise en place : rien n'est en service, le babyphone attend un parent |
| `countdown` | Compte à rebours de la Sieste : pas encore d'alerte |
| `sieste` | Sieste : **seul mode qui envoie des alertes** de pleur |
| `silent` | Surveillance silencieuse : aucune alerte, sans durée (D108) |
| `maintenance` | Mise à jour en cours (lot 11) : aucune alerte |

`effective_mode(state, boot)` (`modes/utils/machine.py`) applique ces règles, dans l'ordre :

1. Le drapeau `maintenance` l'emporte : `maintenance`.
2. Le démarrage courant n'est pas encore fait par le web (`ModeState.boot_id` diffère de l'identifiant du démarrage) : service `silent` → `silent` tout de suite (D106) ; service `sieste` et temps écoulé depuis l'allumage d'au moins `STARTUP_MAX_S` + `countdown_s` (120 s + 30 s par défaut), où `countdown_s` est la durée du compte à rebours du dernier lancement, gardée dans la ligne → `sieste` (le web n'est jamais venu : la détection reprend seule la Sieste) ; sinon `starting`.
3. Démarrage fait : `none` → `setup` ; `silent` → `silent` ; `sieste` → `countdown` tant que `uptime_s` est avant `countdown_ends_at_s`, puis `sieste`.

```mermaid
stateDiagram-v2
    [*] --> starting : allumage
    starting --> setup : prêt ou 2 min, rien en service
    starting --> countdown : prêt ou 2 min, Sieste en service
    starting --> silent : Surveillance en service, reprise immédiate
    starting --> sieste : la détection seule, Sieste en service, à 2 min 30
    setup --> countdown : lancer la sieste
    setup --> silent : lancer la surveillance
    countdown --> sieste : fin du compte à rebours
    countdown --> silent : lancer la surveillance
    sieste --> silent : lancer la surveillance
    silent --> countdown : lancer la sieste
    countdown --> setup : terminer
    sieste --> setup : terminer
    silent --> setup : terminer
    setup --> maintenance : mise à jour, lot 11
    silent --> maintenance : mise à jour, lot 11
    maintenance --> setup : fin de la mise à jour, lot 11
    maintenance --> silent : fin de la mise à jour, lot 11
```

*Les transitions des modes. Lancer un mode ou terminer pendant `starting` est permis et compte comme le démarrage (voir plus bas). À la fin de la Maintenance, le service gardé reprend (`leave_maintenance()`, lot 11).*

Les actions des parents (`modes/utils/actions.py`) sont chacune une transaction qui écrit la ligne `ModeState` et met en file le message **ensemble** : jamais un mode sans son message, ni un message sans son mode. La ligne est relue dans la transaction (la base ouvre ses transactions en `BEGIN IMMEDIATE`), donc rien ne s'intercale entre le calcul du mode, le contrôle des refus et l'écriture.

| Action | Écrit | Refusée (code) si | Message |
|---|---|---|---|
| Lancer la Sieste | `service=sieste`, `boot_id` courant, `countdown_s` (celui du corps, sinon le réglage), fin du compte à rebours = `uptime_s` + `countdown_s` | `maintenance` ; `already_running` (`countdown` ou `sieste`) ; `setup_network` (Wi-Fi de configuration ouvert, lot 9 ; vu sur le Pi le 2026-12-27) ; `mic_not_ok` (le micro n'est pas `ok`) ; `no_recipient` ou `no_valid_recipient` | « Sieste lancée » |
| Lancer la Surveillance | `service=silent`, fin vidée, `boot_id` courant | `maintenance` ; `already_running` (`silent`) ; `no_recipient` ou `no_valid_recipient` | « Surveillance silencieuse » |
| Terminer | `service=none`, fin vidée | `maintenance` ; `not_in_service` | « Sieste terminée » ou « Surveillance terminée » |

Les refus sont contrôlés dans cet ordre, et rien n'est écrit ni mis en file quand l'un d'eux tombe. Passer de la Sieste à la Surveillance, ou l'inverse, est permis sans passer par « Terminer ». La Surveillance ne dépend pas du micro : un micro en panne ne l'empêche pas, et c'est la boucle du web qui envoie alors « Micro en panne ». Terminer est possible pendant le compte à rebours.

**Pendant `starting`.** Lancer un mode ou terminer compte comme le démarrage : le parent est connecté, donc le réseau marche. Le démarrage est marqué fait (`boot_id`), l'indicateur « Micro en panne déjà envoyé » est remis à zéro, et la boucle du web n'a plus rien à faire pour ce démarrage. « Terminer » pendant `starting` (le service d'avant l'arrêt était en cours) donne `setup` tout de suite ; sans service, il est refusé (`not_in_service`).

**Maintenance.** Aucune route publique n'y entre au lot 4 : `enter_maintenance()` et `leave_maintenance()` sont des fonctions pour le lot 11, qui n'envoient aucun message. `enter_maintenance()` est refusée (code `sieste_running`, F-53) dès qu'une Sieste est en service, quel que soit le mode : pendant le compte à rebours et la Sieste, et aussi pendant `starting` quand la Sieste attend sa reprise après un redémarrage. Si le Pi redémarre pendant une Maintenance, le démarrage ne met aucun message en file (voir « Le démarrage »).

### L'horloge du démarrage

Le Pi n'a pas d'horloge qui garde l'heure éteint : son heure est fausse jusqu'à la synchronisation par internet, puis elle saute. Les délais du lot (attente de 2 min, compte à rebours, fenêtre du test du micro, fraîcheur du fichier en direct) se mesurent donc avec le temps écoulé depuis l'allumage (`time.clock_gettime(time.CLOCK_BOOTTIME)`), que l'heure du jour ne fait pas bouger et qui est le même pour tous les processus. L'heure du jour ne sert qu'aux textes (`HH:MM`).

`BootClock.read()` rend un `BootReading(boot_id, uptime_s)`. `SystemBootClock` lit `/proc/sys/kernel/random/boot_id` (un identifiant tiré au hasard à chaque allumage, lu une fois) ; `SimulatedBootClock` lit l'identifiant et l'instant du « démarrage » dans `RUN_DIR/simulation.json` à chaque lecture. Un délai écrit en base est toujours accompagné de l'identifiant du démarrage dont il date : ces délais ne survivent pas à un redémarrage, et n'en ont pas besoin.

### Le démarrage

À chaque tour, la boucle du web regarde si le démarrage courant est fait (`ModeState.boot_id` égal à l'identifiant du démarrage). Sinon, elle attend que **le micro, la caméra et le réseau soient `ok`** (une caméra à la demande en veille, `standby`, compte comme prête : elle n'est vérifiée qu'à l'ouverture du live), ou que l'attente soit finie, puis `start_boot` fait, dans une transaction, selon le service gardé :

| Service | Ce qui est fait | Message |
|---|---|---|
| `sieste` | Le compte à rebours repart, avec le réglage `countdown_s` (qui devient la durée gardée dans la ligne) : fin = `min(uptime_s + countdown_s, 120 + durée gardée avant)`, la durée gardée étant celle du lancement d'avant l'arrêt, lue avant d'être remplacée | « Babyphone redémarré » (« Sieste reprise, alertes actives à HH:MM ») si le micro est `ok` ; sinon « Micro en panne » seul, jamais un « alertes actives » faux |
| `silent` | Le mode était déjà `silent` | « Babyphone démarré en Surveillance », puis « Micro en panne » si le micro n'est pas `ok` |
| `none` | Rien : le mode devient `setup` | aucun |

*Amendé le 2026-12-29 (lot 10)* : passé **120 s** (`STARTUP_MAX_S`) depuis l'allumage, l'attente finit à la première de ces situations : la détection en panne depuis 40 s ; la détection en marche et le micro jugé ; 60 s après le plus tard des 120 s et du premier tour du web. Si la détection ne tourne pas, « Détection en panne » remplace « Micro en panne » dans le tableau ci-dessus. Les annonces de panne (`detection_notice`, `sending_notice`, `camera_notice`) sont aussi remises à zéro.

Dans tous les cas, `boot_id` prend la valeur du démarrage courant et l'indicateur « Micro en panne déjà envoyé » est remis à zéro (puis posé si « Micro en panne » vient de partir). Le plafond `120 + durée gardée` sur la fin du compte à rebours est le moment où la détection reprend seule la Sieste, avec la durée que la ligne garde : celle du lancement d'avant l'arrêt, qui n'est pas forcément le réglage d'aujourd'hui (un lancement peut la fixer à 10 s, et le réglage peut avoir changé depuis). Un web en retard ne remet donc pas en compte à rebours une Sieste déjà reprise. La ligne garde ensuite le réglage, pour le prochain redémarrage.

**Pendant une Maintenance** (le drapeau est posé quand le Pi redémarre après une mise à jour), `start_boot` marque le démarrage, remet à zéro l'indicateur « Micro en panne déjà envoyé » et reprend le service dans la ligne (le compte à rebours repart), mais ne met aucun message en file : ni « Babyphone redémarré », ni « Babyphone démarré en Surveillance », ni « Micro en panne ». La mise à jour tient ce moment ; si le micro reste en panne, la boucle du web l'annonce à son tour, comme pour n'importe quel incident.

**Si le web ne démarre jamais** et qu'une Sieste était en service avant l'arrêt : la détection, qui calcule le même mode, passe seule en Sieste à 2 min 30 après l'allumage (avec la durée de 30 s gardée dans la ligne, celle du dernier lancement) ; une Surveillance est reprise tout de suite, et sans rien en service le mode reste `starting` (aucune alerte) tant que le web ne vient pas. Aucun message ne part alors, puisque c'est le web qui les écrit. **Si le web redémarre pendant le même démarrage du Pi**, rien ne change : le démarrage est déjà marqué, ni nouveau compte à rebours ni message.

Ordre des envois : le service de notifications réserve d'abord les livraisons d'urgence haute (`utils/processing.py`, lot 3). Après un redémarrage en Surveillance avec un micro mort, « Micro en panne » peut donc arriver juste avant « Babyphone démarré en Surveillance ».

### Le fichier en direct

La détection réécrit, à chaque pas de son (0,4875 s), `RUN_DIR/detection.json` (`LiveStatusWriter.on_hop`, appelé par `run` après chaque pas) :

```json
{"pid": 1234, "boot_id": "…", "uptime_s": 812.4, "listening_s": 95.1, "level_db": -61.8, "floor_db": -63.0,
 "mic_silent": false, "recent": [[808.0, -62.1], [808.5, -61.9]]}
```

- `listening_s` : secondes d'écoute depuis le premier pas de la détection ; `recent` : les pas des 6 dernières secondes, `(uptime_s, level_db)`. Quand l'identifiant du démarrage change (un redémarrage simulé, `simulate reboot`), l'historique et le temps d'écoute repartent de zéro : le fichier ne mêle jamais deux démarrages, et la détection n'a pas besoin d'être relancée.
- **Écriture atomique** (fichier temporaire du même dossier, puis `os.replace`, avec le pid et l'identifiant du fil dans son nom : deux fils d'un même processus ne partagent jamais le fichier) : le lecteur ne voit jamais un fichier à moitié écrit.
- **Fraîcheur** (`fresh_live_status`) : un fichier d'un autre démarrage, ou plus vieux que 3 s (sur l'horloge du démarrage), veut dire que la détection ne tourne pas. Absent, abîmé ou incomplet : `None`.

Le **dossier d'exécution** `RUN_DIR` (`MARMOTTE_RUN_DIR`) est en mémoire vive : par défaut `/run/marmotte` dès qu'il existe (sur le Pi, créé à chaque allumage, lot 9), sinon `$XDG_RUNTIME_DIR/marmotte` (sur Linux, par utilisateur), sinon `DATA_DIR/run`. Il porte aussi `simulation.json` et le verrou de la boucle du web.

### Le micro, les tests et les pannes

**État du micro** (`mic_status`, calculé par le web) :

| Valeur | Quand |
|---|---|
| `ok` | Fichier frais, au moins 2 s d'écoute, **et tous les pas des 2 dernières secondes au-dessus de -100 dBFS**, sans test avec un bruit raté |
| `silent` | Fichier frais, `mic_silent` vrai (10 s de silence numérique parfait, `MicHealth` du lot 2) |
| `test_failed` | Le dernier test avec un bruit a échoué (`ModeState.mic_test_failed`) : prime sur le reste |
| `unknown` | Pas de fichier frais (détection arrêtée ou qui vient de démarrer), ou signal ni franc ni muet |

Le seuil de -100 dBFS (`MIC_SIGNAL_DB`, dans `common/live_status.py`) est le même pour la santé du micro de la détection et pour l'état du micro du web : ils ne peuvent pas dériver. L'état `ok` demande une **preuve** que le micro marche, pas seulement l'absence de 10 s de silence : un micro débranché n'est jamais `ok`, même juste après un redémarrage de la détection. **Panne** : `silent` ou `test_failed`. La Sieste ne se lance que si le micro est `ok` (`mic_not_ok` sinon, `unknown` compris) ; pour les incidents suivis par la boucle du web (« Micro en panne »), `unknown` n'est pas une panne. Exception : à la fin de l'attente du démarrage, `start_boot` annonce « Micro en panne » dès que le micro n'est pas `ok`, `unknown` compris.

**Test sans personne** (D102) : c'est l'état ci-dessus, en continu. Au démarrage, l'attente demande un micro `ok`.

**Test avec un bruit du parent** (`MicTester`, `status/utils/mic_test.py`) : 5 s (`MIC_TEST_DURATION_S`) pendant lesquelles le micro doit entendre un son d'au moins 12 dB (`MIC_TEST_MARGIN_DB`) au-dessus du bruit de fond relevé au début. Il n'est lancé que si la détection écoute depuis au moins 30 s (`MIC_TEST_MIN_LISTENING_S`) : pendant les 10 premières secondes, son bruit de fond prend le niveau de la pièce, puis il redescend avec une constante de 2 s, et un test lancé plus tôt comparerait les pas au bruit de fond d'une pièce bruyante et échouerait à tort. Il est alors **refusé**, pas jugé.

```mermaid
sequenceDiagram
    participant P as Parent
    participant A as API
    participant T as MicTester en mémoire
    participant L as Boucle du web
    participant F as detection.json
    P->>A: POST /api/mic-test
    A->>F: lit le fichier frais
    A->>T: start, retient l'instant, le pid et le bruit de fond
    A-->>P: 202, mic_test running
    loop pendant 5 s
        L->>T: tick, rien à rendre
        Note over F: le niveau part dans le flux SSE pour la jauge
    end
    L->>F: lit le fichier, qui atteint la fin de la fenêtre
    L->>T: tick, un pas à 12 dB au moins du fond ?
    T-->>L: passed, failed ou unavailable
    L->>L: écrit mic_test_failed en base, sauf pour unavailable
```

*Le test est lancé par l'API, suivi et jugé par la boucle du web ; son état vit dans la mémoire du web et part dans le flux SSE.*

- `POST /api/mic-test` : 202 et l'état (`mic_test.state` = `running`, `remaining_s` ; `mic.level_db` donne le niveau du son pendant le test, pour une jauge) ; 409 `test_running` si un test tourne déjà ; 503 `detection_unavailable` si la détection ne tourne pas (pas de bruit de fond à comparer) ; 503 `detection_starting` si elle écoute depuis moins de 30 s (l'app dira « patiente quelques secondes »). Les refus sont testés dans cet ordre, et un refus ne change rien (le dernier résultat reste).
- Résultat (`MicTestState`) : `passed` si le pas le plus fort vu pendant la fenêtre atteint le bruit de fond du début + 12 dB, `failed` sinon, `unavailable` dans les cas qui suivent. `failed` pose `mic_test_failed` (le micro est en panne jusqu'à un test réussi, même après un redémarrage) ; `passed` le retire ; `unavailable` ne change rien. Le dernier résultat reste affiché jusqu'au test suivant ; il est `idle` avant le premier, et après un redémarrage du web.
- **Le pas le plus fort est retenu à chaque tour de la boucle**, pas seulement lu dans le dernier fichier : l'historique du fichier ne garde que 6 s et la fenêtre en dure 5, donc un bruit des premiers instants de la fenêtre sortirait de l'historique si le résultat tardait (une boucle retardée par une base occupée) et le test échouerait à tort. Seuls comptent les pas de la fenêtre, d'un fichier du même démarrage et de la même détection.
- Le résultat est **`unavailable`, jamais `failed`**, quand la fenêtre ne peut pas être jugée : le démarrage change (redémarrage, simulé ou non), la détection redémarre pendant le test (un autre pid : son bruit de fond et son historique repartent de zéro), ou le fichier ne va pas jusqu'à la fin de la fenêtre (détection arrêtée : après quelques secondes le fichier est trop vieux).

**Incidents du micro** (`MicIncidentTracker`, appelé à chaque tour). Un incident est une panne continue pendant un même démarrage ; `ModeState.mic_failure_notified` dit que son début a été annoncé, et reste en base pour qu'un web qui redémarre ne l'annonce pas deux fois.

- Babyphone en service, micro en panne, incident pas encore annoncé : **« Micro en panne »** (urgence haute), donc aussi juste après « Surveillance silencieuse » si on la lance avec un micro déjà en panne. Rien ne part pendant `starting` ni avant que le web ait fait le démarrage (le démarrage annonce lui-même la panne : jamais « panne » puis « alertes actives »).
- Incident annoncé et micro `ok` depuis 5 s de suite (`MIC_BACK_AFTER_S`, pour ne pas sonner à chaque coupure brève) : **« Micro rétabli »**, avec le texte de la Sieste (« Les alertes fonctionnent à nouveau ») en `countdown` ou `sieste`, et « Tu peux relancer la sieste » sinon (Surveillance, ou plus rien en service : terminer ne met pas fin à l'incident). En Sieste, les alertes n'ont jamais cessé côté détection : seuls l'affichage et le message changent. La Surveillance reste en Surveillance.
- Une détection arrêtée (`unknown`) n'envoie rien au lot 4, sauf au démarrage (voir plus haut) : c'est la panne « IA » du lot 10 (F-44).

*Amendé le 2026-12-29 (lot 10)* : la détection arrêtée est notifiée (`docs/features/surveillance.md`). Elle n'envoie toujours rien au titre du micro, et « Micro rétabli » attend la fin de l'incident de la détection.

### Caméra et réseau

`CameraProbe` rend un `CameraStatus` (`ok`, `failed`, `unknown`, `standby`) et `NetworkProbe` un `ComponentStatus` (`ok`, `failed`, `unknown`).

- **La caméra** (lot 5) vient du `CameraWatcher`, une tâche du web qui interroge go2rtc chaque seconde, sur le PC comme sur le Pi (`docs/features/live.md`, section « La caméra : états et règles »). `standby` est une caméra à la demande qui dort : **une veille n'est pas une panne**, et elle compte comme prête au démarrage. Sans le verrou de la boucle (une seconde instance du web), la caméra est `unknown`. En simulation, la caméra du PC est une fausse caméra servie par go2rtc, qui suit `simulation.json` : sans `just go2rtc`, elle est `failed` et le démarrage simulé attend ses 2 minutes.
- **Le certificat** (lot 7) vient du `CertificateWatcher`, une autre tâche du web, de la même forme (`docs/features/nom-et-https.md`) ; en simulation, un faux certificat dont `manage.py simulate certificate <jours>` fixe les jours restants.
- **Le réseau** (lot 9) vient du `NetworkWatcher`, une tâche du web de la même forme (`docs/features/reseau.md`) : `status`, `link` (`ethernet`, `wifi`, `setup`, `none`), `ssid` et `band`. Le démarrage attend qu'il soit `ok`, 2 min au plus. Sur le Pi, il est lu par `nmcli` (essayé en partie sur le Pi) ; il reste `unknown` quand `nmcli` ne répond pas. Sur le Wi-Fi de configuration (`setup`), la Sieste est refusée (`setup_network`, aussi dans `sieste_blocked_by`) ; une Sieste déjà en service continue.

Une caméra en panne s'affiche et **ne bloque jamais la Sieste** (D104). `POST /api/camera/accept-failure` pose `camera_failure_accepted` (409 `camera_not_failed` si la caméra n'est pas `failed` : `standby` compris) ; la boucle du web le remet à faux dès que la caméra redevient `ok` (pas sur `standby`).

### Les réglages

`Preferences` est une seule ligne (`marmotte/preferences/`), créée par une migration de données : les services la trouvent toujours.

| Champ | Défaut | Bornes | Utilisé par |
|---|---|---|---|
| `sensitivity` | `medium` | `low`, `medium`, `high` | La détection (F-23), à chaud |
| `anti_burst_pause_s` | 60 | 30 à 600 | La détection (F-21), à chaud |
| `countdown_s` | 30 | 5 à 300 | Le lancement de la Sieste (F-11) et sa reprise après un redémarrage |
| `camera_on_demand` | `false` | | Le `CameraWatcher` et go2rtc (F-31) : la caméra ne tourne que quand un téléphone regarde |
| `day_night` | `day` | `day`, `night` | Le filtre IR-Cut, posé par la boucle du web, et le noir et blanc de l'écran (D109, lot 5) |
| `temperature_offset_c` | 0,0 | -5,0 à +5,0 | La température affichée, tout de suite (F-41, `docs/features/temperature.md`) |

`GET /api/preferences` rend les six champs ; `PATCH /api/preferences` n'écrit que les champs donnés, **refuse `null`** (422, un champ se laisse de côté pour rester tel quel) et refuse une valeur hors bornes, une sensibilité inconnue ou une valeur de `day_night` inconnue (422). Deux PATCH simultanés sur des champs différents ne s'écrasent pas.

### Les destinataires

Le modèle `Phone` (lot 3), que l'interface appelle « appareil », porte `receives_alerts`. L'appareil qui appelle est reconnu par sa clé. Les messages de mode vont à tous les destinataires (`recipients()` du lot 3), y compris l'appareil qui a fait le changement.

- `GET /api/phones` : `id`, `name`, `person_id`, `last_seen_at`, `receives_alerts`, `subscription_valid`, par `id`.
- `PATCH /api/phones/{id}` `{"receives_alerts": bool}` : un téléphone **déjà dans cet état est laissé tel quel, 200, aucun message** (retirer deux fois le même téléphone n'envoie qu'un seul « Alertes coupées ») ; `false` sur le **dernier destinataire joignable** (abonnement valide) pendant que le babyphone est en service : 409 `last_recipient` (hors service, c'est permis) ; `false` met en file « Alertes coupées » pour ce téléphone seul ; `true`, « Alertes activées ». *Amendé le 2026-12-24 (lot 8)* : un destinataire sans abonnement, ou à l'abonnement invalide, ne compte pas comme un autre destinataire, et se coupe ou se retire toujours.
- `POST /api/phones/take-alerts` (« Je prends les alertes », F-33) : l'appareil qui appelle devient le seul destinataire, dans une transaction ; chacun des autres qui l'étaient reçoit « Alertes coupées ». En service, un appareil sans abonnement valide est refusé (409 `last_recipient`) si un destinataire est joignable. Rend tous les appareils.
- `POST /api/phones/{id}/remove` : retire l'appareil (204) ; règles et refus dans `docs/features/appairage.md`.
- Un téléphone inconnu donne 404 `{"detail": …, "code": "not_found"}`.
- **Lancer un mode** demande au moins un destinataire qui peut recevoir : `no_recipient` si aucun téléphone n'a `receives_alerts`, `no_valid_recipient` si aucun n'a un abonnement valide (l'app dira d'ouvrir Marmotte sur ce téléphone, qui renvoie son abonnement à l'ouverture).

Le comptage et le changement se font dans la même transaction `IMMEDIATE` : deux requêtes ne peuvent pas retirer chacune « l'avant-dernier ».

### L'API et `StateOut`

Toute l'API demande la clé d'appareil (401 `not_paired`), et une écriture une requête de la même origine (403 `cross_site`). Un refus métier répond **409** avec `{"detail": "…", "code": "mic_not_ok"}` (le texte est pour un développeur, l'app affiche le sien d'après `code`), sauf `detection_unavailable`, `detection_starting`, `live_unavailable`, `network_unavailable` et `reboot_unavailable` qui répondent **503**.

| Route | Réponse | Rôle |
|---|---|---|
| `GET /api/state` | `StateOut` | L'état complet, **construit exactement à chaque appel** : il montre ce que l'action qui vient de partir a fait |
| `GET /api/state/events` | SSE de `StateOut` | L'état poussé en temps réel |
| `POST /api/modes/sieste` | 200 `StateOut`, 409 | Lancer la Sieste. Le corps JSON est **obligatoire** : `{}` pour le compte à rebours du réglage, `{"countdown_s": 10}` sinon (5 à 300) ; sans corps, 422 |
| `POST /api/modes/silent` | 200 `StateOut`, 409 | Lancer la Surveillance silencieuse |
| `POST /api/modes/end` | 200 `StateOut`, 409 | Terminer |
| `POST /api/mic-test` | 202 `StateOut`, 409, 503 | Lancer le test avec un bruit |
| `POST /api/camera/accept-failure` | 200 `StateOut`, 409 | Accepter la panne de caméra |
| `POST /api/reboot` | 202, 409, 503 | Redémarrer le babyphone (`docs/features/surveillance.md`) |
| `GET`, `PATCH /api/preferences` | `PreferencesOut`, 422 | Les réglages |
| `POST /api/live/offer` | 200 `{sdp, video}`, 503, 422 | Le relais de la négociation du live (lot 5, `docs/features/live.md`) |
| `GET /api/phones`, `PATCH /api/phones/{id}`, `POST /api/phones/take-alerts`, `POST /api/phones/{id}/remove` | `PhoneOut`, 204, 404, 409 | Les appareils et les destinataires |

Les codes d'un 409 : `maintenance`, `mic_not_ok`, `no_recipient`, `no_valid_recipient`, `already_running`, `not_in_service`, `last_recipient`, `test_running`, `camera_not_failed`, `setup_network`, `reboot_not_needed` ; 503 : `detection_unavailable`, `detection_starting`, `live_unavailable`, `network_unavailable`, `reboot_unavailable`. `sieste_running` n'est rendu que par `enter_maintenance()`, sans route. Ceux du réseau et de l'appairage : `docs/features/reseau.md`, `docs/features/appairage.md`.

Exemple de l'état pendant un compte à rebours (les champs et leur ordre sont ceux de la réponse réelle, les valeurs sont choisies) :

```json
{
  "mode": "countdown",
  "service": "sieste",
  "countdown_remaining_s": 24.5,
  "startup_remaining_s": null,
  "mic": {"status": "ok", "level_db": null},
  "mic_test": {"state": "idle", "remaining_s": null},
  "camera": {"status": "ok", "failure_accepted": false, "day_night": "day"},
  "network": {"status": "ok"},
  "certificate": {"expires_in_days": null, "renewal_late": false},
  "recipients": [{"id": 1, "name": "iPhone", "receives_alerts": true, "subscription_valid": true}],
  "sieste_blocked_by": ["already_running"],
  "silent_blocked_by": [],
  "version": "0.1.0"
}
```

- Les durées sont **relatives** (`countdown_remaining_s`, `startup_remaining_s`, `mic_test.remaining_s`) : l'horloge du téléphone peut différer de celle du Pi, l'app décompte elle-même à partir de la réception. `startup_remaining_s` n'est rempli qu'en `starting` (`120 - uptime_s`, jamais négatif).
- `mic.level_db` n'est rempli que pendant un test avec un bruit : sinon il changerait à chaque tour et le flux enverrait sans arrêt.
- `sieste_blocked_by` et `silent_blocked_by` listent tous les motifs de refus du lancement, dans l'ordre où il les contrôle : l'app grise le bouton et affiche l'explication (F-32, F-59).
- `certificate` (lot 7) : le certificat que nginx sert vraiment. `expires_in_days` : les jours entiers qui restent (0 une fois expiré), `null` quand on ne les connaît pas (le PC, nginx arrêté, un Pi à l'heure fausse, une seconde instance du web sans la boucle) ; `renewal_late` : il reste moins d'un cinquième de sa durée. C'est le back qui décide, l'app affiche. Qui le lit, quand et pourquoi : `docs/features/nom-et-https.md`.
- *Amendé le 2026-12-29 (lot 10)* : l'état a aussi `mic.warning`, `camera.last_image_age_s`, `detection` et `sending` (`status`, `warning`), `network.internet_lost`, `climate`, `board`, `clock_synced`, `last_repaired` (`part`, `age_s`) et `reboot_allowed`. L'exemple ci-dessus ne les montre pas.
- `recipients` : tous les téléphones, par `id`. `version` : celle de `marmotte/__version__.py`.

### Le flux SSE et la boucle du web

`GET /api/state/events` est une vue **asynchrone** (`response=SSE[StateOut]`, django-ninja) : un message `data: {…}` par état, séparés par une ligne vide. Le premier part tout de suite à la connexion ; ensuite un message part **à chaque changement** et, de toute façon, **toutes les 15 s** (`KEEPALIVE_S`) : le signe de vie garde la connexion ouverte à travers les box et montre à l'app que le babyphone répond (F-43). Les durées et les âges (`…_remaining_s`, `…age_s`) ne comptent pas comme un changement (ils bougent à chaque tour) : ils partent avec l'état suivant, et l'app les suit entre-temps. Le flux lit son état toutes les 0,5 s : celui que la boucle du web a construit s'il date de moins de 2 s, sinon il le reconstruit (`current_state`). Le navigateur se reconnecte seul après une coupure (`EventSource`) ; à la déconnexion d'un téléphone, Django annule le générateur (`CancelledError`) et rien n'est à nettoyer. Une erreur de la source de l'état termine le flux, et `EventSource` se reconnecte.

**La boucle du web** (`WebLoop`, `status/utils/web_loop.py`) tourne toutes les **0,5 s** dans une tâche `asyncio` lancée au démarrage d'Uvicorn ; un tour est une fonction synchrone (l'ORM l'est), exécutée dans un fil par `sync_to_async`. Un tour lit l'horloge du démarrage, `ModeState`, le fichier en direct, la caméra et le réseau, puis, dans l'ordre :

1. fait le démarrage s'il ne l'est pas et si tout est prêt (ou quand l'attente est finie) ;
2. termine le test avec un bruit s'il est arrivé à échéance ;
3. suit le micro (« Micro en panne », « Micro rétabli ») ;
4. annonce les autres pannes et leurs retours (lot 10, `docs/features/surveillance.md`) ;
5. remet `camera_failure_accepted` à faux si la caméra est revenue (`ok`, pas `standby`) ;
6. pose le réglage Jour / Nuit sur le filtre IR-Cut s'il diffère de la position posée en dernier (lot 5) ; un filtre qui échoue n'arrête pas le tour ;
7. reconstruit `StateOut` et le range pour le flux.

La caméra, elle, est lue telle que le `CameraWatcher` la garde (une autre tâche du même processus, qui suit le même verrou : `docs/features/live.md`). Un tour n'écrit que les champs qu'il possède (`mic_test_failed`, `mic_failure_notified`, `camera_failure_accepted`, les trois `*_notice`, et ce que `start_boot` écrit dans sa propre transaction), jamais la ligne entière : une action des parents peut avoir changé le mode entre-temps.

**Cycle de vie.** Django ne gère pas le `lifespan` d'ASGI : `marmotte/asgi.py` enveloppe l'application Django dans `LifespanApp`, qui répond aux messages de démarrage (lance la tâche) et d'arrêt (l'arrête et attend la fin du tour en cours), et passe le reste à Django. **Une seule boucle** : un verrou `fcntl.flock` sur `RUN_DIR/web.lock` ; une seconde instance du web, lancée par erreur, sert l'API **sans boucle**, le journalise (avertissement) et retente le verrou toutes les 5 s ; elle prend la relève si la première s'arrête (le système libère le verrou si le processus meurt). Une erreur dans un tour est journalisée, au plus une fois par minute pour la même erreur, et la boucle continue.

### La détection

Le côté détection (fil de lecture du mode et des réglages, mode calculé à chaque pas, repli en Sieste quand la base ou l'horloge échouent, réglages à chaud, écriture du fichier en direct, `--print`, `--realtime`) est décrit dans `docs/features/detection-des-pleurs.md`, section « Le mode, les réglages et l'état en direct (lot 4) ». Côté web, il suffit de retenir que la détection calcule le mode avec la même fonction `effective_mode` et ne dépend donc pas du web pour finir un compte à rebours ni pour reprendre une Sieste (voir « Le démarrage »).

### Uvicorn

- **Un seul processus** (`--workers 1`, la valeur par défaut) : la boucle du web et l'état du flux vivent dans le processus.
- **`--timeout-graceful-shutdown 3`** : à l'arrêt ou au rechargement, Uvicorn attend la fin des requêtes en cours, et une connexion SSE ne finit jamais seule : il faut une limite. Sans elle, l'arrêt attend la fermeture du flux, donc tant que le téléphone reste connecté. `just web` la pose.
- Sur le Pi, Uvicorn n'écoute que sur `127.0.0.1:8000`, en HTTP : nginx est devant (80 et 443, lot 7) et lui transmet l'adresse du téléphone et le schéma `https`, qu'il croit parce qu'ils viennent de la machine elle-même. Sans `--reload` : `uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3`. Sur le Pi, c'est le service `marmotte-web` qui le lance (lot 9).

### Le journal

Les actions et les incidents du web écrivent une ligne dans le journal, **après** la transaction réussie, avec les valeurs utiles en `clé=valeur` ; un téléphone y est désigné par son `id`, jamais par son nom. Un **refus** (`ActionRefused`) n'écrit rien : c'est une réponse attendue, pas un événement. Un tour de boucle sans rien à faire n'en écrit pas non plus. Les lignes INFO n'apparaissent sous Uvicorn qu'avec la configuration des journaux du lot 11 ; les WARNING s'affichent déjà.

| Événement | Niveau | Ligne |
|---|---|---|
| Sieste lancée | INFO | `Sieste launched: countdown_s=30 ends_at_s=140.0` (la fin du compte à rebours est en secondes depuis le démarrage) |
| Surveillance silencieuse lancée | INFO | `Silent watch launched` |
| Service terminé | INFO | `Service ended: service=sieste` (ou `silent`) |
| Démarrage fait (une fois par démarrage) | INFO | `Start-up done: service=silent resumed=True mic=ok maintenance=False` |
| Maintenance | INFO | `Maintenance entered`, `Maintenance left` |
| Test avec un bruit lancé | INFO | `Noise test started: floor_db=-60.0` |
| Résultat du test | INFO, WARNING si raté | `Noise test passed`, `Noise test unavailable: it could not be judged`, et en WARNING `Noise test failed: the micro is out of order until a passing test` |
| « Micro en panne » mis en file | WARNING | `Mic failure queued: mic=silent` |
| « Micro rétabli » mis en file | INFO | `Mic restored queued: text=sieste` (ou `text=silent`) |
| Destinataires, seulement si quelque chose change | INFO | `Recipient added: phone=2`, `Recipient removed: phone=2`, `Alerts taken: phone=2 added=True removed_phones=[1]` |
| Panne de la caméra | INFO | `Camera failure accepted`, `Accepted camera failure cleared: the camera is back` |
| Réglages, ceux dont la valeur change | INFO | `Settings changed: sensitivity=high countdown_s=45` |

### La simulation sur le PC

`MARMOTTE_SIMULATION=true` remplace l'horloge du démarrage et le réseau par des versions lues dans `RUN_DIR/simulation.json` (identifiant du démarrage, instant du démarrage sur l'horloge monotone du PC, état de la caméra, du câble, du Wi-Fi de la maison et des réseaux enregistrés, jours restants du certificat : lot 7). **La caméra, depuis le lot 5, passe par go2rtc** : la fausse caméra de `just go2rtc` lit ce fichier et s'arrête (ou ne démarre pas) quand la caméra y est `failed`, et le web voit l'état à travers go2rtc, comme sur le Pi (`docs/features/live.md`). La commande `manage.py simulate` change le fichier :

```bash
uv run python manage.py simulate show            # le démarrage simulé, le temps écoulé, la caméra et le réseau
uv run python manage.py simulate reboot          # nouvel identifiant de démarrage, temps écoulé remis à zéro
uv run python manage.py simulate camera failed   # ou ok
uv run python manage.py simulate cable unplugged     # ou online, offline
uv run python manage.py simulate home-wifi off       # ou on : le réseau « Maison »
uv run python manage.py simulate setup-phone on      # ou off : un téléphone sur le Wi-Fi de configuration
uv run python manage.py simulate certificate 5     # 5 jours restants (l'alerte de l'app) ; 40 l'enlève ; 0 : expiré ; none : inconnu
uv run python manage.py simulate climate 21.5 75   # température et humidité ; none : pas de capteur
uv run python manage.py simulate board 82          # la puce du Pi
uv run python manage.py simulate clock unsynced    # ou synced : l'heure du Pi
uv run python manage.py simulate wifi-internet off # ou on : internet par le Wi-Fi
```

Sortie de `show` (essai du 2026-12-02) : `boot: <32 caractères>`, `uptime: 0 s`, `camera: ok`, `network: ok` (depuis le lot 9, `network` est remplacé par `cable`, `home wifi`, `setup phone` et `saved wifi`). La ligne `camera` est celle **du fichier**, ce que lit la fausse caméra, pas l'état vu à travers go2rtc (celui de `GET /api/state`). Sans `just go2rtc` lancé, la caméra du PC est `failed` et le démarrage simulé attend 2 min. La commande prévient si `MARMOTTE_SIMULATION` n'est pas vrai : les services ignorent alors le fichier. Le micro se simule avec la détection lancée sur un fichier au rythme réel : un fichier avec du son donne un micro `ok`, un fichier de silence parfait donne `silent` au bout de 10 s, arrêter la détection donne `unknown`.

## Configuration & Utilisation

Variables d'environnement (voir `backend/.env.example`), en plus de celles de `docs/features/notifications.md` :

| Réglage | Défaut | Effet |
|---|---|---|
| `MARMOTTE_RUN_DIR` | `/run/marmotte` s'il existe (le Pi préparé), sinon `$XDG_RUNTIME_DIR/marmotte` si `XDG_RUNTIME_DIR` n'est pas vide, sinon `DATA_DIR/run` | Dossier d'exécution, en mémoire vive : fichier en direct de la détection, verrou du web, fichier de simulation |
| `MARMOTTE_SIMULATION` | `false` | Horloge du démarrage, heure, caméra, réseau et capteur simulés (PC seulement) |

Constantes (dans le code, sans variable) :

| Constante | Valeur | Effet |
|---|---|---|
| `STARTUP_MAX_S` (`modes/utils/machine.py`) | 120 s | Attente du réseau, de la caméra et du micro après l'allumage |
| `LOOP_EVERY_S` (`web_loop.py`) | 0,5 s | Pause entre deux tours de la boucle du web |
| `LOCK_RETRY_S` (`loop_task.py`) | 5 s | Nouvel essai du verrou par une instance du web qui ne l'a pas |
| `KEEPALIVE_S` (`stream.py`) | 15 s | Un état est renvoyé même sans changement |
| `LATEST_STATE_MAX_AGE_S` (`state.py`) | 2 s | Âge au-delà duquel le flux ne fait plus confiance à l'état de la boucle |
| `READ_EVERY_S` (`mode_reader.py`) | 1 s | Lecture du mode et des réglages par la détection |
| `LIVE_STATUS_MAX_AGE_S` (`live_status.py`) | 3 s | Âge au-delà duquel le fichier en direct ne prouve plus que la détection tourne |
| `RECENT_S` (`live_writer.py`) | 6 s | Historique des pas gardé dans le fichier |
| `MIC_SIGNAL_DB` (`live_status.py`) | -100 dBFS | En dessous : silence numérique |
| `OK_WINDOW_S` (`mic.py`) | 2 s | Écoute et fenêtre de signal exigées pour un micro `ok` |
| `MIC_BACK_AFTER_S` (`mic_incidents.py`) | 5 s | Micro `ok` de suite avant « Micro rétabli » |
| `MIC_TEST_DURATION_S`, `MIC_TEST_MARGIN_DB` (`mic_test.py`) | 5 s, 12 dB | Durée du test avec un bruit, écart exigé au bruit de fond (à régler sur le Pi) |
| `MIC_TEST_MIN_LISTENING_S` (`mic_test.py`) | 30 s | Durée d'écoute de la détection avant laquelle le test avec un bruit est refusé (`detection_starting`) |

Les réglages de l'app (`Preferences`) sont dans le tableau de la section « Les réglages ».

### Parcours du livrable

Un parcours complet en simulation, du démarrage à « Terminer », avec le service des notifications et la détection. Il demande un `curl` appairé (`docs/features/appairage.md`, « Appeler l'API à la main » : ajouter `-b /tmp/marmotte-cookie` à chaque `curl`, et `-H 'Sec-Fetch-Site: same-origin'` aux écritures) et au moins un téléphone abonné : Google Chrome sur le PC, par `/push-test/` (`MARMOTTE_PUSH_TEST_PAGE=true`, `MARMOTTE_APP_URL=http://localhost:4173`, `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`, voir `docs/features/notifications.md`). Sans navigateur, deux téléphones factices suffisent pour essayer les modes (leurs envois échouent avec une ligne ERROR dans le journal, ce qui n'empêche rien) ; la préparation les crée. *Amendé le 2026-12-24 (lot 8)* : il faut d'abord créer le nid, une fois `just web` lancé (voir après les terminaux).

**Préparation** (une fois), dans `backend/` : mettre `MARMOTTE_SIMULATION=true` dans `.env` (ligne à décommenter dans `.env.example`), puis créer la base (`migrate`), les deux téléphones factices si aucun navigateur n'est abonné (la base doit exister : après `migrate`), et trois sons d'essai, dans le dossier `.data/`, ignoré par Git : un bruit qui passe de calme à fort (`bruit.wav`), un bruit calme et régulier (`calme.wav`) et un silence parfait (`silence.wav`).

```bash
cd backend
uv run python manage.py migrate
uv run python manage.py shell -c "from marmotte.notifications.tests.factories import make_phone; make_phone('Téléphone A'); make_phone('Téléphone B')"
mkdir -p .data/essai
uv run python - <<'EOF'
import numpy as np
import soundfile as sf

rng = np.random.default_rng(0)


def noise(level_db, seconds):
    return (10 ** (level_db / 20) * rng.standard_normal(16000 * seconds)).astype("float32")


sf.write(".data/essai/bruit.wav", np.concatenate([noise(-60, 3), noise(-20, 15)]), 16000)
sf.write(".data/essai/calme.wav", noise(-60, 30), 16000)
sf.write(".data/essai/silence.wav", np.zeros(16000 * 30, dtype="float32"), 16000)
EOF
```

**Cinq terminaux et le navigateur.** Le port 8000 peut être pris par un autre programme (`curl` attendrait alors sans fin) : dans ce cas, lancer Uvicorn à la main avec `--port` et changer les adresses ci-dessous.

```bash
just go2rtc                                                                          # à la racine du dépôt : go2rtc et la fausse caméra (ffmpeg requis), la caméra du PC depuis le lot 5
just web                                                                             # à la racine du dépôt : l'API, le flux et la boucle du web
cd backend && uv run python -m marmotte.notifications                                # le service des notifications
cd backend && uv run python -m marmotte.detection --wav .data/essai/bruit.wav --loop --realtime   # la détection
curl -N --max-time 600 -b /tmp/marmotte-cookie http://localhost:8000/api/state/events                        # le flux : un état à chaque changement
```

*Amendé le 2026-12-24 (lot 8)* : **créer le nid avant le reste**, `just web` lancé (le flux `curl -N` répond 401 jusque-là), dans `backend/` :

```bash
uv run python manage.py create_label_code
curl --max-time 65 -c /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -H 'Content-Type: application/json' \
  -d '{"label_code":"<code>","nest_name":"Test burrow","security_code":"test-code-1234","person_name":"Parent A","device_name":"PC curl"}' \
  http://localhost:8000/api/pairing/nest
```

Puis relancer le `curl -N` du cinquième terminal.

Pour s'abonner avec Chrome, l'y faire d'abord rejoindre le nid : demander une invitation (`curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -H 'Content-Type: application/json' -d '{"person_name":"Parent C"}' http://localhost:8000/api/nest/invitations`), lancer l'app (`cd frontend && npm run dev`), l'ouvrir dans Chrome sur `http://localhost:5173` et « Rejoindre le nid » avec « Test burrow », `test-code-1234` et le code reçu (5 minutes) ; puis ouvrir `http://localhost:8000/push-test/` dans le même navigateur.

Dans le navigateur appairé, `http://localhost:8000/api/docs` permet de lancer les actions (ou `curl` dans un terminal de plus). Les commandes de chaque pas sont dans `backend/`. **« Relancer la détection »** veut toujours dire : Ctrl+C dans son terminal, puis `uv run python -m marmotte.detection --wav <fichier> --loop --realtime` avec le fichier du pas (`--loop --realtime` à chaque fois : sans `--realtime`, la détection lit le fichier plus vite que le temps réel). À la fin de la mise en route (quelques secondes : le modèle se charge, le micro devient `ok`), le flux montre `"mode": "setup"`.

1. **Démarrage et caméra.** `uv run python manage.py simulate camera failed`, puis `uv run python manage.py simulate reboot` (la détection n'est pas relancée : son fichier en direct repart de zéro avec le nouveau démarrage, comme après un vrai redémarrage). Résultat : la fausse caméra s'arrête et, quelques secondes plus tard (5 s sans image), `camera.status` passe à `failed` ; après `simulate reboot`, `mode` = `starting`, `startup_remaining_s` descend depuis 120 ; le micro est `unknown` pendant les 2 premières secondes d'écoute du nouveau démarrage, puis redevient `ok`, mais la caméra est en panne, donc le démarrage dure jusqu'à 2 min, puis `setup` avec `camera.status` = `failed`. Ensuite `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST http://localhost:8000/api/camera/accept-failure` : 200, `failure_accepted` = `true` ; `uv run python manage.py simulate camera ok` : go2rtc relance la fausse caméra, `camera.status` redevient `ok` dès que les images arrivent (quelques secondes ; si go2rtc ne la relance pas, le web remet le préchargement au bout de 30 s) et `failure_accepted` repasse à `false`. Le temps de la panne et du retour est celui d'un sondage d'une seconde relevé à la construction du lot 5 : `failed` à environ 6 s, `ok` de nouveau en 3 s.
2. **Test du micro.** `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST http://localhost:8000/api/mic-test` : tant que la détection écoute depuis moins de 30 s, il est refusé (503 `detection_starting`, rien ne change) ; attendre un peu et recommencer : 202, `mic_test.state` = `running`, `mic.level_db` monte et descend avec le son ; 5 s plus tard, `passed`. Relancer la détection sur `.data/essai/calme.wav`, attendre 30 s (avant, le test est refusé), refaire le test : `failed`, `mic.status` = `test_failed`, `sieste_blocked_by` = `["mic_not_ok"]` et `POST /api/modes/sieste` répond 409 `mic_not_ok`. Revenir sur `bruit.wav`, attendre 30 s, refaire le test : `passed`, `mic.status` = `ok`.
3. **Sieste.** Relancer la détection sur un pleur du banc, `bench/clips/cry-211527.flac`, attendre que `mic.status` soit de nouveau `ok` (quelques secondes), puis `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST -H 'Content-Type: application/json' -d '{"countdown_s": 10}' http://localhost:8000/api/modes/sieste` : `mode` = `countdown`, `countdown_remaining_s` descend depuis 10, puis `sieste` ; notification « Sieste lancée » (« Alertes actives à HH:MM », l'heure de la fin du compte à rebours). Une alerte « Bébé pleure » arrive peu après la fin du compte à rebours, aucune avant.
4. **Surveillance et « Terminer ».** `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST http://localhost:8000/api/modes/silent` : `mode` = `silent`, plus d'alerte, notification « Surveillance silencieuse ». Puis `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X POST http://localhost:8000/api/modes/end` : `setup`, « Surveillance terminée ». Un second `end` répond 409 `not_in_service`.
5. **Redémarrage simulé.** Après le pas 4, rien n'est en service : relancer d'abord la Sieste (commande du pas 3, micro `ok`), puis `uv run python manage.py simulate reboot` : `starting`, puis `countdown` (30 s, le réglage) et la notification « Babyphone redémarré ». Variante en Surveillance : terminer la Sieste (`POST /api/modes/end`), lancer `POST /api/modes/silent`, puis `simulate reboot` : le mode est `silent` tout de suite, et « Babyphone démarré en Surveillance » part dès que le micro, la caméra et le réseau sont `ok` (ou après 2 min). Terminer (`POST /api/modes/end`) avant le pas suivant.
6. **Panne du micro.** Relancer la Sieste (si elle n'est pas déjà en service ; micro `ok`), puis relancer la détection sur `.data/essai/silence.wav` : environ 10 s plus tard, `mic.status` = `silent` et la notification « Micro en panne » (urgence haute) ; une seule, quelle que soit la durée. Relancer sur `bruit.wav` (ou le pleur du banc) : `unknown` quelques secondes, puis `ok`, et 5 s plus tard « Micro rétabli » (« Les alertes fonctionnent à nouveau »).
7. **Web arrêté en Sieste.** Ctrl+C dans le terminal du web (le flux `curl -N` se termine), puis `just web` de nouveau : `mode` toujours `sieste`, ni nouveau compte à rebours ni nouvelle notification. Pendant l'arrêt, la détection, qui calcule le mode toute seule, continue d'alerter (vu au parcours du 2026-12-02 : une alerte de pleur est partie pendant l'arrêt du web).
8. **Destinataires** (*amendé le 2026-12-24, lot 8*). `curl --max-time 5 -b /tmp/marmotte-cookie http://localhost:8000/api/phones` rend les appareils : les deux téléphones factices et « PC curl » ; prendre les `id` de cette réponse. Si Chrome est abonné, lui retirer d'abord les alertes (même `PATCH` que ci-dessous), sinon A n'est pas le dernier destinataire. En Sieste, retirer les alertes au téléphone B : `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X PATCH -H 'Content-Type: application/json' -d '{"receives_alerts": false}' http://localhost:8000/api/phones/<id de B>` répond 200 et met « Alertes coupées » en file ; le refaire répond 200 sans rien mettre de plus. La même commande sur le téléphone A, dernier destinataire : 409 `last_recipient`. Enfin `POST /api/phones/take-alerts` avec `curl`, qui n'a pas d'abonnement, répond 409 `last_recipient` en Sieste.

Les réglages se changent à chaud : `curl --max-time 5 -b /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -X PATCH -H 'Content-Type: application/json' -d '{"anti_burst_pause_s": 30}' http://localhost:8000/api/preferences`, relu par la détection dans la seconde.

Un essai facultatif sur le Pi, avec le vrai micro (`just deploy`) : en Sieste, débrancher le micro (« Micro en panne »), le rebrancher (« Micro rétabli »). Pas encore fait (reporté).

## Points d'attention

Limites connues du lot 4 :

- **Tout membre du nid** peut passer le babyphone en Surveillance (plus d'alertes), retirer un destinataire, lancer un test ou changer un réglage (F-34). Un 409 ne protège de rien : il décrit l'état.
- **Une détection arrêtée** : réglé au lot 10, elle est affichée et notifiée (`docs/features/surveillance.md`).
- **Maintenance bloquée** : un drapeau `maintenance` resté posé (mise à jour interrompue) coupe les alertes, puisque seule la Sieste alerte. Le lot 11 doit le retirer après la vérification ou le retour arrière.
- **Web absent après un redémarrage** : si une Sieste était en service, la détection la reprend seule à 2 min 30, mais aucun message ne le dit. *Amendé le 2026-12-29 (lot 10)* : systemd relance un web arrêté ou bloqué, mais un web qui ne revient pas n'est toujours annoncé par rien.
- **Les heures des textes (`HH:MM`) restent soumises au saut d'heure du démarrage** (voir `docs/features/notifications.md`). Depuis le lot 10, les textes n'ont pas d'heure tant qu'elle n'est pas réglée.
- **Le micro n'est pas `ok` tout de suite** : il faut 2 s d'écoute et un signal franc. Une détection qui vient de redémarrer affiche `unknown` quelques secondes ; la Sieste ne peut pas être lancée pendant ce temps (`mic_not_ok`).

À savoir pour l'exploitation et la simulation :

- **`simulate reboot` ne relance pas la détection, et n'en a pas besoin** : son fichier en direct repart de zéro quand l'identifiant du démarrage change. Comme après un vrai redémarrage, le micro est `unknown` pendant les 2 premières secondes d'écoute du nouveau démarrage, et un test avec un bruit est refusé (`detection_starting`) pendant les 30 premières.
- **Les journaux INFO de `marmotte.*` n'apparaissent pas sous Uvicorn** (« The web loop runs in this process », les lignes de « Le journal »…) : la configuration des journaux vient avec le lot 11. Les avertissements et les erreurs s'affichent.
- **Arrêter ou recharger Uvicorn avec un téléphone connecté** journalise une ligne d'erreur d'Uvicorn (`ERROR: Cancel 1 running task(s), timeout graceful shutdown exceeded`, observée) : il coupe la connexion SSE restée ouverte au bout de 3 s. C'est attendu, pas un défaut de Marmotte.
- **Une erreur de la source de l'état termine un flux SSE** ; le navigateur se reconnecte (`EventSource`).
- **`RUN_DIR` sur le Pi** (lot 9) : les services et les programmes lancés à la main partagent `/run/marmotte`, en mémoire vive (vu sur le Pi : dossier en `0700`, les trois services actifs ; le partage avec un programme lancé à la main n'a pas été relevé).
- **Une seule instance de l'application web par Pi** : la boucle et l'état du flux vivent dans le processus. Une seconde instance sert l'API sans boucle (ligne d'avertissement).
- **Le seuil de 12 dB et les 5 s de retour du micro** sont à régler sur le Pi avec le vrai micro.

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/modes marmotte/preferences marmotte/status marmotte/phones marmotte/base \
    marmotte/detection/tests/test_mode_reader.py marmotte/detection/tests/test_live_writer.py \
    marmotte/detection/tests/test_reconfigure.py marmotte/detection/tests/test_paced_source.py \
    -m "not hardware and not model and not bench"
uv run pytest marmotte/detection/tests/test_mode_reader.py -m model   # la détection suit le mode, avec le vrai modèle
```

Tout passe dans la CI de base, sans attente réelle (horloges et sondes injectées, aucun test n'attend 2 min, 5 s ou 15 s) : `effective_mode` (tous les modes, démarrage fait ou non, repli de la détection, Maintenance), chaque action et chaque refus, le démarrage (une seule notification même si la boucle tourne deux fois, web qui redémarre dans le même démarrage, web en retard après le repli, y compris quand la durée du lancement n'est pas le réglage, démarrage pendant une Maintenance), les incidents du micro (une seule « Micro en panne » par incident, aucun « Micro rétabli » après un redémarrage de la détection avec un micro mort), le test avec un bruit (réussi, raté, `unavailable`, refusé pendant les 30 premières secondes d'écoute, bruit des premiers instants vu par un tour précoce puis sorti de l'historique), le fichier en direct (dont le redémarrage simulé qui le remet à zéro), les destinataires (dont deux retraits et deux fils concurrents), les réglages, les lignes du journal (aucune pour un refus ni pour un tour sans rien à faire), le flux SSE, le cycle de vie ASGI, le verrou de la boucle, et un vrai Uvicorn qui s'arrête en moins de 6 s avec une connexion SSE ouverte (`marmotte/base/tests/test_uvicorn.py`). Le test marqué `model` fait suivre un mode `silent` à la vraie détection.

Le parcours ci-dessus a été fait en entier par l'auteur le 2026-12-02, en simulation, avec les trois services (`just web`, le service des notifications, la détection) et deux téléphones factices : les huit pas sont conformes, y compris l'attente de 2 min du pas 1 et une alerte de pleur partie pendant l'arrêt du web au pas 7 (détail : `docs/plans/resultats-tests-prealables.md`, section « Lot 4 »). Non vérifiés : la réception sur un vrai téléphone (chemin d'envoi vérifié au lot 3) et l'essai sur le Pi avec le vrai micro, reporté. Le pas 1 est celui d'avant le lot 5 : la caméra simulée passe depuis par go2rtc (cinquième terminal), et son comportement a été relevé à la construction du lot (panne, retour, démarrage de 2 min jusqu'à `setup` avec la caméra `failed`), pas rejoué dans le parcours complet.

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/common/enums.py` | `Mode`, `Service`, `MicStatus`, `MicTestState`, `ComponentStatus`, `CameraStatus`, `DayNight`, `RefusalCode`, types de notifications |
| `backend/marmotte/common/boot.py`, `simulation.py` | Horloge du démarrage (réelle et simulée), état simulé |
| `backend/marmotte/common/live_status.py`, `files.py`, `log_limit.py` | Fichier en direct, écriture atomique, limite des journaux répétés |
| `backend/marmotte/settings/project/runtime.py` | `RUN_DIR`, `SIMULATION` |
| `backend/marmotte/modes/models/mode_state.py` | `ModeState` (une ligne) |
| `backend/marmotte/modes/utils/machine.py` | `effective_mode`, `ModeSnapshot`, durées restantes, `STARTUP_MAX_S` |
| `backend/marmotte/modes/utils/actions.py` | Lancer, terminer, `start_boot`, Maintenance |
| `backend/marmotte/modes/views/mode.py`, `backend/marmotte/modes/schemas/mode.py` | `/api/modes/…` |
| `backend/marmotte/preferences/` | `Preferences`, `/api/preferences` |
| `backend/marmotte/phones/utils/recipients.py`, `backend/marmotte/phones/views/phone.py` | Règles des destinataires, `/api/phones` |
| `backend/marmotte/status/utils/mic.py`, `mic_test.py`, `mic_incidents.py` | État du micro, test avec un bruit, incidents |
| `backend/marmotte/status/utils/probes.py`, `camera.py` | Sondes de caméra (le `CameraWatcher` du lot 5) et de réseau (simulée ou non), panne acceptée |
| `backend/marmotte/status/utils/state.py` | `build_state`, `current_state` |
| `backend/marmotte/status/schemas/state.py` | `StateOut` |
| `backend/marmotte/status/runtime.py` | `WebRuntime`, `get_runtime`, `read_live` : la mémoire du web |
| `backend/marmotte/status/utils/web_loop.py`, `loop_task.py` | Un tour de la boucle du web, tâche et verrou |
| `backend/marmotte/status/utils/stream.py`, `backend/marmotte/status/views/events.py` | Flux SSE |
| `backend/marmotte/status/views/` | `/api/state`, `/api/mic-test`, `/api/camera/accept-failure` |
| `backend/marmotte/base/utils/lifespan.py`, `backend/marmotte/asgi.py` | Cycle de vie ASGI |
| `backend/marmotte/base/utils/errors.py` | `ActionRefused` et son code HTTP |
| `backend/marmotte/base/management/commands/simulate.py` | `manage.py simulate` |
| `backend/marmotte/detection/mode_reader.py`, `live_writer.py` | La détection suit le mode et écrit son état |
| `justfile` | `just web`, `just go2rtc` (la caméra du PC) |

## Références

- Issue #6 (lot 4) ; plan : `docs/plans/2026-11-30-lot-4-web-socle.md`, conception : `docs/plans/2026-11-30-lot-4-web-socle-design.md`.
- Décisions et propositions : D82, D88, D95, D100 à D108, P63, P74 ; exigences F-08, F-11 à F-14, F-32 à F-35, F-56 à F-60.
- Voir aussi : `docs/technique/choix-techniques-et-architecture.md` (§ 9), `docs/fonctionnel/specs-fonctionnelles.md`, `docs/features/notifications.md`, `docs/features/detection-des-pleurs.md`, `docs/features/live.md` (la caméra, go2rtc, Jour / Nuit), `docs/runbooks/tester-les-notifications-sur-iphone.md`.
