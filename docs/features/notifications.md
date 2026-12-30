# Fonction : notifications Web Push

Dernière vérification : 2026-12-02 · ff85aa9 ; parties de l'appairage : 2026-12-24 · b5a7d2c ; parties du lot 10 : 2026-12-29 · 63f70e7

## Résumé

Le module `marmotte.notifications` envoie les notifications Web Push du babyphone : les alertes de la détection (pleur, gémissement, babillage, rire, cri) et les messages d'information (retrait d'un destinataire, abonnement invalide, changements de mode et pannes du micro du lot 4, test). Chaque notification est d'abord écrite dans une file d'envoi (SQLite) ; le service `marmotte-notifications` relit cette file en continu (250 ms de pause entre deux tours) et l'envoie à chaque téléphone abonné. Si le service est arrêté ou figé, `marmotte-detection` envoie lui-même l'alerte au bout d'environ 2 s ; si la base refuse même l'écriture, il l'envoie depuis une copie en mémoire des abonnements. Un pleur n'est donc jamais perdu à cause d'un composant en panne (F-26). Depuis le lot 10, tant que le service est en panne, le web envoie lui-même toute la file (`docs/features/surveillance.md`).

## Contexte

Le service de notifications est un intermédiaire de plus sur le chemin d'un pleur (D82). Pour qu'il ne devienne pas une cause de pleur manqué (D23), la file d'envoi est partagée par les trois services et la détection garde un filet (P73). Le live, l'app et l'API ne sont pas sur ce chemin.

Les textes sont écrits par le Pi : l'iPhone affiche un message Web Push **déclaratif** sans exécuter le code de l'app (D98). C'est pourquoi `.claude/rules/api.md` fait une exception à « les textes montrés aux parents viennent de l'app ». Le détail de la conception est dans `docs/plans/2026-11-26-lot-3-notifications-design.md` ; la spec de référence est la § 8.3 de `docs/technique/choix-techniques-et-architecture.md`.

Ce que le lot 3 ne fait pas : l'appairage des téléphones (lot 8), l'affichage dans l'app et la grosse alerte sans destinataire valide (lot 6), les services systemd (faits au lot 9 : `marmotte-notifications` et `marmotte-detection`). L'API des destinataires et la règle « au moins un en service » sont au lot 4 (`marmotte/phones/`, `docs/features/modes-et-etat.md`), qui met aussi en file les messages de mode et du micro. L'API de ce module n'était pas protégée avant le lot 8.

*Amendé le 2026-12-24 (lot 8)* : les appareils sont appairés (`docs/features/appairage.md`) : l'API demande la clé d'appareil, un abonnement se rattache à l'appareil qui appelle, et le service supprime à sa purge les appareils retirés. La détection et l'envoi ne passent pas par l'authentification.

*Amendé le 2026-12-10 (construction du lot 6)* : l'app est écrite (`docs/features/app.md`). Elle affiche les destinataires et la grosse alerte quand aucun n'est valide, active les notifications d'un appareil (permission, abonnement, `POST /api/notifications/subscriptions`), envoie le test, et renvoie son abonnement à chaque ouverture. Le service worker de l'app (portée `/`) affiche les notifications sur Chrome et Firefox, met devant la fenêtre de l'app déjà ouverte et l'envoie sur `navigate`, ou en ouvre une ; sur iOS, le message déclaratif s'affiche sans lancer le service worker.

## Architecture

```mermaid
flowchart TD
    subgraph Detection["marmotte-detection"]
        MIC["Boucle du micro"]
        WRITER["Fil d'écriture<br/>QueueSink"]
        FALLBACK["Fil de secours<br/>filet de P73"]
        LAST["LastResort<br/>copie en mémoire"]
    end
    subgraph Notifications["marmotte-notifications"]
        LOOP["NotificationService<br/>un tour, puis 250 ms de pause"]
    end
    subgraph Web["marmotte-web"]
        API["API et page de test"]
    end
    DB[("SQLite en WAL<br/>Notification, Delivery,<br/>PushSubscription")]
    PUSH["Apple, Google, Mozilla"]
    PHONE["Téléphones"]
    MIC -- "emit" --> WRITER
    WRITER -- "enqueue" --> DB
    WRITER -. "la base refuse" .-> LAST
    LOOP -- "réserve, envoie, note le résultat" --> DB
    FALLBACK -- "reprend ce que le service laisse" --> DB
    API -- "abonnements, test" --> DB
    API -- "service en panne : envoie la file" --> PUSH
    LOOP --> PUSH
    FALLBACK --> PUSH
    LAST -- "depuis la mémoire" --> PUSH
    PUSH --> PHONE
```

*Quatre chemins mènent au push service : le service, le filet de la détection et le web (par la base), et le dernier recours (sans la base).*

Le module est découpé ainsi : `models/` (`PushSubscription`, `Notification`, `Delivery`), `utils/` (file, traitement, envoi, contenu, clé VAPID), `schemas/` et `views/` (l'API et la page de test), `service.py` et `__main__.py` (le service). Les téléphones sont dans le module `marmotte/phones/` (`Phone` : nom, `receives_alerts` ; les règles et l'API des destinataires du lot 4) ; le lot 8 a ajouté l'appairage (`marmotte/nest/`). `QueueSink` et `LastResort` (`marmotte/detection/`) sont le côté détection : ce sont les seuls fichiers de la détection qui importent Django, et la ligne de commande ne les charge que sans `--print`.

Les trois programmes passent par l'ORM de Django, sur le même fichier `DATA_DIR/marmotte.sqlite3` (WAL, `transaction_mode` `IMMEDIATE`, attente de verrou de 5 s : `marmotte/settings/django/databases.py`). Aucun appel réseau n'a lieu dans une transaction.

## Flux / Comportement

### Mise en file

`enqueue(kind, event_at, …)` (`utils/queue.py`) écrit, dans une transaction, la `Notification` puis une `Delivery` `pending` par abonnement valide des destinataires. Les destinataires sont les téléphones avec `receives_alerts` et un abonnement valide (`recipients()`), figés à ce moment : un téléphone ajouté ensuite ne reçoit rien. Les messages d'information suivent les mêmes destinataires que les alertes (F-36), sauf « Alertes coupées » et « Alertes activées », qui ne visent que le téléphone concerné, et l'abonnement invalide, qui vise les autres destinataires. Les messages de mode et du micro (lot 4) sont mis en file par le web, dans la transaction qui écrit le mode.

