# Fonction : la surveillance (réparations, pannes annoncées, redémarrage)

Dernière vérification : 2026-12-29 · 63f70e7

> **État** : écrit d'après le code de la branche `feat/12-sensor-and-monitoring` (lot 10, pas encore fusionnée). Le code a tourné dans les tests, en partie en simulation sur un PC, et **en partie sur le Pi** le 2026-12-29 (code `63f70e7`, sur un partage de connexion) ; les résultats et ce qui reste à essayer : `docs/plans/resultats-tests-prealables.md`, « Lot 10 ».

## Résumé

Un programme arrêté ou bloqué est relancé par systemd, une caméra figée par le web. Une panne qui dure 40 s ou se répète est notifiée aux parents pendant le service, puis son retour. L'app la montre sur l'écran d'état et sur le live, et propose « Redémarrer le babyphone » quand relancer ne suffit pas.

## Contexte

Aucune panne ne doit rester silencieuse, et le téléphone ne doit pas sonner pour rien (F-42, F-44). Avant le lot 10, un programme arrêté était relancé, un programme bloqué non, et une détection qui ne démarrait plus n'était dite nulle part. La conception et ses raisons : `docs/plans/2026-12-28-lot-10-capteur-surveillance-design.md`.

Ce que le lot ne fait pas : éteindre le Pi ou relancer un programme au choix, redémarrer le Pi sans qu'un parent le demande, trouver la cause des gels de la caméra ou d'un micro qui ne s'ouvre pas, prévenir d'une coupure de courant ou de Wi-Fi (F-45).

## Architecture

```mermaid
flowchart TD
    subgraph SD["systemd"]
        WD["chien de garde<br/>et Restart=always"]
    end
    subgraph Services["Programmes"]
        DET["marmotte-detection"]
        NOT["marmotte-notifications"]
        G2["go2rtc"]
    end
    subgraph WEB["marmotte-web"]
        LOOP["Boucle du web<br/>suit les pannes"]
        CAM["CameraWatcher<br/>relance go2rtc"]
        RES["QueueRescue<br/>envoie la file"]
        API["POST /api/reboot"]
    end
    APP["App des parents"]
    WD --> DET
    WD --> NOT
    WD --> G2
    WD --> WEB
    DET -- "RUN_DIR/detection.json" --> LOOP
    NOT -- "RUN_DIR/notifications.json" --> LOOP
    CAM --> G2
    CAM --> LOOP
    LOOP --> RES
    LOOP -- "notifications, état" --> APP
    APP --> API
    API -- "systemctl reboot" --> SD
```

*Qui répare quoi : systemd les programmes, le web la caméra, les parents le reste.*

| Ce qui tombe | Qui répare | Comment |
|---|---|---|
| La détection ou les notifications, arrêtées | systemd | `Restart=always`, 5 s après l'arrêt |
| La détection ou les notifications, bloquées | systemd | Chien de garde de 15 s (`WatchdogSec`) |
| Le web, arrêté ou bloqué | systemd | Chien de garde de 30 s |
| go2rtc arrêté | systemd | `Restart=always`, 2 s après |
| Caméra figée ou go2rtc muet | le web | Relance de go2rtc |
| Une panne qui revient ou qu'une relance ne règle pas | les parents | Redémarrage du Pi depuis l'app |
| Le babyphone qui chauffe, l'internet coupé | les parents | Avertissement dans l'app (`docs/features/temperature.md`, `docs/features/reseau.md`) |

`systemctl stop` est un arrêt voulu : systemd ne relance pas.

### Le signe de vie

Les trois unités de `system/marmotte/` sont en `Type=notify` : chaque programme dit qu'il est prêt, puis donne un signe de vie depuis la boucle qui fait son travail (`common/service_notify.py`, au plus un par seconde). Sans signe, systemd le tue et le relance ; `PYTHONFAULTHANDLER=1` écrit alors dans le journal où il était bloqué.

| Programme | Signe de vie | Délai |
|---|---|---|
| Détection | À chaque pas de son | 15 s |
| Notifications | À chaque tour, et pendant l'attente des envois tant que l'un finit dans les 60 s (`SEND_STALL_S`) | 15 s |
| Web | À chaque tour de sa boucle, réussi ou non, avec ou sans le verrou | 30 s |

Le délai ne court qu'une fois le programme prêt ; le démarrage est borné par `TimeoutStartSec=300`. Le web est prêt après son premier tour, les notifications après le leur, **envois compris**. Hors systemd (PC, lancement à la main), rien n'est envoyé. Le web a `KillMode=mixed` : SIGTERM ne va qu'à Uvicorn, pour ne pas tuer le `systemctl reboot` qu'il vient de lancer.

