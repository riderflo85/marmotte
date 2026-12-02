# Lot 4 : service web socle — design

> **Statut** : du 2026-11-30, relu (questions d'un constructeur réglées), à valider par l'auteur. Plan d'exécution : à écrire après validation. Issue : #6.

## Intention

Construire le cœur de `marmotte-web` que l'app du lot 6 utilisera : le démarrage du babyphone, la mise en place, les modes Sieste et Surveillance silencieuse, les tests du micro, les pannes de micro et de caméra, les réglages, les destinataires, et l'état poussé en temps réel par SSE. Le but : que les parents sachent toujours dans quel mode est le babyphone et s'il peut les prévenir, et qu'**aucune panne du service web ne coupe les alertes**. Livrable : les modes, la mise en place, les tests du micro et le compte à rebours fonctionnent en simulation sur le PC ; le flux SSE est testé.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - au démarrage, le babyphone attend le réseau, la caméra et le micro, au plus ~2 min (D100), puis attend la mise en place, ou reprend seul le mode en service avant l'arrêt (D105, D106) ;
  - un parent lance la Sieste avec un compte à rebours (30 s par défaut, réglable) ou la Surveillance silencieuse, sans compte à rebours ni durée (D101, D108), et y met fin (« Terminer », F-57) ;
  - le micro est testé sans personne en continu, et avec un bruit du parent sur 5 s à la demande (D102) ; un micro en panne rend la Sieste impossible et prévient les destinataires (D103) ;
  - une caméra en panne s'affiche et peut être acceptée, sans jamais bloquer la Sieste (D104) ;
  - API des réglages (sensibilité, pause anti-rafale, caméra permanente ou à la demande, correction de température, durée du compte à rebours) et des destinataires (au moins un en service, « Je prends les alertes », gestion croisée : F-32 à F-35, D107) ;
  - la détection suit le vrai mode et les réglages, sans jamais attendre la base dans la boucle du micro ;
  - l'état complet arrive à l'app ouverte par SSE, en moins d'une seconde après un changement ;
  - entrée 14 du backlog réglée : retirer deux fois un destinataire n'envoie qu'un seul « Alertes coupées ».
- **Non-objectifs** (autres lots) :
  - écrans de l'app (mise en place, mode, avertissements) : lot 6 ;
  - vraie caméra (go2rtc) et son état réel : lot 5 ; vrai état du réseau : lots 7 et 9 ; ici, des versions simulées ;
  - relance des services en panne et notification « IA en panne » (F-44) : lot 10 ; services systemd : lot 11 ;
  - protection de l'API par la clé d'appareil, identité du téléphone qui appelle : lot 8 ;
  - entrée en Maintenance par une mise à jour : lot 11 (le lot 4 fournit seulement l'état et les fonctions internes) ;
  - capteur de température (la correction est seulement gardée) : lot 10.
- **Anti-objectifs** :
  - un arrêt ou un plantage de `marmotte-web` coupe les alertes, ou fait rejouer un compte à rebours pendant une Sieste ;
  - la boucle du micro attend la base ou un fichier ;
  - le niveau du micro ou les signes de vie écrits sur la carte SD (D95) ;
  - le saut d'heure du démarrage (synchronisation par internet) fausse un compte à rebours ou l'attente de 2 min ;
  - deux notifications pour un même événement (deux boucles, un redémarrage du web en plein incident).

## Contraintes

- Python 3.14, Django 6, django-ninja 1.8 (SSE intégré : `ninja.streaming.SSE`), Uvicorn, SQLite en WAL ; pyright `standard`, ruff (règles de `CLAUDE.md`), un fichier par objet dans chaque dossier.
- Aucune dépendance nouvelle prévue.
- Matériel derrière une interface, avec une version simulée (P63) : horloge du démarrage, caméra, réseau.
- Une seule instance du service web (une seule boucle interne).
- Les trois services Python partagent la base (D95) ; ce qui change sans arrêt passe par la mémoire vive.

## Approches

Ce qui distingue les approches : **comment le web, la détection (et plus tard les autres services) partagent le mode et l'état en direct.**

| | Principe | Pour | Contre |
|---|---|---|---|
| **A. La base garde le mode, un fichier en mémoire vive porte le direct** (retenue) | Mode, réglages, destinataires et résultats des tests en SQLite ; seul le web les change ; la détection relit chaque seconde et calcule elle-même le mode avec la même fonction. Le direct (niveau, micro muet, signe de vie) passe par un fichier que la détection réécrit en mémoire vive | Une panne du web ne coupe jamais les alertes ; services démarrés dans n'importe quel ordre ; rien à installer ; débogage avec `cat` | Jusqu'à ~1 s pour qu'un changement atteigne la détection et l'app |
| B. Le web commande et envoie le mode aux autres | Socket Unix ou HTTP local du web vers la détection | Changement instantané, une seule source | Web arrêté : la détection ne connaît plus le mode, il faut un repli qui recopie la logique ; connexions et droits à gérer ; contraire à D82 |
| C. Tout en base, le direct compris | Le niveau du micro écrit chaque seconde en SQLite | Un seul canal | ~86 000 écritures par jour sur la carte SD (exclu par D95), plus de verrous |

Écarté : un courtier de messages (Redis…), pour les raisons de D95.

**Choix de l'auteur : A** (2026-11-30).

## Décisions de l'auteur (2026-11-30)

Consignées dans le journal privé des décisions, et reportées dans les specs (F-08, F-11 à F-14, F-32 amendées ; F-56 à F-60) :

- **D100** : attente du réseau, de la caméra et du micro au démarrage, **au plus ~2 min**.
- **D101** : **mise en place** dans l'app (cadrage, test du micro, choix du mode), qui peut être passée ; le parent lance la Sieste (compte à rebours, 30 s par défaut, réglable) ou la Surveillance silencieuse (sans compte à rebours).
- **D102** : deux tests du micro, sans personne et avec un bruit du parent (5 s).
- **D103** : micro en panne : Sieste impossible, notification, seule la Surveillance peut être lancée.
- **D104** : caméra en panne : avertissement, acceptable, jamais une condition de la Sieste.
- **D105** : après un redémarrage, reprise du mode en service ; bouton « Terminer ».
- **D106** : Sieste et Surveillance silencieuse séparées ; « Babyphone démarré en Surveillance » après un redémarrage en Surveillance.
- **D107** : au moins un destinataire tant que le babyphone est en service ; lancer un mode sans destinataire est refusé.
- **D108** : Surveillance silencieuse sans durée (D32 et F-14 retirés pour la V1).
- **D88 complété** : textes du tableau « Textes » ci-dessous, dont « Alertes activées » pour un destinataire réactivé.
- **P74** (précisions de Claude acceptées) : terme « en service » ; « Terminer » possible pendant le compte à rebours, en Sieste et en Surveillance ; durée du compte à rebours en réglage, modifiable au lancement ; « Micro en panne » en priorité haute ; au retour du micro, la Sieste retrouve ses alertes, la Surveillance reste en Surveillance.
- Approche A ; boucle SSE commune, Uvicorn en un seul processus, étapes de la mise en place gérées par l'app, numéro du téléphone dans la requête jusqu'au lot 8, notifications de mode à tous les destinataires jusqu'au lot 8, caméra et réseau simulés (« ok pour le reste »).

## Vue d'ensemble

```mermaid
flowchart LR
    MIC["Boucle du micro<br/>(détection)"] -- "chaque tranche" --> LIVE["/run/marmotte/detection.json<br/>(mémoire vive)"]
    READ["Fil de lecture<br/>(détection, 1 s)"] -- "lit" --> DB[("SQLite<br/>ModeState, Preferences,<br/>Phone")]
    READ -- "instantané" --> MIC
    API["API ninja<br/>(web)"] -- "écrit" --> DB
    TICK["Boucle du web<br/>(0,5 s)"] -- "lit" --> LIVE
    TICK -- "lit / écrit" --> DB
    TICK -- "met en file" --> Q[("Notification<br/>Delivery")]
    API -- "met en file" --> Q
    TICK -- "état" --> SSE["/api/state/events<br/>(SSE)"]
    SSE --> APP["App des parents"]
```

- **Seul le web écrit** le mode, les réglages et les destinataires (API et boucle interne).
- **Tout le monde calcule le mode avec la même fonction pure** (`effective_mode`), à partir de la ligne `ModeState`, de l'identifiant du démarrage et du temps écoulé depuis l'allumage. La détection n'a donc besoin du web ni pour finir un compte à rebours, ni pour reprendre la Sieste après un redémarrage (repli du § « Démarrage »).
- **Le direct** (niveau du micro, micro muet, signe de vie) ne touche jamais la carte SD.

## L'horloge du démarrage

Le Pi n'a pas d'horloge qui garde l'heure éteint : au démarrage, son heure est fausse jusqu'à la synchronisation par internet, puis elle saute. Les délais du lot 4 (attente de 2 min, compte à rebours, fenêtre du test du micro) se mesurent donc avec **le temps écoulé depuis l'allumage** (`time.clock_gettime(time.CLOCK_BOOTTIME)`), que l'heure ne fait pas bouger et qui est le même pour tous les processus. Ces délais ne survivent pas à un redémarrage, et n'en ont pas besoin : après un redémarrage, tout repart du début.

Pour savoir si un délai écrit en base date **de ce démarrage-ci**, on garde avec lui l'**identifiant du démarrage** (`/proc/sys/kernel/random/boot_id`, un UUID tiré au hasard à chaque allumage).

Interface `BootClock` (dans `marmotte/modes/utils/boot.py`) :

```python
@dataclass(frozen=True)
class BootReading:
    boot_id: str
    """Identifier of the current boot."""
    uptime_s: float
    """Seconds since the boot, CLOCK_BOOTTIME (not moved by the clock of the day)."""

class BootClock(Protocol):
    def read(self) -> BootReading: ...
```

- `SystemBootClock` : `/proc/sys/kernel/random/boot_id` (lu une fois) et `CLOCK_BOOTTIME`.
- `SimulatedBootClock` (simulation sur le PC, § « Simulation ») : identifiant et instant de « démarrage » lus dans `RUN_DIR/simulation.json` ; `uptime_s = CLOCK_MONOTONIC - instant`. Une commande simule un redémarrage en changeant les deux.

## Les états et les modes

Enumérations (`marmotte/common/enums.py`) :

- `Mode` (ce que fait le babyphone, lu par la détection) : `starting`, **`setup`** (nouveau : mise en place, pas en service), `countdown`, `sieste`, `silent`, `maintenance`. Seul `sieste` déclenche des alertes.
- **`Service`** (nouveau : ce que les parents ont lancé, gardé après un redémarrage) : `none`, `sieste`, `silent`.

### La ligne `ModeState` (une seule ligne, `pk=1`)

| Champ | Type | Rôle |
|---|---|---|
| `service` | `Service` | Mode lancé par les parents ; `none` après « Terminer » ou à la première mise en route |
| `boot_id` | texte, vide au départ | Démarrage dont le web a déjà fait le démarrage (attente, reprise, notification) |
| `countdown_ends_at_s` | réel, facultatif | Fin du compte à rebours, en secondes depuis l'allumage du démarrage `boot_id` |
| `countdown_s` | entier | Durée du compte à rebours du lancement en cours (pour le repli de la détection) |
| `maintenance` | booléen | Mise à jour en cours (posé et retiré par le lot 11) |
| `mic_test_failed` | booléen | Dernier test avec un bruit raté : le micro reste en panne jusqu'à un test réussi |
| `mic_failure_notified` | booléen | « Micro en panne » déjà envoyé pour l'incident en cours (pas de doublon après un redémarrage du web) |
| `camera_failure_accepted` | booléen | Panne de caméra acceptée par un parent ; remis à faux quand la caméra revient |
| `updated_at` | date | Dernière écriture |

Chaque champ a son `help_text` (règle de `CLAUDE.md`). La ligne est créée par une **migration de données** (de même pour `Preferences`) : les services la trouvent toujours. Écrite seulement par le web, dans des transactions courtes.

### Le calcul du mode

Fonction pure, sans Django, dans `marmotte/modes/utils/machine.py`, utilisée par le web et la détection :

```python
STARTUP_MAX_S = 120.0
"""Longest wait for the network, the camera and the micro after the boot (D100)."""

def effective_mode(state: ModeSnapshot, boot: BootReading) -> Mode:
    if state.maintenance:
        return Mode.MAINTENANCE
    if state.boot_id != boot.boot_id:  # this boot is not handled by the web yet
        match state.service:
            case Service.SILENT:
                return Mode.SILENT  # resumes at once (D106)
            case Service.SIESTE if boot.uptime_s >= STARTUP_MAX_S + state.countdown_s:
                return Mode.SIESTE  # the web never came: resume alone (anti-objective)
            case _:
                return Mode.STARTING
    match state.service:
        case Service.NONE:
            return Mode.SETUP
        case Service.SILENT:
            return Mode.SILENT
        case Service.SIESTE if state.countdown_ends_at_s is not None and boot.uptime_s < state.countdown_ends_at_s:
            return Mode.COUNTDOWN
        case Service.SIESTE:
            return Mode.SIESTE
```

`ModeSnapshot` est une dataclass figée qui copie les champs utiles de `ModeState` (la détection la garde en mémoire).

### Transitions

```mermaid
stateDiagram-v2
    [*] --> starting : allumage
    starting --> setup : prêt ou 2 min, rien en service
    starting --> countdown : prêt ou 2 min, Sieste en service (reprise)
    starting --> silent : Surveillance en service (reprise immédiate)
    setup --> countdown : « Lancer la sieste »
    setup --> silent : « Lancer la surveillance »
    countdown --> sieste : fin du compte à rebours
    countdown --> silent : « Lancer la surveillance »
    sieste --> silent : « Lancer la surveillance »
    silent --> countdown : « Lancer la sieste »
    countdown --> setup : « Terminer »
    sieste --> setup : « Terminer »
    silent --> setup : « Terminer »
    setup --> maintenance : mise à jour (lot 11)
    silent --> maintenance : mise à jour (lot 11)
```

| Action | Écrit | Refusée (409) si | Notification |
|---|---|---|---|
| Lancer la Sieste (`countdown_s` facultatif, sinon le réglage) | `service=sieste`, `boot_id` courant, `countdown_s`, `countdown_ends_at_s = uptime + countdown_s` | Maintenance ; micro pas `ok` ; aucun destinataire ; déjà en `countdown` ou `sieste` | « Sieste lancée » |
| Lancer la Surveillance | `service=silent`, `countdown_ends_at_s` vide, `boot_id` courant | Maintenance ; aucun destinataire ; déjà en `silent` | « Surveillance silencieuse » |
| Terminer | `service=none`, `countdown_ends_at_s` vide | Pas en service | « Sieste terminée » ou « Surveillance terminée » |

Lancer un mode pendant `starting` est permis (le parent est connecté, donc le réseau marche) : le web marque alors le démarrage comme fait. La Maintenance n'a pas d'API publique : `enter_maintenance()` (refusée en Sieste et en compte à rebours, F-53) et `leave_maintenance()` sont des fonctions pour le lot 11.

### Démarrage (D100, D105, D106)

À chaque tour, la boucle du web regarde si le démarrage courant est fait (`ModeState.boot_id == boot.boot_id`). S'il ne l'est pas, elle attend que **le micro soit `ok`, la caméra `ok` et le réseau `ok`**, ou que **2 min** se soient écoulées depuis l'allumage, puis, dans une transaction :

- `service=sieste` : `countdown_ends_at_s = min(uptime + countdown_s, STARTUP_MAX_S + durée gardée dans la ligne)`, où `countdown_s` est la préférence (la nouvelle durée, qui remplace ensuite celle de la ligne) et la durée gardée est celle du lancement d'avant l'arrêt, lue avant d'être remplacée (amendé le 2026-12-02 : le plafond avec la préférence remettait en compte à rebours une Sieste que la détection avait déjà reprise, quand le lancement n'avait pas la durée de la préférence) : jamais après le repli de la détection, pour qu'un web en retard ne remette pas en compte à rebours une Sieste déjà reprise. Notification « Babyphone redémarré, sieste reprise » si le micro est `ok` ; sinon la Sieste reprend quand même (la détection écoute, les alertes repartent si le micro revient), mais c'est **« Micro en panne »** qui part, pour ne jamais annoncer « alertes actives » à tort ;
- `service=silent` : notification « Babyphone démarré en Surveillance » (le mode était déjà `silent`), suivie de « Micro en panne » si le micro n'est pas `ok` ;
- `service=none` : rien à envoyer, le mode devient `setup` ;
- dans tous les cas, `boot_id` = démarrage courant.

**Repli si le web ne démarre jamais** : la détection, qui calcule le même mode, passe seule en Sieste à `STARTUP_MAX_S + countdown_s` après l'allumage (2 min 30 avec le réglage par défaut). Aucune notification ne part alors (c'est le web qui les écrit) : le lot 10 surveillera le web.