- Pour une alerte, l'identifiant de la notification est celui de l'`AlertEvent` : une alerte rejouée ne crée rien de plus.
- Sans destinataire, la notification est écrite quand même, comme trace, avec un avertissement dans le journal.
- L'échéance (`deadline_at`) vaut `created_at + ttl_s`.

### Vie d'une livraison

```mermaid
stateDiagram-v2
    [*] --> pending : mise en file
    pending --> sending : réservée par le service, le filet ou le web
    sending --> sending : réservation de plus de 10 s reprise
    sending --> sent : 200, 201 ou 202
    sending --> pending : réseau, 403, 429, 5xx, nouvelle tentative
    sending --> gone : 404 ou 410
    sending --> failed : 400, 413 ou refus par l'envoyeur
    pending --> expired : échéance passée, 3 tentatives faites, prochaine tentative à l'échéance ou après
    sending --> expired : réservation de plus de 10 s, et les mêmes conditions
    sent --> [*]
    gone --> [*]
    failed --> [*]
    expired --> [*]
```

*Une livraison est finie dans `sent`, `gone`, `failed` ou `expired`.*

Les règles, telles qu'implémentées (`utils/processing.py`) :

- **Réservation.** Une seule requête SQL conditionnelle fait passer la livraison à `sending` : un seul envoyeur la gagne. Elle dure 10 s (`RESERVATION`) et est renouvelée juste avant l'envoi, pour qu'une livraison qui attend son tour derrière des envois lents ne soit pas reprise entre-temps. Passé 10 s, n'importe quel envoyeur peut la reprendre : un processus mort en plein envoi est rattrapé. Un doublon n'est possible que si le détenteur se fige pendant l'envoi, si le push service a pris le message mais que sa réponse n'arrive pas dans le délai (« L'envoi »), ou dans deux cas très rares autour de la lecture de l'heure (« Heure qui recule », limites) ; le `Topic` du message ne remplace alors que la copie encore en attente chez Apple ou Google : un iPhone qui a déjà reçu la première copie affiche les deux.
- **Qui prend quoi.** Le service prend les livraisons `pending` dues à chaque tour, avec une pause de 250 ms après chaque tour. Le filet de la détection ne prend que celles **dues depuis au moins 2 s** (le service ne les a pas prises : il est arrêté ou figé) et les réservations de plus de 10 s (le détenteur est mort ou figé en plein envoi). Il ne suit que les alertes écrites par son propre processus. Le web, seulement quand le service est en panne (lot 10), prend toute la file : ce qui est dû depuis 2 s, et les réservations de plus de 10 s. Tous font expirer les livraisons échues.
- **Ordre.** Les livraisons d'urgence haute (les alertes, et « Micro en panne » du lot 4) sont réservées avant les autres, puis les livraisons dues depuis le plus longtemps. Après un redémarrage en Surveillance avec un micro mort, « Micro en panne » peut donc arriver juste avant « Babyphone démarré en Surveillance ».
- **Nouvelles tentatives.** Attente de 1, 2, 4, 8, 16, 32 s, puis 60 s (`BACKOFF_S`). Un `Retry-After` en secondes l'emporte, borné par l'échéance mais jamais plus court que l'attente simple. 403 est retenté (journal en ERROR) : un jeton VAPID signé par une horloge en retard (Pi allumé depuis quelques secondes) est refusé jusqu'à la synchronisation de l'heure.
- **Fin de vie.** Une livraison expire (`expire_overdue`) quand **toutes** ces conditions sont vraies : elle attend (`pending`, ou `sending` avec une réservation de plus de 10 s), l'échéance de sa notification est passée, elle a été tentée au moins 3 fois, **et sa prochaine tentative est à l'échéance ou après**. La dernière condition est le calendrier des nouvelles tentatives : une attente est coupée à l'échéance, sans jamais être plus courte que l'attente simple (jusqu'à 60 s, `retry_delay_s`) ; une prochaine tentative à l'échéance ou après veut donc dire que le calendrier est épuisé, et une prochaine tentative encore avant l'échéance, que les tentatives ne sont pas finies. Un saut d'horloge au-delà de l'échéance (le Pi démarre avec une heure en retard, le push service refuse les jetons, puis l'heure se règle) **retarde** donc l'alerte, qui est retentée aussitôt, au lieu de la perdre ; un push service en panne plus longtemps que la garde finit toujours par l'expiration. Chaque expiration est journalisée en WARNING, avec `notification=<id> kind=… phone=<id> … attempts=N`. Un `sent` écrit par un envoyeur en retard n'est jamais annulé.
- **Heure qui recule.** Une synchronisation, ou un redémarrage avec la dernière heure gardée, peut laisser des livraisons datées dans le futur. Avant chaque réservation, chaque envoyeur ramène à l'heure actuelle les notifications non finies créées plus de 10 s dans le futur (`CLOCK_SET_BACK_MIN`), avec leur échéance et leur prochaine tentative : elles partent aussitôt, puis gardent l'attente normale entre deux tentatives. Pour une notification plus ancienne que le saut, seule la prochaine tentative est ramenée, quand son attente est impossible autrement : plus de 70 s (60 s d'attente, 10 s de marge), sans réponse HTTP ou au-delà de l'échéance. Sans rien à corriger, rien n'est écrit. L'heure écrite dans le texte ne change pas. Une réservation datée dans le futur repart pour 10 s, car son détenteur est peut-être en plein envoi. Le journal le dit en WARNING (« The clock was set back »). **Limites** : pour une notification plus ancienne que le saut, une longue attente avant l'échéance après une réponse HTTP (403, 429, 503) peut être un `Retry-After` : elle est gardée, donc en retard de la durée du saut, sans dépasser l'échéance. Et une alerte déjà tentée trois fois, dont l'heure recule puis avance au-delà de l'échéance, expire après une seule nouvelle tentative. Enfin, un doublon reste possible si un programme lit l'heure juste avant un saut, ou se fige plus de 10 s juste après l'avoir lue (saut ou non), pendant que l'autre réserve et envoie.
- **Écriture d'un `sent`.** Si la base refuse l'écriture d'un résultat `sent` (verrou), elle est retentée pendant 2 s (`SENT_WRITE_WINDOW_S`) ; au-delà, une ligne ERROR nomme la livraison, qui reste réservée et sera reprise après 10 s : un doublon est alors possible (voir plus haut).
- **P73, amendé le 2026-11-26.** Le filet prend à environ 2 s une livraison que personne n'a réservée, et à environ 10 s une livraison réservée par un service figé.

Le tableau suivant donne le code HTTP reçu et ce qui en découle :

| Réponse du push service | Issue | Suite |
|---|---|---|
| 200, 201, 202 | `sent` | `sent_at` et `sent_by` (`service`, `detection` ou `web`) |
| 404, 410 | `gone` | Abonnement invalidé, autres destinataires prévenus (voir plus bas) |
| 400, 413 | `failed` | Message mal formé, journal en ERROR, jamais renvoyé |
| Aucune réponse, refus de l'envoyeur lui-même | `failed` | Adresse qui n'est pas celle d'un push service connu, ou clés d'abonnement inutilisables : aucun code HTTP, journal en ERROR, jamais renvoyé |
| 3xx (redirection) | `failed` | Jamais suivie : l'adresse a été contrôlée, pas celle vers laquelle elle renvoie. Journal en ERROR (`push service answered a redirect`, code et nom du push service seulement), jamais renvoyé |
| Autre (403, 429, 5xx, réseau, délai de 8 s) | `retry` | La livraison repasse `pending` à l'heure de la prochaine tentative |

### Une alerte quand le service est arrêté

```mermaid
sequenceDiagram
    participant Mic as Boucle du micro
    participant W as Fil d'écriture
    participant DB as SQLite
    participant F as Fil de secours
    participant P as Apple ou Google
    Mic->>W: emit AlertEvent, file en mémoire
    W->>DB: enqueue, notification et livraisons pending
    Note over DB: le service est arrêté, personne ne réserve
    F->>DB: toutes les 0,5 s, livraisons dues depuis 2 s ?
    DB-->>F: oui, réservées par detection
    F->>P: Web Push, Urgency high, TTL 600 s
    P-->>F: 201
    F->>DB: sent, sent_by detection
```

*La boucle du micro ne touche jamais la base ni le réseau : `emit()` rend la main tout de suite.*

Le web, lui, ne s'y met qu'après 10 s sans tour réussi du service (lot 10) ; la réservation empêche le doublon.

### Le service `marmotte-notifications`

`python -m marmotte.notifications` charge la configuration, crée ou lit la clé VAPID, vérifie que la base n'a aucune migration à appliquer (sinon il refuse de démarrer : ligne ERROR qui nomme `manage.py migrate`, code de sortie 1 ; une autre erreur de base pendant cette vérification, fichier illisible ou erreur d'entrée-sortie, n'est pas interceptée : le démarrage s'arrête sur une trace d'erreur, code de sortie 1, sans ce message clair), puis enchaîne des tours (`NotificationService`) : faire expirer les livraisons échues, purger si c'est l'heure, réserver, envoyer dans un groupe de 4 fils (un téléphone lent ne retarde pas l'autre), écrire le résultat. Le tour suivant commence 250 ms après la fin du précédent : un envoi lent retarde le tour d'autant, et c'est le filet qui prend le relais pour les alertes. Un tour qui échoue (base verrouillée un instant) est journalisé et recommencé.

Depuis le lot 10, un tour **réussit** quand ses envois sont finis et que la base accepte les écritures : une ligne (`WriteCheck`) est réécrite au plus une fois par minute. Chaque tour réussi est noté dans `RUN_DIR/notifications.json`, que le web lit (plus de 10 s : envoi en panne). Le service donne aussi un signe de vie à systemd à chaque tour et pendant l'attente des envois, et se dit prêt après son premier tour (`docs/features/surveillance.md`). Sur un Mac, il demande `MARMOTTE_SIMULATION=true`, comme le web.

- **Purge** : au premier tour puis toutes les 24 h, les notifications de plus de 7 jours partent avec leurs livraisons, **sauf** celles qui ont encore une livraison en attente (`pending` ou `sending`) : après un saut d'horloge de plus de 7 jours, une alerte pas encore envoyée n'est pas supprimée ; elle part à une purge ultérieure, quand toutes ses livraisons sont finies.
- **Arrêt** sur SIGTERM ou Ctrl+C : plus de nouvelle réservation, les envois en cours se terminent.
- **Journal** (sortie d'erreur, F-24) : une ligne `Push attempt` par tentative, avec la notification, le type, le téléphone (jamais l'adresse d'abonnement), l'urgence, la garde, le code reçu, la durée et l'envoyeur (`claimant=service` ou `claimant=detection`, dans le journal de chacun). Celles du web (`claimant=web`) n'apparaissent pas sous Uvicorn avant le lot 11 : pour un envoi réussi, lire en base le champ `sent_by` de la livraison (`Delivery`, avec `manage.py shell`).

```mermaid
flowchart LR
    S["marmotte-notifications"] -- "notifications.json" --> W["marmotte-web"]
    W -- "met en file ses messages" --> F[("File d'envoi")]
    W -- "envoie si le service est en panne" --> F
    S -- "envoie" --> F
```

*Le web met toujours ses messages en file ; il ne l'envoie que sans tour réussi du service depuis 10 s.*

### Le filet de la détection

Par défaut, `python -m marmotte.detection` utilise `QueueSink` : le fil d'écriture écrit chaque alerte dans la file (`enqueue(…, notification_id=event.id)`, nouvel essai pendant 2 s si la base est occupée), puis le fil de secours applique les règles ci-dessus toutes les 0,5 s, avec 2 fils d'envoi. Une alerte n'est plus suivie quand toutes ses livraisons sont finies. Comme le service, la détection (sans `--print`) refuse de démarrer sur une base qui a des migrations à appliquer : sans table, une alerte n'irait nulle part. `--print` garde la sortie en lignes JSON, sans base ni Django ; le banc d'essai ne change pas.

À la fin de la source (un fichier est lu bien plus vite que le temps réel), sur Ctrl+C **et sur SIGTERM**, la détection attend que ses alertes soient écrites et envoyées, **15 s au plus** : assez pour une reprise à 10 s. Un second signal abandonne l'attente. Ce qui n'est pas parti reste dans la file : le service l'envoie à son retour, ou le web s'il est en panne.

### Dernier recours : la base refuse l'écriture (D99)

Une carte SD en fin de vie passe souvent en lecture seule ; un verrou tenu trop longtemps, un disque plein ou une erreur d'entrée-sortie donnent le même résultat. Sans ligne en base, plus rien n'enverrait l'alerte. Le module `marmotte/detection/last_resort.py` (sa docstring détaille tout) garde donc une copie en mémoire des abonnements valides des destinataires, relue chaque minute. Quand `enqueue()` échoue encore après 2 s d'essais, le fil d'écriture confie l'alerte à `LastResort.send`, qui l'envoie directement à chaque abonnement de la copie, sans écrire en base. Les nouvelles tentatives suivent les mêmes règles que la file, en mémoire. Chaque passage est journalisé en `CRITICAL`, puisqu'il signale une base ou une carte en panne. `QueueSink.close()` attend ces envois aussi.

Limites : destinataires de la dernière copie (une minute de retard au plus) ; un 410 reçu ici n'est pas enregistré ; rien n'est gardé après un redémarrage ; une carte qui se bloque au lieu d'échouer fige le fil d'écriture avant même le dernier recours.

### L'envoi

`PushSender` (`utils/push.py`) est l'interface (D96) : `send(target, message)` rend un `SendResult` (issue, code HTTP, `Retry-After`, durée, erreur), jamais une exception. `PywebpushSender` envoie avec pywebpush, signé avec la clé VAPID du babyphone, avec une connexion neuve à chaque envoi (une connexion gardée paraît ouverte, mais peut rester muette jusqu'au délai, vu avec Apple) et un délai **total** de 8 s, connexion et réponse ensemble (`urllib3.util.Timeout(total=8)` : un simple nombre vaudrait pour la connexion puis pour chaque lecture, et un envoi pourrait dépasser la réservation de 10 s, donc être renvoyé en double). **La connexion a 6 s** (`CONNECTION_TIMEOUT_S`), nom, adresses et TLS compris : au-delà, l'envoi échoue sans que le message parte, et il reste toujours 2 s au moins pour la réponse. `PushConnection` (`utils/push_connection.py`) tient cette limite, car urllib3 seul donne le délai à chaque adresse, puis encore au TLS, et envoie le message même en retard (avec les 8 adresses IPv6 d'Apple injoignables, 8 fois 8 s). Chaque adresse a 2 s au plus, sauf la dernière, qui a tout le temps restant, et IPv6 et IPv4 passent à tour de rôle : si l'un des deux ne se connecte pas, l'autre est essayé au bout de 2 s. Trois adresses au plus sont donc essayées si aucune ne répond : vers un push service qui a plus de trois adresses (Apple, Google), une liaison où toute connexion demande plus de 2 s n'envoie rien. Seule la résolution DNS peut durer plus longtemps ; rien n'est alors envoyé, et les adresses trouvées trop tard servent aux envois des 5 min suivantes, jusqu'au premier dont la connexion échoue avec elles, sinon un DNS toujours lent empêcherait l'alerte de partir. Le total de 8 s n'est pas un plafond exact pour la réponse : chaque lecture peut attendre de nouveau le temps restant, donc un push service qui distille ses octets peut le dépasser un peu. La session ne suit aucune redirection (voir le tableau ci-dessus). Une erreur levée par l'envoyeur lui-même est journalisée et devient un `retry` (`send_or_retry`). `FakePushSender` (`tests/fakes.py`) sert aux tests (P63).