La règle polkit `system/polkit/50-marmotte.rules` donne à l'utilisateur de Marmotte : démarrer, arrêter et relancer les trois services ; relancer `go2rtc` ; redémarrer le Pi, même avec une session SSH ouverte ; quatre droits sur NetworkManager.

## Flux / Comportement

### La caméra

`CameraWatcher` demande une relance (`live/utils/camera_repair.py`) quand la caméra est `failed` depuis **10 s** d'affilée alors qu'un parent regarde, ou que go2rtc ne répond plus. Les relances suivantes attendent au moins **2 min**, puis **10 min**, puis **30 min** à chaque fois, comptées depuis la précédente. Le compte repart à zéro après **10 min** sans panne, ou après **2 min** sans aucun spectateur, observées sans interruption.

go2rtc qui répond est relancé par son API (`POST /api/exit`), sinon par `systemctl restart go2rtc`. En simulation, la relance est seulement journalisée. Sans spectateur, seul le préchargement est remis (`docs/features/live.md`).

### Les pannes

La boucle du web observe quatre parties à chaque tour, avant toute écriture en base (`status/utils/failures.py`, `failure_watch.py`, `failure_notices.py`).

| Partie | En panne quand |
|---|---|
| Détection | Son fichier en direct a plus de 3 s |
| Envoi des notifications | Son dernier tour réussi (`RUN_DIR/notifications.json`) a plus de 10 s. Un tour réussit quand ses envois sont finis et que la base accepte les écritures (vérifié au plus une fois par minute) |
| Caméra | `failed` |
| Micro | `silent` (10 s de silence total) |

| Règle | Valeur |
|---|---|
| Panne **annoncée** (« en panne ») | Elle dure **40 s** (`FAILED_AFTER_S`) |
| « **Instable** » | **3** pannes commencées en **10 min** |
| « **Rétabli** », seulement après une annonce | **60 s** de marche après un « en panne » sans répétition, sinon **10 min** |
| Seulement en service | Compte à rebours, Sieste, Surveillance. Une panne qui dure déjà au lancement est annoncée tout de suite ; un « rétabli » part même hors service |
| Jamais | Pendant le démarrage du babyphone ou la Maintenance. Les 30 premières secondes du web (`WEB_GRACE_S`), rien n'est compté ni montré en avertissement |

```mermaid
stateDiagram-v2
    [*] --> Marche
    Marche --> Panne : la partie tombe
    Panne --> Marche : elle revient avant 40 s
    Panne --> Annoncee : 40 s ou 3e panne
    Annoncee --> Marche : 60 s ou 10 min de marche, message rétabli
```

*La vie d'une panne. Ce qui est annoncé reste en base (`ModeState.detection_notice`, `sending_notice`, `camera_notice`) : un web relancé ne le redit pas et n'oublie pas le retour. Un nouveau démarrage du Pi repart de zéro.*

Règles particulières :