## L'état en direct de la détection

La détection réécrit, **à chaque tranche de son (~0,49 s)**, un petit fichier JSON dans le **dossier d'exécution** `RUN_DIR` (en mémoire vive : rien n'use la carte SD) :

```json
{
  "pid": 1234,
  "boot_id": "…",
  "uptime_s": 812.4,
  "listening_s": 95.1,
  "level_db": -61.8,
  "floor_db": -63.0,
  "mic_silent": false,
  "recent": [[808.0, -62.1], [808.5, -61.9], "… (les ~12 dernières tranches, 6 s)"]
}
```

- **Écriture atomique** : fichier temporaire dans le même dossier, puis `os.replace` (le lecteur ne voit jamais un fichier à moitié écrit).
- **Fraîcheur** : un fichier d'un autre démarrage, ou plus vieux que **3 s**, veut dire que la détection ne tourne pas.
- `listening_s` : secondes d'écoute depuis le (re)démarrage de la détection.
- Module partagé `marmotte/common/live_status.py` : `LiveStatus` (dataclass), `write_live_status(path, status)`, `read_live_status(path) -> LiveStatus | None` (fichier absent, illisible ou d'une autre version : `None`).
- La détection écrit le fichier depuis la boucle du micro, sans jamais attendre : une écriture qui échoue est journalisée au plus une fois par minute, et la boucle continue.

**`RUN_DIR`** (réglage `MARMOTTE_RUN_DIR`) : par défaut `$XDG_RUNTIME_DIR/marmotte` (en mémoire vive sur Linux, par utilisateur : `/run/user/1000/marmotte`), sinon `DATA_DIR/run`. Au lot 11, systemd fournira `/run/marmotte` (`RuntimeDirectory=`).

## Le micro

État du micro vu par le web (`MicStatus`) :

| Valeur | Quand |
|---|---|
| `ok` | Fichier frais, la détection écoute depuis au moins 2 s, **toutes les tranches des 2 dernières secondes ont un vrai signal** (au-dessus de −100 dBFS, le seuil de `MicHealth`), et pas de test avec un bruit raté |
| `silent` | Fichier frais, `mic_silent` vrai (10 s de silence parfait, `MicHealth` du lot 2) |
| `test_failed` | `ModeState.mic_test_failed` vrai (prime sur `ok`) |
| `unknown` | Pas de fichier frais (détection arrêtée), détection qui vient de (re)démarrer, ou signal ni franc ni muet depuis 10 s : « vérification du micro » |

- **Test sans personne** (D102) : c'est l'état ci-dessus, en continu. Il demande une preuve que le micro marche (un vrai signal), pas seulement l'absence de 10 s de silence : un micro débranché n'est jamais `ok`, même juste après un redémarrage de la détection. Au démarrage, la Sieste attend `ok`.
- **Panne** : `silent` ou `test_failed` (et `unknown` à la fin de l'attente de 2 min, pour l'affichage). La Sieste ne peut plus être lancée.
- **Un incident** est une panne continue pendant un même démarrage. `mic_failure_notified` est remis à faux au retour du micro et à chaque nouveau démarrage (quand le web fait le démarrage).
- **« Micro en panne »** part quand le babyphone est en service, le micro en panne, et l'incident pas encore notifié : donc aussi juste après « Surveillance silencieuse », si on lance la Surveillance avec un micro déjà en panne (l'autre parent l'apprend). Pendant `starting`, rien ne part avant que le web ait fait le démarrage (pas de paire « panne » puis « alertes actives »).
- **Retour** : `ok` pendant **5 s** de suite (pour ne pas sonner à chaque coupure brève). Si « Micro en panne » avait été envoyé : « Micro rétabli » avec le texte de la Sieste en `countdown` ou `sieste`, avec « Tu peux relancer la sieste » sinon (Surveillance, ou plus en service). En Sieste, les alertes n'ont jamais cessé côté détection : seul l'affichage et la notification changent.
- `unknown` en service (détection arrêtée) n'envoie rien au lot 4, sauf au démarrage (ci-dessous) : c'est la panne « IA » du lot 10 (F-44).

### Test avec un bruit du parent (5 s)

1. `POST /api/mic-test` (refusé si un test tourne déjà, 409 ; si la détection ne tourne pas, 503) : le web retient `started_s` et `floor_db` (lus dans le fichier) en mémoire.
2. Pendant 5 s, le flux SSE envoie le niveau du son (pour une jauge dans l'app).
3. À la fin, le web relit le fichier et garde les tranches de `recent` comprises dans la fenêtre. **Réussi** si l'une d'elles dépasse le bruit de fond du début d'au moins **12 dB** (valeur à régler sur le Pi). Détection arrêtée pendant la fenêtre (fichier trop vieux) : résultat `unavailable`, sans effet sur l'état du micro.
4. Réussi : `mic_test_failed=false` ; raté : `mic_test_failed=true` (micro en panne jusqu'à un test réussi, même après un redémarrage).

L'état du test (`idle`, `running`, `passed`, `failed`, `unavailable`) vit dans la mémoire du web et part dans le flux SSE ; le dernier résultat reste affiché jusqu'au test suivant.

## Caméra et réseau

Interfaces simples, versions simulées au lot 4 :

```python
class ComponentStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    UNKNOWN = "unknown"

class CameraProbe(Protocol):
    def status(self) -> ComponentStatus: ...

class NetworkProbe(Protocol):
    def status(self) -> ComponentStatus: ...
```

- Lot 4 : `SimulatedCameraProbe` et `SimulatedNetworkProbe` lisent `RUN_DIR/simulation.json` (`ok` par défaut) ; hors simulation, la caméra renvoie `unknown` et le réseau `ok`, jusqu'aux lots 5 et 9.
- **Panne de caméra acceptée** (D104) : `POST /api/camera/accept-failure` (409 si la caméra n'est pas en panne) pose `camera_failure_accepted` ; la boucle du web le remet à faux dès que la caméra revient `ok`.
- En caméra à la demande (F-31, lot 5), une caméra en veille n'est pas une panne : le lot 5 ajoutera l'état `standby`.

## Réglages (`Preferences`, une seule ligne)

Module `marmotte/preferences/` (`marmotte/settings/` est pris par les réglages de Django).

| Champ | Défaut | Bornes | Utilisé par |
|---|---|---|---|
| `sensitivity` | `medium` | `low`, `medium`, `high` | détection (F-23), tout de suite |
| `anti_burst_pause_s` | 60 | 30 à 600 | détection (F-21), tout de suite |
| `camera_on_demand` | faux | — | lot 5 (F-31) |
| `temperature_offset_c` | 0,0 | −5,0 à +5,0 | lot 10 (F-41) |
| `countdown_s` | 30 | 5 à 300 | lancement de la Sieste (F-11) |

`GET /api/preferences`, `PATCH /api/preferences` (champs facultatifs, 422 hors bornes).

## Destinataires (F-32 à F-35, D107)

Module `marmotte/phones/` (le modèle `Phone` existe).

- `GET /api/phones` : `id`, `name`, `receives_alerts`, `subscription_valid`.
- `PATCH /api/phones/{id}` `{"receives_alerts": bool}` :
  - déjà dans cet état : rien, 200 (**entrée 14 du backlog**) ;
  - `false` sur le dernier destinataire alors que le babyphone est **en service** (`ModeState.service != none`) : 409 ;
  - `false` : `remove_recipient()` (« Alertes coupées ») ; `true` : « Alertes activées » à ce téléphone seul.
- `POST /api/phones/{id}/take-alerts` (« Je prends les alertes », F-33) : ce téléphone devient le seul destinataire, dans une transaction ; chacun des autres reçoit « Alertes coupées ».
- « Dernier destinataire » (pour un retrait) : téléphone avec `receives_alerts` vrai, que son abonnement soit valide ou non (l'abonnement invalide, c'est F-37).
- **Lancer un mode** demande au moins un destinataire **qui peut recevoir** (`recipients()` du lot 3 : abonnement valide) : `no_recipient` si aucun téléphone n'est destinataire, `no_valid_recipient` si aucun destinataire n'a d'abonnement valide (l'app dira d'ouvrir Marmotte sur ce téléphone, qui renvoie son abonnement à l'ouverture). Le comptage et le changement se font dans la même transaction (`IMMEDIATE` : deux requêtes ne peuvent pas retirer chacune « l'avant-dernier »).
- Jusqu'au lot 8, le téléphone est désigné par son `id` dans l'adresse (celui que rend `POST /api/notifications/subscriptions`).

## Textes (D88, validés par l'auteur le 2026-11-30)

Nouveaux types de `NotificationKind`, priorité normale sauf mention ; titre et texte écrits par le Pi (format déclaratif, D98) ; `HH:MM` à l'heure du babyphone ; `navigate_path="/"`.

| Type | Quand | Titre | Texte |
|---|---|---|---|
| `SIESTE_STARTED` | Sieste lancée | Sieste lancée | Alertes actives à 14:32 (fin du compte à rebours) |
| `SILENT_STARTED` | Surveillance lancée | Surveillance silencieuse | Alertes coupées depuis 14:32 |
| `SIESTE_ENDED` | Terminer en Sieste ou compte à rebours | Sieste terminée | Plus d'alertes depuis 14:32 |
| `SILENT_ENDED` | Terminer en Surveillance | Surveillance terminée | Terminée à 14:32 |
| `SIESTE_RESUMED` | Reprise après un redémarrage | Babyphone redémarré | Sieste reprise, alertes actives à 14:32 |
| `SILENT_RESUMED` | Reprise après un redémarrage | Babyphone démarré en Surveillance | Les alertes restent coupées |
| `MIC_FAILED` (**haute**) | Micro en panne, en service | Micro en panne | Les alertes ne fonctionnent plus depuis 14:32 |
| `MIC_RESTORED` | Micro revenu, en Sieste | Micro rétabli | Les alertes fonctionnent à nouveau |
| `MIC_RESTORED_SILENT` | Micro revenu, en Surveillance | Micro rétabli | Tu peux relancer la sieste |
| `RECIPIENT_ADDED` | Destinataire réactivé | Alertes activées | Tu reçois les alertes du babyphone |

Destinataires : `recipients()` du lot 3 (y compris le téléphone qui a fait le changement, jusqu'au lot 8). Ces textes sont « Définitif » dans la spec (§ 15).

## API (sans protection jusqu'au lot 8)

| Route | Réponse | Rôle |
|---|---|---|
| `GET /api/state` | `StateOut` | L'état complet, une fois |
| `GET /api/state/events` | SSE de `StateOut` | L'état poussé en temps réel |
| `POST /api/modes/sieste` `{"countdown_s": int \| null}` | 200 `StateOut`, 409 | Lancer la Sieste |
| `POST /api/modes/silent` | 200 `StateOut`, 409 | Lancer la Surveillance silencieuse |
| `POST /api/modes/end` | 200 `StateOut`, 409 | Terminer |
| `POST /api/mic-test` | 202 `StateOut`, 409, 503 | Lancer le test avec un bruit |
| `POST /api/camera/accept-failure` | 200 `StateOut`, 409 | Accepter la panne de caméra |
| `GET`, `PATCH /api/preferences` | `PreferencesOut`, 422 | Réglages |
| `GET /api/phones`, `PATCH /api/phones/{id}`, `POST /api/phones/{id}/take-alerts` | `PhoneOut`, 404, 409 | Destinataires |

Un 409 porte un code lisible par l'app (`{"detail": "…", "code": "mic_not_ok"}`) : `maintenance`, `mic_not_ok`, `no_recipient`, `no_valid_recipient`, `already_running`, `not_in_service`, `last_recipient`, `test_running`, `camera_not_failed`.

### `StateOut`

```json
{
  "mode": "countdown",
  "service": "sieste",
  "countdown_remaining_s": 24.5,
  "startup_remaining_s": null,
  "mic": {"status": "ok", "level_db": null},
  "mic_test": {"state": "idle", "remaining_s": null},
  "camera": {"status": "ok", "failure_accepted": false},
  "network": {"status": "ok"},
  "recipients": [{"id": 1, "name": "iPhone", "receives_alerts": true, "subscription_valid": true}],
  "sieste_blocked_by": [],
  "silent_blocked_by": [],
  "version": "0.1.0"
}
```

- Les durées sont **relatives** (`…_remaining_s`) : l'horloge du téléphone peut différer de celle du Pi ; l'app décompte elle-même à partir de la réception.
- `mic.level_db` n'est rempli que pendant un test avec un bruit (la jauge) : sinon il changerait à chaque tour et le flux enverrait sans arrêt.
- `sieste_blocked_by` et `silent_blocked_by` listent les codes ci-dessus : l'app grise le bouton et affiche l'explication (F-32, F-59).

## Temps réel (SSE)

- `GET /api/state/events` : vue **asynchrone** (générateur `async`), `response=SSE[StateOut]` de django-ninja.
- La boucle du web reconstruit `StateOut` toutes les **0,5 s** et le garde en mémoire ; chaque connexion relit ce dernier état toutes les 0,5 s et l'envoie **s'il a changé** (les champs `…_remaining_s`, qui baissent à chaque tour, ne comptent pas comme un changement ; ils sont recalculés à l'envoi), et de toute façon **toutes les 15 s** (signe de vie, qui garde la connexion ouverte à travers les box et montre à l'app que le babyphone répond, F-43).
- Premier message envoyé tout de suite à la connexion. Le navigateur se reconnecte seul après une coupure (`EventSource`).
- À la déconnexion du téléphone, Django annule le générateur (`asyncio.CancelledError`) : rien à nettoyer, il ne tient aucune ressource.

## La boucle du web

Une tâche `asyncio` lancée au démarrage d'Uvicorn, toutes les 0,5 s :

1. lit l'horloge du démarrage, `ModeState`, `Preferences`, le fichier de la détection, la caméra et le réseau ;
2. fait le démarrage s'il ne l'est pas encore (§ « Démarrage ») ;
3. suit le micro (panne, retour, notifications) et termine un test avec un bruit arrivé à échéance ;
4. remet à faux `camera_failure_accepted` si la caméra est revenue ;
5. reconstruit `StateOut` pour le SSE.

- **Démarrage et arrêt** : Django ne gère pas le « cycle de vie » ASGI (`lifespan`). `marmotte/asgi.py` enveloppe l'application Django dans une petite application ASGI qui répond aux messages `lifespan.startup` (lance la tâche) et `lifespan.shutdown` (l'annule et attend sa fin), et passe tout le reste à Django.
- Les accès à la base passent par `sync_to_async` (l'ORM est synchrone) ; tout le travail d'un tour est une fonction synchrone, testable sans `asyncio`.
- **Une seule boucle** : un verrou de fichier (`fcntl.flock` sur `RUN_DIR/web.lock`) ; une seconde instance du web (lancée par erreur) sert l'API sans boucle, le journalise, et retente le verrou toutes les 5 s (elle prend la relève si la première s'arrête).
- Une erreur dans un tour est journalisée (au plus une fois par minute pour la même erreur) ; la boucle continue.

## La détection

- **Fil de lecture** (`marmotte/detection/mode_reader.py`) : toutes les secondes, lit `ModeState` et `Preferences` et remplace un instantané (`ModeSnapshot`, sensibilité, pause). La boucle du micro ne lit que cet instantané en mémoire. Si la base ne répond pas, l'instantané précédent reste (avertissement au plus une fois par minute). **Pas d'instantané du tout** (base illisible dès le départ) : mode `sieste`, le cas sûr.
- `mode_provider` du pipeline = `lambda: effective_mode(reader.snapshot, boot_clock.read())` : la fin du compte à rebours tombe à l'heure, sans attendre la lecture suivante.
- **Réglages à chaud** : `DetectionPipeline.reconfigure(sensitivity, pause_s)` change les seuils de la fenêtre glissante et la pause anti-rafale, sans vider la fenêtre ni la pause en cours ; la boucle l'appelle entre deux tranches quand l'instantané a changé.
- **Fichier en direct** : écrit à chaque tranche par `service.run` (rappel `on_hop`).
- `--print` (banc, essais sans base) : mode fixé à `sieste`, pas de fichier, comme avant ; `--sensitivity` ne vaut que pour `--print`.
- Le fil de lecture ferme sa connexion à la base à chaque tour (règle des tests à fils, `CLAUDE.md`).

## Uvicorn

- **Un seul processus** (`--workers 1`, valeur par défaut) : la boucle et l'état SSE vivent dans le processus.
- **`--timeout-graceful-shutdown 3`** : à l'arrêt ou au rechargement, Uvicorn attend la fin des requêtes en cours ; une connexion SSE ne finit jamais seule, il faut donc une limite.
- Commande de développement : `uv run uvicorn marmotte.asgi:application --reload --timeout-graceful-shutdown 3` ; recette `just web`. Le service systemd et le HTTPS viendront aux lots 7 et 11.

## Simulation sur le PC (livrable)

- `MARMOTTE_SIMULATION=true` (dans `backend/.env.example` pour le PC ; faux par défaut) : horloge du démarrage, caméra et réseau simulés, lus dans `RUN_DIR/simulation.json`.
- Commande `uv run python manage.py simulate <quoi>` :
  - `reboot` : nouvel identifiant de démarrage, temps depuis l'allumage remis à zéro ;
  - `camera ok|failed`, `network ok|failed` ;
  - `show` : affiche l'état simulé.
- Micro : la détection lancée sur un fichier au rythme réel (`--wav … --loop --realtime`, nouvelle option : aujourd'hui `WavFileSource` lit aussi vite que le processeur le permet) donne un micro `ok` ; un fichier de silence parfait donne `silent` au bout de 10 s ; arrêter la détection donne `unknown`.
- **Livrable** : avec le web, la détection et le service de notifications lancés, `curl -N` sur `/api/state/events` et `/api/docs` pour les actions, on parcourt : démarrage → mise en place → test du micro → Sieste avec compte à rebours → Surveillance → Terminer ; redémarrage simulé en Sieste et en Surveillance ; caméra en panne acceptée ; micro muet en Sieste (notification) puis rétabli. La procédure va dans la doc de fonction.
- Essai facultatif sur le Pi (vrai micro) : débrancher le micro en Sieste, la notification arrive ; le rebrancher.

## Tests automatiques

- `effective_mode` : table de cas (chaque mode, démarrage fait ou non, repli de la détection, maintenance prioritaire).
- Transitions : chaque action et chaque refus (409 et son code), notifications mises en file (types, destinataires).
- Démarrage : prêt avant 2 min, 2 min sans caméra, reprise en Sieste et en Surveillance, première mise en route, une seule notification même si la boucle tourne deux fois.
- Micro : passages `ok` → `silent` → `ok` avec les 5 s, une seule « Micro en panne » par incident (même après une nouvelle boucle), test avec un bruit réussi, raté, `unavailable`.
- Fichier en direct : écriture atomique, fichier absent, vieux, d'un autre démarrage, abîmé.
- Destinataires : dernier destinataire en service (409), hors service (permis), deux retraits (une seule notification, entrée 14), « Je prends les alertes ».
- Réglages : bornes (422), lecture par la détection, `reconfigure` sans perte de la fenêtre.
- SSE : premier message, envoi au changement, signe de vie à 15 s, sans boucle réelle (état et horloge injectés) ; une vraie connexion par le client asynchrone de Django.
- Détection : instantané gardé quand la base échoue, mode `sieste` sans instantané, fin du compte à rebours sans relecture.
- `asgi.py` : messages `lifespan` (démarrage et arrêt de la tâche).
- Horloges et sondes injectées partout : aucun test n'attend 2 min ni 5 s pour de vrai.

## Documentation à mettre à jour

- `docs/features/modes-et-etat.md` (nouvelle) : modes, démarrage, tests du micro, pannes, API, SSE, simulation et parcours du livrable.
- `docs/features/detection-des-pleurs.md` : vrai mode, fichier en direct, réglages à chaud.
- `docs/features/notifications.md` : nouveaux types, règle des destinataires.
- `CLAUDE.md` : commande du web (`just web`), simulation, `MARMOTTE_RUN_DIR`, `MARMOTTE_SIMULATION`.
- `backend/README.md`, `backend/.env.example`.

## Laissé au constructeur

- Découpage exact en fichiers dans `modes`, `status`, `preferences` et `phones`, en suivant les règles de `CLAUDE.md`.
- La forme des schémas d'erreur 409 (tant que le code est lisible par l'app).
- La façon de garder la tâche de la boucle et l'état SSE (variable de module ou objet attaché à l'application).
- Le seuil de 12 dB du test avec un bruit et les 5 s de retour du micro, à ajuster sur le Pi.

## Reports et risques connus

- **API sans protection jusqu'au lot 8** : n'importe qui sur le réseau local peut passer le babyphone en Surveillance (plus d'alertes) ou retirer un destinataire. À ajouter à l'entrée 13 du backlog (lot 8).
- **Détection arrêtée** : affichée (`unknown`), mais pas notifiée avant le lot 10 (F-44).
- **Maintenance bloquée** (mise à jour interrompue) : plus d'alertes tant que le drapeau reste posé ; le lot 11 doit le retirer après la vérification ou le retour arrière.
- **Web absent après un redémarrage** : la détection reprend seule la Sieste, mais aucune notification ne le dit (le lot 10 surveillera le web).
- Les heures des textes (`HH:MM`) restent soumises au saut d'heure du démarrage (entrée 8 du backlog).