Le contenu est déclaratif (`utils/payload.py`) et reste sous la limite de 4 Ko de Web Push, chiffrement compris (le plus long texte possible est vérifié par un test) :

```json
{
  "web_push": 8030,
  "notification": {
    "title": "Bébé pleure",
    "body": "Entendu à 14:32",
    "lang": "fr-FR",
    "navigate": "https://sentinelle.<domaine>.fr/live",
    "tag": "0b6f5c1a2d3e4f708192a3b4c5d6e7f8"
  }
}
```

`navigate` vaut `MARMOTTE_APP_URL` suivi du chemin de la notification. Les en-têtes sont `Urgency` (`high` ou `normal`, voir le tableau), `TTL` et `Topic`, égal au `tag` : l'identifiant de la notification en 32 caractères hexadécimaux. Le `Topic` fait remplacer une copie encore en attente chez Apple ou Google ; le `tag` ne remplace pas une copie déjà affichée sur WebKit (iPhone), qui montre alors les deux. Les textes (D88) sont écrits au moment de la mise en file, en français, à l'heure `Europe/Paris`. Tant que l'heure du Pi n'est pas réglée (`common/clock_sync.py` : le fichier `/run/systemd/timesync/synchronized` manque), aucun n'en porte une (voir sous le tableau) :