- Une détection « instable » qui s'arrête 40 s est annoncée une seconde fois, « en panne ». Pour les autres parties, un seul message par incident.
- Détection arrêtée : le micro est inconnu, seule la détection est annoncée. Au démarrage du Pi aussi : « Détection en panne » remplace « Micro en panne ».
- « Détection rétablie » attend que le micro soit `ok`. Si « Micro en panne » a été envoyé, il prend la suite et la détection se tait. « Micro rétabli » attend la fin de l'incident de la détection.
- Une caméra dont la panne est acceptée (« J'ai compris ») n'est pas notifiée. Son « rétablie » attend une vraie image, pas une veille.
- « Micro en panne » garde ses règles d'avant : il part dès que le micro est `silent`, et « Micro rétabli » 5 s après son retour (`docs/features/modes-et-etat.md`). L'app montre un micro `silent` tout de suite, comme un test raté ; les 40 s ne comptent pour lui que pour le bouton.

### Les messages

Les textes sont ceux de `notifications/utils/texts.py`, provisoires jusqu'au lot 12. Les heures sont celles du début de la panne.

| Quand | Titre | Texte | Urgence |
|---|---|---|---|
| Détection en panne | Détection en panne | Les alertes ne fonctionnent plus depuis 14:32 | haute |
| Détection instable | Détection instable | Elle s'arrête souvent : des pleurs peuvent être manqués | haute |
| Détection revenue, compte à rebours ou Sieste | Détection rétablie | Les alertes fonctionnent à nouveau | normale |
| Détection revenue, sinon | Détection rétablie | Tu peux relancer la sieste | normale |
| Envoi en panne ou instable | Envoi des notifications en panne | Pendant une Sieste, les alertes de pleur passent par le service de secours | haute |
| Idem, détection ou micro déjà annoncés en panne | Envoi des notifications en panne | Les alertes ne partent plus | haute |
| Envoi revenu, rien d'autre en panne | Notifications rétablies | Tout fonctionne à nouveau | normale |
| Envoi revenu, sinon | Notifications rétablies | Les notifications partent à nouveau | normale |
| Caméra en panne | Caméra en panne | Plus d'image depuis 14:32 | normale |
| Caméra instable | Caméra instable | L'image se coupe souvent | normale |
| Caméra revenue | Caméra rétablie | L'image est revenue | normale |

Tant que l'heure du Pi n'est pas réglée, aucun texte ne porte d'heure (`docs/features/notifications.md`).

### Quand l'envoi est en panne

La file est vidée par le service des notifications. Tant qu'il est en panne, **le web envoie lui-même ce qui attend** (`status/utils/queue_rescue.py`) : toutes les secondes, les livraisons échues depuis 2 s, avec 4 fils, sous le nom d'expéditeur `web`. La réservation empêche les doublons. Il s'arrête dès qu'un tour du service réussit. Pendant le démarrage du babyphone, il n'agit pas encore. Les alertes de pleur passent aussi par le filet de la détection.

```mermaid
sequenceDiagram
    participant N as marmotte-notifications
    participant W as marmotte-web
    participant F as File d'envoi
    participant T as Téléphone
    N--xW: plus de tour réussi depuis 10 s
    W->>F: réserve ce qui attend depuis 2 s
    W->>T: envoie
    Note over W,F: après 40 s de panne
    W->>F: met en file « Envoi des notifications en panne »
    W->>T: envoie
    N->>W: un tour réussit, le web s'arrête
```

*Le web remplace le service tant qu'il ne réussit plus de tour.*

### Ce que montre l'app

**Écran d'état** : un indicateur « IA : active / arrêtée / inconnue » à côté de « Micro », « Caméra » et « Réseau » ; « Dernière image il y a … » quand l'image n'arrive plus ; « Détection relancée à 14:10 » (ou « Notifications relancées à », « Caméra relancée à »), la dernière panne réparée, pendant 12 h et jusqu'au redémarrage du web ; « Le babyphone n'est pas encore à l'heure ».

Les avertissements, du plus grave au moins grave (`frontend/src/state/failures.ts`) :

| Titre | Détail | Quand |
|---|---|---|
| Les alertes ne peuvent pas partir | Le micro est en panne. | Micro `silent`, test raté, ou avertissement « en panne » |
| Les alertes ne peuvent pas partir | La détection est en panne. | Détection en panne depuis 40 s |
| Aucune alerte ne peut partir | Le babyphone n'a pas internet. | `docs/features/reseau.md` |
| Des pleurs peuvent être manqués | Le micro s'arrête souvent. | Micro instable |
| Des pleurs peuvent être manqués | La détection s'arrête souvent. | Détection instable |
| Envoi des notifications en panne (ou instable) | Pendant une Sieste, les alertes de pleur passent par le service de secours. (ou « Les alertes ne partent plus. ») | Envoi en panne ou instable |

**Sur le live** : seulement le premier de la liste, et rien quand le babyphone ne répond plus. La caméra garde ses messages à elle. « Les alertes continuent. » ne s'affiche que pendant une Sieste, avec un destinataire joignable, sur un état à jour, et sans rien qui coupe les alertes.

### Le redémarrage

« Redémarrer le babyphone » apparaît quand la détection, l'envoi ou un micro muet a un avertissement (40 s de panne, ou 3 en 10 min), en service ou non. Jamais pour la caméra seule ni pour un test du micro raté, et jamais pendant la Maintenance. Il est sur l'écran d'état et, sur un téléphone, sur le live ; sur iPad et PC, du côté de l'état seulement. Tout appareil du nid peut le demander.

La fenêtre « Redémarrer le babyphone ? » dit « Le live sera coupé, jusqu'à 2 min 30. », puis « La Sieste reprendra seule. » ou « La Surveillance reprendra seule. ». L'app affiche ensuite « Le babyphone redémarre… » jusqu'au retour (au plus 3 min). Après le redémarrage, le mode en service reprend comme après tout démarrage.

`POST /api/reboot` (`status/views/reboot.py`) :

| Réponse | Sens |
|---|---|
| 202 | `systemctl reboot` demandé. Une seconde demande du même démarrage dans les 60 s répond 202 sans seconde commande |
| 409 `reboot_not_needed` | « Le babyphone n'a plus rien à réparer. » |
| 409 `maintenance` | « Le babyphone est en maintenance. » |
| 503 `reboot_unavailable` | systemd n'a pas accepté : « Le babyphone n'a pas pu redémarrer. Débranche-le, puis rebranche-le. » |

## Configuration & Utilisation

Aucune variable nouvelle. Constantes du code :

| Constante | Valeur |
|---|---|
| `FAILED_AFTER_S`, `REPEATS`, `REPEAT_WINDOW_S` | 40 s, 3, 600 s |
| `BACK_AFTER_S`, `STEADY_AFTER_S` | 60 s, 600 s |
| `WEB_GRACE_S`, `REPAIRED_SHOWN_S` | 30 s, 12 h |
| `LIVE_STATUS_MAX_AGE_S`, `ROUND_MAX_AGE_S`, `WRITE_CHECK_EVERY_S` | 3 s, 10 s, 60 s |
| `RELAUNCH_AFTER_S`, `RELAUNCH_WAITS_S` | 10 s ; 120, 600, 1800 s |
| `IMAGE_STEADY_S`, `NO_VIEWER_S` | 600 s, 120 s |
| `REBOOT_ONCE_S` | 60 s |

```bash
journalctl -u marmotte-web -f
```

Lignes utiles : `Failure notice queued: kind=…`, `Reboot asked by device …`, `The camera stayed without an image: …`, `The internet is lost: no alert can leave`. Les lignes INFO (dont les « rétabli ») n'apparaissent pas sous Uvicorn avant le lot 11.

**Sur un PC** : avec `MARMOTTE_SIMULATION=true`, le bouton fait un redémarrage simulé. **Sur un PC sous Linux sans cette variable, le bouton redémarre vraiment le PC**, si polkit le permet. Sur un Mac, le web, `python -m marmotte.notifications` et la détection sans `--print` demandent `MARMOTTE_SIMULATION=true`.

## Points d'attention

Ce qui n'est dit nulle part, ou mal :

- **Un web qui ne revient pas** n'est notifié par rien. L'app ouverte dit que le babyphone ne répond pas et sonne au bout de 2 min ; les alertes de pleur partent toujours.
- **Une carte SD qui refuse d'écrire** n'est dite que dans l'app (envoi en panne) : la file est dans la base qui refuse.
- **Une panne de moins de 40 s peut faire manquer un pleur** sans notification. Elle se lit dans l'app.
- **Une panne d'environ 1 min qui revient toutes les 10 min ou plus** sonne à chaque fois, « en panne » puis « rétabli » : environ 12 messages par heure au pire.
- **Une coupure brève juste avant une longue panne** retarde son « rétabli » à 10 min.
- **Une caméra à la demande figée sans spectateur** n'est pas relancée.
- **Un parent qui revient sur une caméra en panne** peut attendre jusqu'à environ 28 min la relance suivante, si les 2 min sans spectateur n'ont pas été observées (go2rtc muet).
- **La relance de go2rtc coupe le live de tout le monde.** Avec l'app, mesuré une fois sur le Pi : relance 15 s après le gel (5 s pour voir la panne, puis 10 s), image de retour à 20 s.
- **Un envoi du web bloqué** (une résolution DNS qui ne répond pas) : tant qu'il dure, le web ne lance aucun autre tour de secours. Les alertes de pleur gardent le filet de la détection.
- **go2rtc muet au moins un tour sur six** : pas de réparation du préchargement.
- **Envoi en panne** : un tour qui attend ses envois compte comme réussi ; un blocage des envois n'est vu qu'après 60 s.
- **Redémarrer sur un partage d'iPhone** peut laisser le babyphone sans réseau (entrée 59 du backlog).

## Tests & Vérification

```bash
cd backend && uv run pytest marmotte/status marmotte/live marmotte/notifications marmotte/common marmotte/base -m "not hardware and not model and not bench"
cd frontend && npx vitest --run
cd frontend && npm run build && npm run e2e        # dont e2e/failures.spec.ts
```

Essai à la main, sur le PC puis sur le Pi : `docs/runbooks/tester-la-surveillance.md`.

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/common/service_notify.py` | Signe de vie vers systemd |
| `system/marmotte/*.service`, `system/polkit/50-marmotte.rules` | Chien de garde, droits |
| `backend/marmotte/status/utils/failures.py` | Règles d'une panne, sans Django |
| `backend/marmotte/status/utils/failure_watch.py`, `failure_notices.py`, `mic_incidents.py` | Suivi, messages |
| `backend/marmotte/status/utils/queue_rescue.py` | Envoi par le web |
| `backend/marmotte/common/round_status.py` | Dernier tour réussi des notifications |
| `backend/marmotte/live/utils/camera_repair.py`, `camera_watch.py` | Relance de go2rtc |
| `backend/marmotte/status/utils/reboot.py`, `systemctl.py`, `status/views/reboot.py` | Redémarrage |
| `backend/marmotte/notifications/utils/texts.py` | Textes |
| `frontend/src/state/{failures,restart}.ts`, `components/{FailureWarning,RebootButton,StatusScreen}.tsx` | L'app |

## Références

- Issue #12. Exigences : F-42, F-44. Décisions : D155 à D161.
- Voir aussi : `docs/features/temperature.md`, `docs/features/modes-et-etat.md`, `docs/features/live.md`, `docs/features/notifications.md`, `docs/features/reseau.md`, `docs/runbooks/tester-la-surveillance.md`.