| Type | Titre | Texte | Urgence | Garde | Ouvre |
|---|---|---|---|---|---|
| `cry` | Bébé pleure | Entendu à 14:32 | `high` | 600 s | `/live` |
| `whimper` | Bébé gémit | Entendu à 14:32 | `high` | 600 s | `/live` |
| `babble` | Bébé babille | Entendu à 14:32 | `high` | 600 s | `/live` |
| `laugh` | Bébé rit | Entendu à 14:32 | `high` | 600 s | `/live` |
| `scream` | Bébé crie | Entendu à 14:32 | `high` | 600 s | `/live` |
| `recipient_removed` | Alertes coupées | Tu ne reçois plus les alertes du babyphone | `normal` | 86 400 s | `/` |
| `subscription_invalid` | `<nom du téléphone>` ne reçoit plus les alertes | Ouvre Marmotte sur cet appareil pour activer les notifications | `normal` | 86 400 s | `/` |
| `test` | Notification de test | Envoyée à 14:32 | `normal` | 86 400 s | `/` |
| `sieste_started` | Sieste lancée | Alertes actives à 14:32 (la fin du compte à rebours) | `normal` | 86 400 s | `/` |
| `silent_started` | Surveillance silencieuse | Alertes coupées depuis 14:32 | `normal` | 86 400 s | `/` |
| `sieste_ended` | Sieste terminée | Plus d'alertes depuis 14:32 | `normal` | 86 400 s | `/` |
| `silent_ended` | Surveillance terminée | Terminée à 14:32 | `normal` | 86 400 s | `/` |
| `sieste_resumed` | Babyphone redémarré | Sieste reprise, alertes actives à 14:32 | `normal` | 86 400 s | `/` |
| `silent_resumed` | Babyphone démarré en Surveillance | Les alertes restent coupées | `normal` | 86 400 s | `/` |
| `mic_failed` | Micro en panne | Les alertes ne fonctionnent plus depuis 14:32 | `high` | 86 400 s | `/` |
| `mic_restored` | Micro rétabli | Les alertes fonctionnent à nouveau | `normal` | 86 400 s | `/` |
| `mic_restored_silent` | Micro rétabli | Tu peux relancer la sieste | `normal` | 86 400 s | `/` |
| `detection_failed` | Détection en panne | Les alertes ne fonctionnent plus depuis 14:32 | `high` | 86 400 s | `/` |
| `detection_unstable` | Détection instable | Elle s'arrête souvent : des pleurs peuvent être manqués | `high` | 86 400 s | `/` |
| `detection_restored` | Détection rétablie | Les alertes fonctionnent à nouveau | `normal` | 86 400 s | `/` |
| `detection_restored_silent` | Détection rétablie | Tu peux relancer la sieste | `normal` | 86 400 s | `/` |
| `sending_failed` | Envoi des notifications en panne | Pendant une Sieste, les alertes de pleur passent par le service de secours | `high` | 86 400 s | `/` |
| `sending_failed_no_alerts` | Envoi des notifications en panne | Les alertes ne partent plus | `high` | 86 400 s | `/` |
| `sending_restored` | Notifications rétablies | Tout fonctionne à nouveau | `normal` | 86 400 s | `/` |
| `sending_restored_only` | Notifications rétablies | Les notifications partent à nouveau | `normal` | 86 400 s | `/` |
| `camera_failed` | Caméra en panne | Plus d'image depuis 14:32 | `normal` | 86 400 s | `/` |
| `camera_unstable` | Caméra instable | L'image se coupe souvent | `normal` | 86 400 s | `/` |
| `camera_restored` | Caméra rétablie | L'image est revenue | `normal` | 86 400 s | `/` |
| `recipient_added` | Alertes activées | Tu reçois les alertes du babyphone | `normal` | 86 400 s | `/` |
| `certificate_late` | Certificat bientôt expiré | Laisse le babyphone branché sur un réseau qui a internet | `normal` | 86 400 s | `/` |
| `certificate_expired` | Le certificat du babyphone a expiré | L'app ne peut plus s'y connecter | `high` | 86 400 s | `/` |
| `name_not_updated` | Babyphone difficile à joindre | Son adresse a changé et n'a pas pu être mise à jour | `high` | 600 s | `/` |
| `device_paired` | Nouvel appareil dans le nid | `<nom>` peut maintenant utiliser le babyphone | `normal` | 86 400 s | `/` |
| `admin_recovered` | Le super admin a appairé un nouvel appareil | `<nom>` | `normal` | 86 400 s | `/` |
| `device_removed` | Cet appareil a été retiré du nid | Il ne reçoit plus les alertes du babyphone | `normal` | 86 400 s | `/` |
| `nest_erased` | Le nid a été effacé | Pour utiliser le babyphone, appaire de nouveau cet appareil | `normal` | 86 400 s | `/` |
| `device_absent` | `<nom>` ne donne plus signe de vie | Marmotte n'y a pas été ouverte depuis N jours. Ouvre-la pour vérifier ses alertes. | `normal` | 86 400 s | `/` |

Sans heure réglée, le titre reste et le texte change :

| Types | Texte sans heure |
|---|---|
| Alertes (`cry` à `scream`) | L'heure du babyphone n'est pas encore réglée |
| `test` | Envoyée par le babyphone |
| `sieste_started` | Alertes actives à la fin du compte à rebours |
| `sieste_resumed` | Sieste reprise, alertes actives à la fin du compte à rebours |
| `silent_started`, `sieste_ended` | Alertes coupées ; Plus d'alertes |
| `silent_ended` | Le babyphone n'est plus en service |
| `mic_failed`, `detection_failed` | Les alertes ne fonctionnent plus |
| `camera_failed` | Plus d'image |

*Amendé le 2026-12-29 (lot 10)* : les types `detection_*`, `sending_*` et `camera_*` disent les pannes et leurs retours ; le web les met en file. Quand, et avec quel texte : `docs/features/surveillance.md`.

*Amendé le 2026-12-24 (lot 8)* : un appareil remplacé reçoit `device_removed`, mis en file à son retrait. À l'entrée sur invitation, il ne reçoit que celui-là (pas `device_paired`) ; au retour du super admin, il reçoit aussi `admin_recovered`.

*Amendé le 2026-12-20 (lot 7)* : les trois derniers types disent les pannes du certificat et du nom (`docs/features/nom-et-https.md`). Le web les met en file (`CertificateWatcher` et `NameWatcher`, dans un fil, car ils écrivent en base), aux mêmes destinataires que les alertes ; les textes sont provisoires (lot 12). Les deux du certificat partent au plus une fois par semaine chacun (la file garde 7 jours de notifications, ce qui évite de les redire après un redémarrage du web), celle du nom une fois par incident. Celle du nom ne se garde que 10 minutes chez Apple ou Google (`NAME_FAILED_TTL_S`) : sans internet elle ne part pas, et elle ne doit pas arriver une fois le problème réglé.

*Amendé le 2026-12-08 (conception du lot 6, D119)* : la notification de test ouvre `/` (l'app) au lieu de `/push-test/`, et part à **tous les appareils dont l'abonnement est valide**, destinataires des alertes ou non (`enqueue(..., to=...)` dans `views/test_notification.py`) : une tablette qui a passé l'activation des alertes peut vérifier que ses notifications marchent. `recipients` du `POST /test` compte ces appareils. Un abonnement invalide (refusé par le service de push) ne reçoit rien et n'est pas compté. Elle est la seule notification qui part à tous les appareils abonnés. La page `/push-test/`, dont le service worker a la portée `/push-test/`, ouvre alors l'app et non plus la page de test.

### Clé VAPID

La clé privée est dans `DATA_DIR/vapid_private.pem` (droits 600), créée par le premier programme qui en a besoin, de façon atomique : deux services qui démarrent ensemble ne fabriquent pas deux clés. Elle n'est jamais changée, car en changer rendrait tous les abonnements invalides. Le champ `sub` des jetons est le schéma et le nom de `MARMOTTE_VAPID_SUBJECT` (par défaut `MARMOTTE_APP_URL`), sans le port : une adresse que py_vapid refuse (toute adresse en `http`, comme `http://localhost`) empêche les services de démarrer, avec un message qui nomme les réglages.

### Destinataires et abonnements invalides

- **Retirer un destinataire** (F-35) : `remove_recipient(phone)` passe `receives_alerts` à faux et met en file « Alertes coupées » pour ce seul téléphone, sans rien contrôler. Les règles sont dans `marmotte/phones/utils/recipients.py` (lot 4) : `set_receives_alerts()` ne fait rien pour un téléphone déjà dans l'état demandé, donc **retirer deux fois le même téléphone n'envoie qu'un « Alertes coupées »** ; elle refuse de retirer le dernier destinataire joignable (abonnement valide) pendant que le babyphone est en service (409 `last_recipient`) ; remettre un téléphone met en file « Alertes activées » pour lui seul. `take_alerts()` (« Je prends les alertes », F-33) laisse ce téléphone seul destinataire et prévient les autres.
- **Abonnement mort** (F-37) : à un 404 ou 410, la livraison passe `gone`, l'abonnement reçoit `invalid_at` et `invalid_reason`, et les autres destinataires valides reçoivent « `<nom>` ne reçoit plus les alertes ». S'il n'en reste aucun, un avertissement va au journal. **Avec Apple, ce n'est pas garanti** : pour une app retirée de l'écran d'accueil, Apple a continué de répondre 201 (essai du 2026-11-30), donc aucun 410 et personne n'est prévenu (voir « Points d'attention »).
- Un abonnement invalide redevient valide quand le téléphone renvoie **le même abonnement** (la même adresse). Une app supprimée puis réinstallée reçoit une nouvelle adresse : elle est à appairer de nouveau, comme un nouvel appareil, et l'invitation propose de remplacer l'ancien. *Amendé le 2026-12-24 (lot 8)* : un abonnement ne crée plus de `Phone` (voir `docs/features/appairage.md`, « Remplacer un appareil »).
- Un abonnement n'est accepté que pour `*.push.apple.com`, `fcm.googleapis.com` ou `updates.push.services.mozilla.com`, en https sur le port 443 (`utils/endpoints.py`, une seule expression régulière sur l'adresse entière : un lecteur d'adresse et le client HTTP peuvent lire différemment une adresse tordue, et ce qui est contrôlé doit être exactement ce qui est appelé), et l'envoyeur le re-vérifie : sans cela, n'importe qui sur le réseau local ferait envoyer des requêtes par le Pi vers l'adresse de son choix. Les clés doivent être en base64url, comme `PushSubscription.toJSON()` les donne : `p256dh` de 65 octets, `auth` de 16 octets.

## Configuration & Utilisation

Variables d'environnement (voir `backend/.env.example`) :

| Réglage | Défaut | Effet |
|---|---|---|
| `MARMOTTE_APP_URL` | obligatoire | Adresse de l'app, sans `/` final, avec le port s'il n'est pas 443 : base des liens `navigate`. Sur le Pi : `https://sentinelle.<domaine>.fr`, sans port (nginx sert sur 443) ; sur le PC, `http://localhost:4173` (`npm run preview`). *Amendé le 2026-12-20 (lot 7)* : le Pi n'a plus le port 8443 de Uvicorn ; l'adresse change, donc l'app et ses notifications sont à refaire une fois sur chaque appareil |
| `MARMOTTE_VAPID_SUBJECT` | `MARMOTTE_APP_URL` | Adresse dont le schéma et le nom forment le `sub` des jetons VAPID. py_vapid refuse une adresse en `http` comme identité VAPID : sur le PC avec `http://localhost:4173`, la mettre à `https://marmotte.example` |
| `MARMOTTE_PUSH_TEST_PAGE` | `false` | Sert la page de test sous `/push-test/` |
| `DJANGO_ALLOWED_HOSTS` | obligatoire | Doit contenir le nom de `MARMOTTE_APP_URL` |
| `MARMOTTE_DATA_DIR` | `backend/.data/` | Dossier de la base et de `vapid_private.pem` |

Constantes (dans le code, sans variable) :

| Constante | Valeur | Effet |
|---|---|---|
| `POLL_INTERVAL_S` (`service.py`) | 0,25 s | Pause entre deux tours du service |
| `SERVICE_WORKERS` (`service.py`) | 4 | Fils d'envoi du service |
| `RETENTION`, `PURGE_EVERY` (`service.py`) | 7 jours, 24 h | Historique gardé, fréquence de la purge |
| `RESERVATION` (`processing.py`) | 10 s | Durée d'une réservation |
| `BACKOFF_S` (`processing.py`) | 1, 2, 4, 8, 16, 32, 60 s | Attente entre deux tentatives |
| `MIN_ATTEMPTS_BEFORE_EXPIRY` (`processing.py`) | 3 | Tentatives avant qu'une livraison échue expire |
| `SEND_TIMEOUT_S` (`push.py`) | 8 s | Délai total d'un envoi, connexion et réponse |
| `CONNECTION_TIMEOUT_S` (`push.py`) | 6 s | Délai de la connexion (DNS, adresses, TLS) ; au-delà, le message ne part pas |
| `ADDRESS_TIMEOUT_S`, `SLOW_ADDRESSES_MAX_AGE_S` (`push_connection.py`) | 2 s, 300 s | Attente d'une adresse avant d'essayer la suivante ; garde des adresses d'un DNS lent |
| `SENT_WRITE_WINDOW_S` (`processing.py`) | 2 s | Durée pendant laquelle l'écriture d'un résultat `sent` refusé par la base est retentée |
| `ALERT_TTL_S`, `INFO_TTL_S` (`texts.py`) | 600 s, 86 400 s | Garde chez Apple ou Google |
| `FALLBACK_DELAY` (`processing.py`) | 2 s | Âge d'une livraison échue avant que le filet, ou le web, la prenne |
| `FALLBACK_POLL_S`, `FALLBACK_WORKERS` (`queue_sink.py`) | 0,5 s, 2 | Pas du fil de secours, fils d'envoi |
| `SEND_STALL_S` (`processing.py`), `WRITE_CHECK_EVERY_S` (`service.py`) | 60 s, 60 s | Attente d'envois comptée comme du travail ; écriture de contrôle |
| `RESCUE_WORKERS` (`status/utils/queue_rescue.py`) | 4 | Fils d'envoi du web quand le service est en panne |
| `ENQUEUE_RETRY_S`, `DRAIN_TIMEOUT_S` (`queue_sink.py`) | 2 s, 15 s | Essais d'écriture avant le dernier recours, attente à l'arrêt |
| `SNAPSHOT_EVERY_S` (`last_resort.py`) | 60 s | Fréquence de la copie des abonnements |

Commandes, dans `backend/` :

```bash
uv run python manage.py migrate                          # une fois, et après chaque mise à jour
uv run python -m marmotte.notifications                  # le service, jusqu'à Ctrl+C
uv run python -m marmotte.detection --wav <fichier>      # la détection, alertes dans la file (--print : JSON seul)
uv run uvicorn marmotte.asgi:application                 # l'API et, si réglée, la page de test
```

L'API, montée sous `/api/notifications/`, demande la clé d'un appareil appairé (`docs/features/appairage.md`) :

| Route | Entrée | Sortie |
|---|---|---|
| `GET /vapid-key` | aucune | `public_key` (point P-256 non compressé, base64url) |
| `POST /subscriptions` | `endpoint`, `keys` (`p256dh`, `auth`) | `phone_id`, `receives_alerts` de l'appareil qui appelle ; 201 au premier abonnement, 200 ensuite, 422 si l'adresse ou les clés sont refusées |
| `POST /test` | aucune | `notification_id`, `recipients` (nombre d'appareils abonnés ; 0 = personne ne la recevra) |

L'abonnement se rattache à l'appareil qui appelle ; renvoyé avec la même adresse, il est mis à jour et revalidé. Le premier met `receives_alerts` à vrai. Exemple (PC, serveur de dev sur le port 8000, avec le cookie de `docs/features/appairage.md`, « Appeler l'API à la main ») :

```bash
curl --max-time 5 -b /tmp/marmotte-cookie -X POST -H 'Sec-Fetch-Site: same-origin' http://localhost:8000/api/notifications/test
```

```json
{"notification_id": "1ac110c8-999f-4919-b474-01f9ec0d1b49", "recipients": 0}
```

La page de test (`MARMOTTE_PUSH_TEST_PAGE=true`) est servie hors de l'API : `/push-test/` (« Activer les notifications », « Envoyer un test »), `/push-test/manifest.webmanifest` (installable sur l'écran d'accueil de l'iPhone) et `/push-test/sw.js` (le service worker). HTML et JavaScript sont écrits à la main, sans outil de construction. Elle reste un outil de diagnostic après le lot 6. *Amendé le 2026-12-24 (lot 8)* : ses appels demandent un navigateur appairé : sur PC, appairer d'abord dans l'app (le cookie vaut pour les deux ports de `localhost`) ; sur iPhone, c'est une app à part, jamais appairée, et elle n'y marche plus. Procédure complète sur iPhone : `docs/runbooks/tester-les-notifications-sur-iphone.md`.

## Points d'attention

- **F-37 n'est pas garanti avec Apple** (observé le 2026-11-30, iOS 27) : après la suppression de l'app de l'écran d'accueil, Apple a répondu 201 à trois tests envoyés sur environ 3 min, jamais 410. L'abonnement reste valide et l'autre téléphone n'est pas prévenu. C'est un comportement connu de WebKit (bug 249766). Avec Google (Chrome), le 410 reste attendu. Remède prévu au lot 8 (P45) : prévenir quand un téléphone destinataire ne s'est pas manifesté depuis longtemps ; l'app renvoie son abonnement à chaque ouverture, ce qui donne cette date. *Amendé le 2026-12-24 (lot 8)* : c'est fait, au lancement d'une Sieste, après 7 jours (`docs/features/appairage.md`).
- **Apple accepte l'identité VAPID** (essai du 2026-11-30) : pas de 403 `BadJwtToken` (signalé dans l'issue #175 de pywebpush) ; il n'y a donc pas lieu de garder l'en-tête VAPID une heure par push service. Cela reste à surveiller si Apple change.
- **Pas d'Android réel** : le chemin de Google se teste avec Google Chrome sur le PC. Brave demande une option pour le push : utiliser Chrome.

  *Amendé le 2026-12-10 (construction du lot 6)* : l'essai sur un vrai Android passe à la recette finale (lot 13) ; Chrome sur le PC tient lieu du chemin de Google. L'app dit quoi faire quand un navigateur ne peut pas s'abonner (« Ce navigateur ne sait pas s'abonner aux notifications. Essaie avec Chrome, Firefox ou Safari »). Brave sur PC a besoin de « Utiliser les services Google pour la messagerie Push » (`brave://settings/privacy`) : l'auteur l'a essayé avec ce réglage (entrée 26 du backlog). Edge sur Windows est refusé par le back (422 : son adresse d'abonnement n'est ni celle d'Apple, ni celle de Google, ni celle de Mozilla), et l'app le dit.
- **Une alerte touchée ouvre `/live`, qui n'existe pas avant le lot 6** (404 de Django). Sur iOS 27, toucher la notification de test ouvre bien la page de test : `navigate` fonctionne avec le format déclaratif (essai du 2026-11-30). Son comportement hors de la portée de l'app installée n'est pas vérifié.

  *Amendé le 2026-12-10 (construction du lot 6)* : `/live` existe : c'est une route de l'app, que le serveur sert par `index.html` (`marmotte.webapp` en 2026-12-10, nginx depuis le lot 7) et que l'app ouvre sur le live, quel que soit le mode. Une alerte touchée met devant la fenêtre de l'app déjà ouverte et l'envoie sur `/live` ; sans fenêtre, une nouvelle s'ouvre (`docs/features/app.md`). Le son du live après ce toucher, sur iPhone, est à confirmer à l'essai.
- **L'heure du Pi peut être fausse au démarrage** (aucune horloge sauvegardée : après une longue extinction, l'heure est en retard jusqu'à la synchronisation NTP). Un jeton VAPID signé par une horloge en retard de plus de 12 h est refusé (403) ; en dessous, il est accepté. Le 403 est retenté et les tentatives s'étalent selon `BACKOFF_S`. Quand l'heure se synchronise et saute au-delà de l'échéance, la livraison dont les tentatives n'ont pas atteint l'échéance est **retardée, pas perdue** : elle est retentée aussitôt (règle « Fin de vie »). Le retard réel est le temps écoulé jusqu'à la synchronisation de l'horloge ; les heures ne sont que l'écart de l'horloge. Plus largement, la règle d'expiration ne borne le retard que tant qu'un envoyeur retente : si tous les envoyeurs (service, détection, web) s'arrêtent avant que les tentatives d'une livraison n'atteignent l'échéance (service et web arrêtés et détection redémarrée, ou coupure de courant), la livraison n'expire pas, et l'alerte est envoyée une fois quand un envoyeur revient, peut-être en retard. Ce retard est assumé : mieux vaut une alerte tardive que pas d'alerte. Un saut d'horloge en arrière est traité à part (règle « Heure qui recule »).
- **`/push-test/`** : un appareil n'a qu'un abonnement ; celui de la page remplace celui de l'app, que l'app rétablit à sa prochaine ouverture. Le champ `help_text` de `Notification.navigate_path` cite encore `/push-test/` (entrée 28 du backlog).
- **Appareils d'avant le lot 8** : supprimés par la migration ; chaque appareil est à appairer.
- **Le filet suit les alertes de son processus** : après un redémarrage de la détection, celles déjà écrites ne dépendent plus que du service, ou du web quand le service est en panne. Une alerte envoyée par le dernier recours n'a aucune ligne en base.
- **Délai d'arrêt** : `close()` borne l'attente à 15 s, mais attend ensuite ses fils ; les unités systemd (lot 9) gardent le délai d'arrêt par défaut, 90 s, au-dessus de ce pire cas.
- **Un envoi lent retarde le tour suivant du service** (jusqu'à 8 s au total, connexion et réponse ensemble, sauf si le DNS ne répond pas ; un peu plus si le push service distille ses octets, voir « L'envoi ») ; le filet envoie alors les alertes.

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/notifications marmotte/phones marmotte/detection/tests/test_queue_sink.py \
    marmotte/detection/tests/test_last_resort.py marmotte/base/tests -m "not hardware and not model and not bench"
```

Tout passe dans la CI de base avec `FakePushSender`, des horloges injectées et sans attente réelle (sauf un test de la connexion, 2,4 s) : modèles et `enqueue()`, textes et contenu, réservation concurrente, service (nouvelles tentatives, `Retry-After`, 403, expiration et saut d'horloge en avant ou en arrière, reprise, purge qui épargne une alerte en attente, arrêt, refus de démarrer sans migration), filet (pas avant 2 s ni 10 s, rien si le service a envoyé), dernier recours (base qui refuse, copie, nouvelles tentatives), abonnement invalide, clé VAPID (création unique, droits 600), API, page de test, et **trois processus** qui écrivent en même temps dans le même fichier SQLite sans erreur « database is locked » (`marmotte/base/tests/test_database.py`).

Le test marqué `hardware` (`test_real_send` dans `marmotte/notifications/tests/test_push.py`) envoie une vraie notification : il lit un abonnement JSON dans `MARMOTTE_TEST_PUSH_SUBSCRIPTION`, fait avec la clé de `DATA_DIR`, et se saute sans elle.

Recette à la main sans téléphone : lancer le service et le serveur de dev (réglages du PC ci-dessus), appairer `curl` (`docs/features/appairage.md`), puis la commande `POST /api/notifications/test` ci-dessus rend `recipients: 0` ; avec un abonnement, la ligne `Push attempt … outcome=sent` apparaît dans le journal du service. Avec un vrai téléphone : le runbook.

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/notifications/models/` | `PushSubscription`, `Notification`, `Delivery` (statuts, envoyeurs) |
| `backend/marmotte/notifications/utils/queue.py` | `enqueue()`, `recipients()`, `valid_subscriptions()`, `remove_recipient()` |
| `backend/marmotte/notifications/utils/processing.py` | Réservation, envoi, nouvelles tentatives (`retry_delay_s`), expiration, abonnement mort |
| `backend/marmotte/notifications/utils/push.py` | `PushSender`, `PywebpushSender`, contrôle des clés, issues d'un envoi, `send_or_retry` |
| `backend/marmotte/notifications/utils/push_connection.py` | Connexion à un push service tenue dans une seule limite |
| `backend/marmotte/notifications/utils/guard.py` | `guarded()` : une étape d'une boucle qui échoue est journalisée, la boucle continue |
| `backend/marmotte/base/utils/migrations.py` | Refus de démarrer sur une base qui a des migrations à appliquer |
| `backend/marmotte/notifications/utils/payload.py`, `texts.py` | Message déclaratif et textes de chaque type |
| `backend/marmotte/notifications/utils/vapid.py` | Clé VAPID : création atomique, clé publique |
| `backend/marmotte/notifications/utils/endpoints.py`, `subscriptions.py` | Contrôle de l'adresse d'abonnement, enregistrement |
| `backend/marmotte/notifications/service.py`, `__main__.py` | Boucle du service, purge, ligne de commande |
| `backend/marmotte/notifications/views/`, `schemas/`, `api_urls.py`, `push_test_urls.py` | API et page de test |
| `backend/marmotte/notifications/push_test/` | `index.html`, `sw.js`, `manifest.webmanifest` |
| `backend/marmotte/status/utils/queue_rescue.py` | Envoi par le web quand le service est en panne (lot 10) |
| `backend/marmotte/common/round_status.py`, `notifications/models/write_check.py` | Dernier tour réussi, écriture de contrôle (lot 10) |
| `backend/marmotte/detection/queue_sink.py` | `QueueSink` : écriture, filet, arrêt |
| `backend/marmotte/detection/last_resort.py` | Dernier recours, depuis la mémoire |
| `backend/marmotte/phones/models/` | `Phone` |
| `backend/marmotte/phones/utils/recipients.py`, `views/phone.py` | Règles des destinataires (lot 4) : retrait, « Je prends les alertes », refus de lancer sans destinataire ; `/api/phones` |
| `backend/marmotte/modes/utils/actions.py`, `backend/marmotte/status/utils/mic_incidents.py` | Mise en file des messages de mode et du micro (lot 4) |
| `backend/marmotte/settings/project/notifications.py`, `settings/django/databases.py` | Réglages des notifications, base partagée |
| `backend/marmotte/common/enums.py` | `NotificationKind` |
| `backend/.env.example` | Variables d'exemple |

## Références

- Issue #5 (lot 3) ; plan : `docs/plans/2026-11-26-lot-3-notifications.md`, conception : `docs/plans/2026-11-26-lot-3-notifications-design.md`. Issue #6 (lot 4) : les messages de mode et les destinataires, `docs/plans/2026-11-30-lot-4-web-socle.md`.
- Décisions et propositions : D23, D82, D88, D95, D96, D97, D98, D99, P63, P73 (amendé le 2026-11-26) ; exigences F-24, F-26, F-35, F-36, F-37.
- Voir aussi : `docs/technique/choix-techniques-et-architecture.md` (§ 8.3, § 9.1, § 9.3), `docs/fonctionnel/specs-fonctionnelles.md` (F-26, § 15), `docs/runbooks/tester-les-notifications-sur-iphone.md`, `docs/features/detection-des-pleurs.md`, `docs/features/modes-et-etat.md`.
