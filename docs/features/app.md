# Fonction : l'app des parents (PWA)

Dernière vérification : 2026-12-10 · 8c78492 ; parties de l'appairage : 2026-12-24 · b5a7d2c ; parties du lot 10 : 2026-12-29 · 9ef174f

## Résumé

L'app Marmotte est une PWA (React 19, TypeScript, Vite) que les parents installent sur l'écran d'accueil de leur téléphone ; sur une tablette ou un PC, elle s'ouvre aussi dans un navigateur. Elle montre l'état du babyphone en temps réel, ouvre le live (image, son, zoom au doigt, Jour / Nuit), guide la mise en place (cadrage, test du micro, choix du mode), gère les destinataires des alertes et les réglages, et reçoit les alertes : toucher une notification ouvre le live. Quand rien n'arrive, elle dit pourquoi (cet appareil, le babyphone ou le live) au lieu d'un écran noir ; sans nouvelles du babyphone pendant 2 minutes alors qu'il est en service, l'appareil qui regarde sonne lui-même. `marmotte-web` sert l'app construite et l'API à la même adresse ; le client d'API est généré à partir du schéma OpenAPI du back.

## Contexte

Les lots 3, 4 et 5 ont construit ce qui se passe sur le babyphone (notifications, modes, état et flux SSE, live) ; le lot 6 écrit l'app qui s'en sert : F-04, F-07, F-25, F-29, F-30, F-32 à F-37, F-43 et F-56 à F-60 pour les écrans. Les décisions D112 à D120 (ouverture, navigation, tablette et PC, son du live, coupure, premier lancement, écrans, notification de test, construction) sont dans le journal ; la conception est dans `docs/plans/2026-12-08-lot-6-app-socle-design.md`. L'app vise trois sortes d'appareils : le **téléphone** de chaque parent (un coup d'œil de 30 secondes à 1 minute), et une **tablette** (iPad Pro) ou un **PC**, posés écran allumé, où le live peut tourner longtemps.

Ce que le lot 6 ne fait pas : l'appairage, la clé d'appareil et « Ce téléphone n'est plus appairé » (lot 8), le nom du babyphone et le HTTPS durable (lot 7), la température, l'âge de la dernière image et « IA active » (lot 10), la notification que le babyphone envoie quand son live tombe en panne (F-44, lot 10), les réseaux Wi-Fi (faits au lot 9 : « Les réseaux » ci-dessous), les mises à jour (lot 11), le design, les textes et les icônes définitifs (lot 12 : tous ceux de l'app sont provisoires), le veilleur qui verrait une coupure sans app ouverte (V2, F-45). Les alertes ne dépendent jamais de l'app : elles partent du babyphone, qu'elle soit ouverte ou non.

*Amendé le 2026-12-24 (lot 8)* : l'appairage, la clé d'appareil et l'écran « Cet appareil n'est plus appairé » sont faits, et l'API n'est plus ouverte à tous. L'app ne s'utilise plus sans être dans le nid : `docs/features/appairage.md`.

*Amendé le 2026-12-29 (lot 10)* : la température, l'âge de la dernière image, « IA : active » et les avertissements de panne sont faits (« Pannes, température et heure » ci-dessous), et le babyphone notifie les pannes (`docs/features/surveillance.md`).

Ce que l'app s'interdit :

- un écran noir ou une image figée sans explication ;
- poster deux fois la même offre WebRTC (le live meurt vers 30 s, `docs/features/live.md`) ;
- une requête vers internet : ni police, ni script, ni image, ni serveur STUN venus d'ailleurs. Tout est embarqué ; seules les notifications passent par Apple ou Google, et c'est le babyphone qui les envoie ;
- un changement d'écran qui arrache le parent à ce qu'il fait parce qu'un autre appareil a agi ;
- un live qui continue en cachette, écran quitté ou app en arrière-plan (il garderait la caméra à la demande allumée et viderait la batterie).

## Architecture

```mermaid
flowchart TD
    subgraph App["App : navigateur ou PWA installée"]
        UI["Écrans React<br/>TanStack Router"]
        Q["Cache TanStack Query"]
        STREAM["StateStream<br/>flux SSE et silence"]
        LIVE["LiveSession<br/>RTCPeerConnection"]
        CONN["Moniteur, diagnostic,<br/>alarme, écran allumé"]
        SW["Service worker<br/>cache et notifications"]
    end
    subgraph Pi["Pi"]
        WEB["marmotte-web<br/>app construite, API, SSE, relais"]
        GO["go2rtc, port 8555"]
        NOTIF["marmotte-notifications"]
    end
    UI --> Q
    Q -- "client généré : requêtes" --> WEB
    STREAM -- "EventSource /api/state/events" --> WEB
    STREAM -- "setQueryData : l'état" --> Q
    LIVE -- "POST /api/live/offer" --> WEB
    GO -- "image et son, WebRTC" --> LIVE
    STREAM --> CONN
    LIVE --> CONN
    NOTIF -- "Web Push, Apple ou Google" --> SW
    SW -- "ouvre /live" --> UI
```

*L'app ne parle qu'à `marmotte-web`, à la même origine (ni CORS ni second serveur) : l'API, le flux d'état et la négociation du live. L'image et le son vont directement de go2rtc à l'app ; les alertes arrivent par le service worker, sans que l'app soit ouverte.*

La logique délicate vit **hors de React**, en TypeScript simple, avec ses dépendances injectées (horloge, `fetch`, `EventSource`, `RTCPeerConnection`, `navigator`, `Storage`) : c'est ce qui la rend testable avec une horloge simulée. React se contente d'afficher, en lisant ces objets avec `useSyncExternalStore` (`snapshot()` et `subscribe()`).

- `src/state/` : le flux d'état (`StateStream`), les règles de l'ouverture (`OpeningController`, `openingTarget`), « en service », les décomptes, les changements venus d'ailleurs, les bornes des réglages, les avertissements de panne (`failures.ts`), le suivi du redémarrage (`restart.ts`), les textes du climat (`climate.ts`).
- `src/live/` : la session du live (`LiveSession`), la surveillance de l'image figée (`ProgressWatch`), le bouton du son, le zoom.
- `src/connection/` : le diagnostic d'une coupure, l'alarme (`AlarmController`, son par Web Audio), le moniteur qui la nourrit chaque seconde, l'écran gardé allumé.
- `src/device/` : l'identité de l'appareil, sa plateforme, l'offre d'installation, les notifications (permission, abonnement, enregistrement).
- `src/pwa/` : l'enregistrement du service worker, la mise à jour, la lecture d'un push et l'ouverture d'une notification touchée.
- `src/api/` : la configuration du client généré, les textes des refus ; `src/api/generated/` est la sortie de hey-api.
- `src/components/`, `src/routes/` : les écrans et les routes (une route par fichier, TanStack Router).
- `src/services.ts` : les objets uniques de l'app (`queryClient`, `stateStream`, `alarmPlayer`, `alarm`, et l'ouverture une fois que le routeur existe) ; `src/main.tsx` les démarre et n'exporte rien.

## Flux / Comportement

### Écrans et routes

| Chemin | Écran | À savoir |
|---|---|---|
| `/welcome` | Premier lancement, appairage compris | Ni barre de navigation ni rappel des notifications |
| `/unpaired` | « Cet appareil n'est plus appairé » | Un appareil retiré n'a que cet écran et `/welcome` (garde de la route racine) |
| `/` | État | Sous la route de mise en page `_watch`, avec `/live` |
| `/live` | Live | C'est l'adresse que les alertes ouvrent |
| `/setup` | Mise en place | L'étape est le paramètre d'adresse `?step=` : `framing`, `mic` ou `mode` (une valeur absente ou inconnue donne `framing`) |
| `/phones` | Appareils : le nid et les destinataires | |
| `/settings` | Réglages | |

Les chemins sont en anglais, comme l'API. Le service worker et la vue Django de l'app donnent `index.html` à toutes ces adresses ; le routeur montre l'écran.

Deux écrans de la route racine (`notFoundComponent` et `errorComponent` de TanStack Router) disent les problèmes en français, au lieu du texte anglais du routeur : une adresse que l'app ne connaît pas affiche « Cette page n'existe pas. » avec « Voir l'état » (dans la mise en page, barre de navigation comprise) ; un écran qui échoue à s'afficher, ou le morceau de code d'un écran qui ne se charge pas (une nouvelle version installée pendant que l'app était ouverte), affiche « Un problème est survenu. » avec « Recharger », qui recharge la page.

### « En service »

**En service** veut dire `state.service !== "none"`, quel que soit `state.mode` : la Sieste ou la Surveillance a été lancée et pas encore terminée, compte à rebours compris, et démarrage qui reprend une Sieste ou une Surveillance après un redémarrage (`mode` à `starting`, `service` à `sieste`). C'est le sens du § 2 des specs et la règle du back pour le dernier destinataire. Cette définition (`isInService`) sert partout : à l'ouverture, aux boutons « Terminer » et « Mise en place », au retour de `/setup`, à l'interrupteur du dernier destinataire et à l'alarme.

### Ouverture de l'app

```mermaid
flowchart TD
    A["Ouverture : lancement, fin du premier lancement,<br/>ou retour au premier plan après plus de 60 s"] --> B{"Nouvelle version<br/>en attente ?"}
    B -- oui --> B1["Elle s'installe, la page se recharge"]
    B -- non --> C["Renvoi silencieux de l'abonnement"]
    C --> D{"Adresse : /live ?"}
    D -- oui --> D1["Rien : le live, quel que soit le mode"]
    D -- non --> E{"Premier lancement<br/>terminé ?"}
    E -- non --> E1["/welcome"]
    E -- oui --> F["Lecture de l'état : 8 s au plus, sans nouvel essai"]
    F --> G{"En service ?"}
    G -- oui --> G1["/live"]
    G -- non ou sans réponse --> G2["L'état, avec le message de coupure s'il y en a un"]
```

*Les règles de `openingTarget` et de `OpeningController.open()`. Une alerte touchée mène toujours au live ; le reste dépend du premier lancement et de l'état.*

Avant ces règles vient l'appairage : un appareil non appairé va sur `/unpaired` s'il l'a déjà été, sur `/welcome` sinon, même depuis `/live` ; et il y reste.

- **Ce qui compte comme une ouverture** : un vrai lancement, la fin du premier lancement, et un retour au premier plan après plus de `REOPEN_AFTER_MS` (60 s) en arrière-plan. Une app installée reprend souvent là où on l'avait laissée, mais pour le parent, toucher l'icône, c'est ouvrir l'app ; un retour plus rapide (un message lu en passant) laisse l'écran tel quel. Aller sur `/` dans l'app ne renvoie jamais au live. Deux ouvertures qui se recouvrent n'en font qu'une.
- **La nouvelle version d'abord** : une version de l'app qui attend est appliquée avant tout (la page se recharge, rien d'autre n'est fait) ; si elle ne peut pas l'être, l'ouverture continue avec la version qu'elle a. Jamais en plein live.
- **L'abonnement renvoyé, sans attendre** : si l'autorisation est donnée, l'app renvoie son abonnement au babyphone, sans rien dire ; une erreur n'est que journalisée.
- **La lecture de l'état** : `GET /api/state`, au plus `REQUEST_TIMEOUT_MS` (8 s), sans nouvel essai ; une erreur compte comme « pas d'état ». Elle a lieu à **chaque** ouverture, `/live` compris : elle renouvelle le cookie et dit un retrait. L'ouverture ne l'attend que si le résultat décide quelque chose (premier lancement fini, pas sur `/live`, appareil non connu comme retiré). Sans réponse, l'app reste sur l'état avec le message de coupure.
- **Le parent a bougé** pendant la lecture : l'app reste où il est allé.
- **Les déplacements de l'ouverture se font avec `replace`** : Retour ne ramène pas à l'écran que la règle a quitté (le premier lancement surtout).
- Sans stockage (le navigateur refuse `localStorage`), le premier lancement compte comme fini : l'app ne saurait pas s'en souvenir et rouvrirait le premier lancement à chaque fois.

**Actions de l'appareil** : lancer la Sieste ou la Surveillance mène à `/live` ; « Terminer », après confirmation, mène à `/` ; rien d'autre ne change l'écran tout seul. **`/setup` en service** : retour à `/` (rien à mettre en place), à l'ouverture de la route seulement : un babyphone qui passe en service pendant que la mise en place est ouverte (un autre parent l'a lancé) ne déplace pas l'écran, ses boutons se grisent avec leur raison.

### Disposition

- **Téléphone** : un écran à la fois, avec la barre de navigation en bas (État, Live, Appareils, Réglages). Sur `/live`, le live seul ; téléphone en paysage (`orientation: landscape` et `max-height: 599px`), il prend tout l'écran par-dessus la barre, et l'alarme reste au-dessus de lui (`--layer-alarm` au-dessus de `--layer-live`).
- **Grand écran** (tablette, PC) : `WIDE_QUERY`, `(min-width: 900px) and (min-height: 600px)`, assez large **et** assez haut, ce qui exclut un téléphone en paysage. Le live est à gauche et l'état à droite, sur `/` comme sur `/live`.
- **Qui tient le live** : la route de mise en page `_watch` (sans chemin propre, au sens de TanStack Router) tient la session. Sur `/live`, le live tourne. Sur `/` en grand écran, il tourne seul quand le babyphone est en service ; sinon le volet affiche « Voir le live », à un toucher, et arriver sur `/` depuis `/live` garde le live (les deux écrans se ressemblent). **Une fois montré sur un grand écran** (lancé seul parce que le babyphone est en service, touché, ou venu de `/live`), le live est **retenu** jusqu'à ce que le parent quitte la mise en page : un autre parent qui termine la Sieste ne ferme pas le live de la tablette, et « Voir le live » ne le remplace pas (un changement fait par un autre appareil n'arrache pas le parent à ce qu'il regarde). Sur `/` en téléphone, il ne tourne pas ; une fenêtre qui cesse d'être large le ferme, et il revient si elle redevient large. Aller sur `/phones`, `/settings` ou `/setup` quitte la mise en page et **ferme le live** ; le cadrage de la mise en place ouvre sa propre session.
- La palette est claire ou sombre selon le réglage du téléphone ; les styles sont du CSS simple avec des variables, que le lot 12 remplacera.

### Le flux d'état et le silence

`StateStream` ouvre `EventSource("/api/state/events")` (même origine). Le babyphone y envoie un état à la connexion, à chaque changement et au moins toutes les 15 s, avec des durées relatives. Chaque message est écrit dans le cache avec l'heure de réception : `setQueryData(getStateQueryKey(), état, { updatedAt })`. Les écrans le lisent avec `useQuery({ ...getStateOptions(), staleTime: Infinity, retry: false })` ; le premier `GET /api/state` ne sert qu'à l'ouverture, avant le premier message. Les décomptes (démarrage, compte à rebours, test du micro) valent la durée reçue moins le temps écoulé depuis la réception, arrondie au-dessus, jamais sous zéro (`remainingSeconds`). Un message qui n'est pas un objet JSON est ignoré, et n'est pas un signe de vie.

```mermaid
stateDiagram-v2
    [*] --> connecting : start
    connecting --> live : un message
    live --> live : un message
    live --> silent : 20 s sans message
    silent --> live : un message
    silent --> silent : 20 s de plus, source neuve
    live --> connecting : retour au premier plan
    silent --> connecting : retour au premier plan
```

*Les états du flux (`StreamStatus`). Le babyphone en envoie un au moins toutes les 15 s : `SSE_SILENCE_MS` (20 s) sans message veut dire qu'il ne répond pas. L'app ferme alors sa source et en ouvre une neuve, car un `EventSource` ne voit pas seul une connexion morte sans fermeture (Pi débranché).*

- **Le temps caché ne compte pas.** Au retour au premier plan, `restartSilenceClock()` ferme **toujours** la source et en ouvre une neuve : le babyphone envoie un état dès la connexion, donc le flux est de nouveau `live` en moins d'une seconde au lieu d'attendre le prochain état (jusqu'à 15 s), et une source tuée en silence par iOS pendant que la page était cachée est remplacée. Une page gelée (téléphone verrouillé) se réveille parfois avec son minuteur avant d'avoir vu `visibilitychange` : une vérification qui voit un trou de plus de `SUSPENDED_GAP_MS` (5 s, en valeur absolue : une horloge reculée compte aussi) fait la même chose au lieu de juger un silence.
- **Une source fermée par le navigateur est remplacée après 3 s** (`CLOSED_RETRY_MS`, lot 7). Sur le Pi, nginx est devant le web : quand le web est arrêté, nginx répond 502 au flux, et un `EventSource` qui reçoit une réponse d'erreur se ferme pour de bon (`readyState` 2), sans jamais se reconnecter seul. À chaque vérification (toutes les secondes), une source fermée et ouverte depuis au moins 3 s est remplacée par une neuve, sans toucher à l'heure de la dernière nouvelle ni au statut : le silence de 20 s se compte toujours depuis le dernier message, et une source en `CONNECTING` est laissée au navigateur. Le flux repart donc seul quelques secondes après le retour du web, sans attendre les 20 s de silence.
- L'écran d'état reste affiché, **grisé**, avec « Dernière nouvelle il y a 45 s » sous le message de coupure, et la liste des appareils aussi.
- **Reconnexion au retour au premier plan.** Après `restartSilenceClock()` le flux est `connecting` mais garde l'heure de la dernière nouvelle : l'état à l'écran peut avoir plusieurs heures, il n'est pas montré comme frais. Il est grisé comme un état silencieux (écran d'état, liste des appareils, titre du mode sur le live), l'écran d'état y ajoute « Dernière nouvelle il y a 8 h 05 » et une ligne « Reconnexion… », jusqu'au premier message (en moins d'une seconde si le babyphone répond ; sinon, 20 s plus tard, « Le babyphone ne répond pas » prend le relais). Pas de « Reconnexion… » au lancement de l'app (aucune nouvelle encore reçue) : l'état vient d'être lu. Les âges d'une heure ou plus s'écrivent en heures (« 1 h », « 8 h 05 », les minutes sur deux chiffres, les secondes omises).

### Le live et le nouvel essai

`LiveSession` (`src/live/session.ts`) applique les règles du client de `docs/features/live.md`. Chaque essai est une `RTCPeerConnection` neuve et une offre neuve, jamais la même offre deux fois.

1. `new RTCPeerConnection({ iceServers: [] })`, deux transceivers en réception seule (vidéo, son), offre complète ; la collecte ICE attend au plus `ICE_GATHERING_MAX_MS` (2 s).
2. `POST /api/live/offer { sdp }`, délai `OFFER_TIMEOUT_MS` (25 s : le relais attend go2rtc jusqu'à 20 s).
3. `video` est lu **avant** `setRemoteDescription`, qui déclenche l'arrivée des pistes.
4. Première réponse sans vidéo : la connexion est fermée, et après `NO_VIDEO_RETRY_DELAY_MS` (1,5 s, plus que le `#killtimeout` de go2rtc) une connexion neuve et une offre neuve, **une seule fois**. Une caméra à la demande encore prise ne s'appelle pas une panne.
5. Seconde réponse sans vidéo : le live continue avec le son seul, « Caméra indisponible, son seul », et **seules les pistes son** sont mises dans le flux (Safari ne joue aucun son d'un flux dont la piste vidéo ne reçoit jamais d'image).
6. Une session `audio-only` dont la caméra repasse `ok` dans l'état ouvre une session neuve pour retrouver l'image (`cameraIsBack()`), **une fois par épisode de caméra `ok`** : l'épisode finit quand la caméra quitte `ok`, et une session neuve en recommence un. Sans cela, une caméra `ok` avec un relais qui répond encore sans vidéo ferait une offre neuve toutes les 3 ou 4 s, et chaque essai abandonné reste listé par go2rtc environ 30 s.
7. Le live est **perdu** quand l'offre échoue (refus du relais, pas de réponse, réponse inapplicable), quand la connexion passe à `failed`, ou quand rien n'arrive dans les `FIRST_DATA_TIMEOUT_MS` (10 s) qui suivent la réponse : c'est `broken`. Une image qui s'arrête après être venue est `frozen`.
8. **L'image figée ne se juge qu'après la première donnée.** `ProgressWatch` lit le compteur de ce que la connexion a reçu une fois par seconde : images décodées (`framesDecoded`, ou `framesReceived` si le navigateur ne donne pas les décodées) pour l'image, octets reçus pour le son seul. Sans nouveauté pendant `FROZEN_MS` (3 s), c'est figé. Avant la première donnée, seul le délai de 10 s décide, et donne `broken` : une connexion qui n'a rien reçu n'est pas une image figée, et une caméra qui démarre à froid peut être lente. Une statistique qu'on ne peut pas lire (`null`, un champ que Safari ou Firefox laisse de côté) n'est pas la première donnée. Après la première donnée, une statistique qu'on ne peut plus lire, ou une lecture (`getStats`) qui ne répond plus, n'arrête pas le compte : au bout de 3 s, c'est figé aussi, sinon l'image pourrait rester immobile sans un mot. *Amendé le 2026-12-26* : au lot 6, ces deux cas n'étaient jamais un gel.
9. Le live perdu passe à `retrying` : un nouvel essai **aussitôt**, puis toutes les `LIVE_RETRY_MS` (5 s), tant que la page du live est affichée et visible. La panne (`trouble`) et son début (`troubleSince`) restent les mêmes d'un essai à l'autre, jusqu'à ce que quelque chose arrive de nouveau. L'image figée et la durée de la panne se mesurent avec `steadyNow` (`performance.now()`), pas avec l'heure de l'appareil : une heure changée pendant la panne ne retarde ni l'un ni l'autre des messages. L'alarme garde l'heure de l'appareil, car elle doit voir une veille.
10. `close()` arrête les pistes, ferme la connexion et abandonne toute attente : une réponse qui arrive après une fermeture, ou après un essai plus récent, est ignorée et sa connexion fermée, pour que deux connexions ne vivent jamais ensemble. Le même `MediaStream` sert de l'ouverture à la fermeture, à travers les essais (les pistes y vont et viennent).

```mermaid
stateDiagram-v2
    state "audio-only" as audio_only
    [*] --> idle
    idle --> connecting : open
    connecting --> playing : image reçue
    connecting --> audio_only : son seul reçu
    connecting --> retrying : perdu, ou 10 s sans donnée
    playing --> retrying : connexion perdue ou image figée
    audio_only --> retrying : connexion perdue
    audio_only --> connecting : caméra revenue
    retrying --> playing : image reçue
    retrying --> audio_only : son seul reçu
    playing --> closed : close
    audio_only --> closed : close
    retrying --> closed : close
    connecting --> closed : close
    closed --> connecting : open
```

*Les états de `LiveStatus`. Quitter l'écran du live, cacher l'app ou verrouiller le téléphone ferme la session ; elle se rouvre au retour si on est toujours sur le live (`useLiveSession`).*

### Le son du live

Un seul bouton, à trois états, dans cet ordre : 🔊 son, 🔇 coupé pour ce live, 🔕 **coupé et gardé**, puis 🔊 de nouveau. Le dernier est retenu par l'appareil (`marmotte.soundKeptMuted`) : le live suivant démarre muet, avec l'icône visible. Sinon le live essaie de démarrer avec le son ; si le navigateur refuse (`play()` rejeté avec `NotAllowedError` : toujours sur iPhone et iPad, souvent sur PC), l'image démarre muette avec un grand « Toucher pour le son », dont le toucher met le son, dans le geste. Un live neuf réessaie le son. Le démarrage est revérifié quand quelque chose arrive (le navigateur peut juger le son une fois la piste son là). Un stockage refusé n'empêche rien : le bouton marche pour ce live.

### Jour / Nuit, zoom et bandeaux sur l'image

- **Jour / Nuit** : « Jour » et « Nuit » (`PATCH /api/preferences`, `day_night`). La position affichée est celle de `camera.day_night` de l'état, la même qui passe l'image en gris (`filter: grayscale(1)`) ; elle revient par le flux, l'interrupteur n'écrit rien dans le cache de l'état. Le passage ne coupe pas le live.
- **Zoom au doigt** (F-29) : de 1x à 4x, au pincement (le point sous les doigts y reste), déplacement de l'image agrandie sans jamais découvrir le fond, double toucher (deux touchers à moins de `DOUBLE_TAP_MS`, 300 ms) pour revenir à 1x, `touch-action: none` sur la zone pour que la page ne zoome pas. Le zoom revient à 1x quand la taille de la zone change (une rotation) et à chaque flux neuf. Seule la vidéo est agrandie : le titre, les messages et les boutons restent en place, et un doigt posé sur un bouton est le sien.
- **Sur l'image** : le mode et son compte à rebours, le message de coupure (« Connexion au live… » à l'ouverture, « Caméra indisponible, son seul »), « Toucher pour le son », et depuis le lot 10 la température, la panne la plus grave et « Redémarrer le babyphone » (« Pannes, température et heure »).

### Diagnostic d'une coupure

Une seule cause est affichée, la première qui s'applique (`diagnose`) :

| Cause | Condition | Message (provisoire) |
|---|---|---|
| Cet appareil | `navigator.onLine` faux | « Cet appareil n'a plus de réseau. » ; « Vérifie son Wi-Fi. » |
| Le babyphone | flux silencieux depuis 20 s, ou jamais joint depuis l'ouverture et la lecture de l'état a échoué (un 502 ou un 504 de nginx compte comme l'échec : le web est arrêté) | « Le babyphone ne répond pas. » ; « Es-tu sur le même Wi-Fi que lui ? Est-il branché ? » |
| Le live | flux vivant, live qui ne vient pas | « Le live est en panne sur le babyphone, nouvel essai… » ; « Les alertes continuent. » en Sieste |
| L'image | flux vivant, image qui s'est arrêtée | « Image figée, reconnexion… » |

L'app ne sait pas distinguer un appareil sur un autre réseau d'un babyphone éteint (F-30, F-43) : le message pose les deux questions. Les messages s'affichent sous l'en-tête, sur tous les écrans ; quand un live est à l'écran, c'est lui qui les écrit sur son image, et les bandeaux ne les répètent pas. Un live qui ne vient pas depuis `DURABLE_CUT_MS` (2 min), alors que le babyphone répond et que l'appareil a du réseau, donne l'avertissement fort « Le live ne revient pas. », avec « Les alertes continuent. » en Sieste, **sans son** ; les deux autres causes gardent leur message aussi longtemps qu'elles durent. « Les alertes continuent. » ne s'affiche que pendant une Sieste, avec un destinataire joignable, sur un état à jour et sans rien qui coupe les alertes (`alertsGoOn`, `src/state/failures.ts`). Au plus 20 s de silence et un tour de vérification de 1 s : le message arrive en moins de 30 s (F-43).

À l'ouverture sans réponse (l'app lancée en 4G, adresse du réseau local qui ne répond jamais), l'écran existe aussitôt avec son en-tête et sa navigation, dit « Connexion au babyphone… », puis, au bout de 8 s, « Le babyphone ne répond pas » et « L'état du babyphone n'est pas connu ».

### L'alarme

L'alarme sonne quand **le babyphone n'a rien envoyé depuis `DURABLE_CUT_MS` (2 min)**, quelle que soit la cause (cet appareil sans réseau compris), aux conditions suivantes :

- le babyphone a été joint depuis l'ouverture ;
- il était **en service** à la dernière nouvelle, mais pas en Maintenance (une mise à jour qui redémarre le Pi n'est pas une panne). En Surveillance, l'alarme est encore plus utile : aucune alerte ne part, et le live est la seule surveillance ;
- l'app est visible.

Les 2 minutes se comptent depuis la plus tardive de la dernière nouvelle et du dernier retour au premier plan. L'alarme fait trois choses : des bips répétés par Web Audio (880 Hz, 0,4 s toutes les 0,8 s, **même en « coupé et gardé »**), une vibration là où elle existe (le motif de 400, 200 et 400 ms, toutes les 1,6 s), et un grand message, « Le babyphone ne répond plus depuis 2 min. », avec « Arrêter l'alarme ». Il est dessiné dans le `body`, au-dessus de tout, y compris du live plein écran en paysage. « Arrêter l'alarme » la fait taire **jusqu'à ce que le babyphone reparle** ; elle se réarme alors.

- **Le son se débloque au toucher** : à chaque toucher dans l'app (`pointerdown` et `pointerup`, le doigt ne compte qu'au second), le contexte audio est créé ou relancé ; là où `navigator.audioSession` existe (Safari), son type passe à `playback`, pour que le bouton silencieux de l'iPhone ne coupe pas l'alarme (essayé le 2026-12-25 : entendue sur silence ; avec un mode Concentration, voir « Points d'attention »). Sans aucun toucher depuis l'ouverture, l'alarme ne peut être que visuelle, et le dit : « Touche l'écran une fois pour que l'alarme puisse sonner ».
- **L'app en arrière-plan ou l'écran verrouillé** : rien ne tourne, donc ni message ni alarme. C'est le trou de F-45, que comblera le veilleur de la V2.
- **Le temps caché ne compte pas** : sans cela, un parent qui déverrouille son téléphone le matin, l'app laissée sur le live toute la nuit, déclencherait une fausse alarme avant que le flux ait pu revenir. Le moniteur (`startConnectionMonitor`) note le retour au premier plan et relance le silence du flux ; après le retour, « ne répond pas » vient 20 s plus tard au plus, et l'alarme 2 min plus tard.
- **Une horloge reculée ne retarde pas l'alarme** : si l'heure de l'appareil recule pendant une coupure (à la main, ou corrigée par le système), le début du silence recule avec elle, et l'alarme sonne quand même 2 min après la coupure. Une horloge avancée de plus de `SUSPENDED_GAP_MS` ne se distingue pas d'une page gelée : les 2 min repartent de ce moment.
- **L'alarme lit l'état « à la dernière nouvelle »** dans le cache de Query, que seul le flux écrit : aucune action de l'app n'y écrit d'état (voir « Client généré et cache »).

### Écran gardé allumé

Tant que le live est ouvert (même en nouvel essai), `navigator.wakeLock.request("screen")` garde l'écran allumé. Le verrou est redemandé au retour au premier plan (le navigateur le relâche quand la page est cachée) et relâché en quittant le live ; sans l'API, ou si le navigateur refuse, rien ne se passe et l'écran suit son réglage. Une tablette ou un PC laissés sur le live gardent la caméra allumée, même en caméra à la demande : c'est voulu, l'écran est visible.

### Premier lancement (`/welcome`)

Trois étapes : **installation**, **appairage**, **notifications**. L'installation est sautée quand l'app est déjà installée (`display-mode: standalone`, ou `navigator.standalone` sur iOS).

1. **Installation** :
   - iPhone ou iPad dans Safari, sans installation : le guide (Partager, « Sur l'écran d'accueil », « Ouvrir comme app web » laissé activé, « Ajouter », puis ouvrir l'app depuis son icône), avec l'avertissement que sans installation les notifications ne marcheront pas mais que le live marchera. L'iPad se reconnaît à un « Macintosh » tactile (`maxTouchPoints > 1`) ;
   - un navigateur qui propose l'installation (`beforeinstallprompt`, Chrome et ses dérivés) : un bouton « Installer ». L'offre n'arrive qu'une fois, peu après le chargement : `main.tsx` la garde dès le lancement ;
   - ailleurs : une phrase qui renvoie au menu du navigateur ;
   - « Continuer sans installer » est toujours là.
2. **Appairage** (*amendé le 2026-12-24, lot 8*, il remplace l'étape du nom) : « Créer le nid » s'il n'y en a pas, « Rejoindre le nid » sinon, ou le retour du super admin ; le nom de l'appareil est proposé d'après l'appareil (« iPhone », « iPad », « Android », « PC »), 40 caractères au plus. Il n'y a pas de « Plus tard ». Après la création, l'app fait noter le code de sécurité. Détail : `docs/features/appairage.md`.
3. **Notifications** : une phrase sur leur rôle, « Activer », le conseil pour « Ne pas déranger » et les modes « Concentration », « Envoyer un test » une fois actives, et « Plus tard » (qui devient « Terminer » quand elles le sont), permis sur tout appareil. Une autorisation refusée, ou un navigateur qui ne sait pas s'abonner, est expliqué sans bloquer la suite. Un appareil qui remplace un destinataire est prévenu qu'il doit les activer.

**Reprise après un rechargement.** La page peut être rechargée en plein premier lancement : sur iOS, toucher la notification de test fait ouvrir par le système l'adresse que la notification porte (`/`), sans passer par le service worker (voir « Notifications, service worker et mise à jour »). La règle d'ouverture renvoie alors sur `/welcome`. Un appareil déjà appairé reprend aux notifications (« Étape 3 sur 3 » dans un onglet, « Étape 2 sur 2 » dans l'app installée) ; si elles sont déjà activées, l'étape les montre actives, avec « Envoyer un test » et « Terminer ». Sinon il reprend à la première étape. `firstWelcomeStep` (`src/device/welcomeSteps.ts`) choisit l'étape de départ.

La fin pose `marmotte.welcomeDone` puis applique la règle d'ouverture : le live si le babyphone est en service, l'état sinon. Tant que les notifications ne sont pas actives, un **rappel discret** (une ligne, un lien vers les Réglages) reste sur l'écran d'état (`/`), et là seulement : sur une tablette qui a choisi « Plus tard », il ne reste pas sous l'en-tête à côté du live, ni sur les autres écrans ni au premier lancement (`/welcome`) ; il disparaît dès que les notifications sont actives.

### Mise en place (`/setup`)

Trois étapes, avec le paramètre `?step=` : chaque pas ajoute une entrée à l'historique, donc Retour revient d'une étape.

1. **Cadrage** : le live (sa propre session, ouverte tant que l'étape est affichée), Jour / Nuit, « Suivant » et « Passer » (qui mène au choix du mode).
2. **Test du micro** (`MicTest`, aussi sur l'écran d'état) : « Fais du bruit pendant 5 s (parle, tape dans tes mains) » et « Lancer le test » (`POST /api/mic-test`). Pendant le test, une jauge suit `mic.level_db` de −60 à 0 dB et « Encore N s » décompte `mic_test.remaining_s` ; à la fin, « Le micro t'a entendu » ou « Le micro n'a rien entendu », et « Refaire ». L'écran ne montre que le résultat d'un test qu'il a **suivi depuis son départ** (le sien, ou un test d'un autre appareil déjà en cours à l'ouverture), jamais un vieux résultat. `detection_starting` (503, la détection écoute depuis moins de 30 s) : « Le micro démarre, encore quelques secondes », et l'app redemande seule toutes les `MIC_TEST_RETRY_MS` (3 s) tant que la page est visible ; quitter l'écran ou cacher l'app l'arrête (un test lancé sans personne pour faire du bruit échouerait et mettrait le micro en panne). `test_running` : l'app suit le test en cours. `detection_unavailable` : l'explication, et « Suivant » reste possible.
3. **Choix du mode** : « Lancer la Sieste », avec la durée du compte à rebours préremplie par le réglage `countdown_s` (secondes entières, de 5 à 300, vérifiées avant l'envoi : `POST /api/modes/sieste` avec `countdown_s`), ou « Lancer la Surveillance » (`POST /api/modes/silent`). Un bouton que le babyphone refuse (`sieste_blocked_by`, `silent_blocked_by` de l'état) est grisé, avec le texte de son premier motif ; `no_recipient` et `no_valid_recipient` renvoient vers Appareils, `mic_not_ok` vers le test du micro. Succès : `/live`.

### État (`/`)

- **Le mode en grand** : « Démarrage… encore 1 min 30 », « Mise en place », « Sieste dans 25 s », « Sieste », « Surveillance silencieuse », « Maintenance », décomptés par l'app entre deux messages.
- **Indicateurs** du micro (ok, en panne, inconnu), de l'IA (active, arrêtée, inconnue), de la caméra (ok, en panne, **en veille**, inconnue : une veille n'est pas une panne, F-31 ; « Dernière image il y a … » quand l'image n'arrive plus) et du réseau du babyphone (ok, en panne, inconnu, **sans internet**).
- **Micro en panne** (F-59) : « Les alertes ne peuvent pas partir » et « Refaire le test », qui ouvre le test sur place jusqu'à « Fermer le test ».
- **Caméra en panne** (F-60) : « Caméra en panne », « Les alertes continuent. » (en Sieste seulement) et « J'ai compris » (`POST /api/camera/accept-failure`). Acceptée, la panne devient le petit indicateur ; l'état revient par le flux.
- **Aucun destinataire valide** (F-37) : la grosse alerte « Aucun appareil ne recevra les alertes », avec « Voir les appareils ». Elle se calcule avec `recipients` : aucun n'a à la fois `receives_alerts` et `subscription_valid`.
- **Certificat en retard** (lot 7) : un avertissement, moins fort que « Aucun appareil ne recevra les alertes » (le live et les alertes marchent encore aujourd'hui), dans la même zone d'alertes de l'écran d'état (`aria-label="Certificat"`), « Le certificat du babyphone expire dans N jours. Laisse-le branché sur un réseau qui a internet. » (« dans 1 jour », « aujourd'hui » à 0). Il suit `certificate.renewal_late` de l'état, que le back décide (voir `docs/features/nom-et-https.md`) : l'app affiche, elle ne calcule rien. Un certificat expiré (`expires_in_days` à 0) montre le même avertissement (« expire aujourd'hui »), mais ce cas n'est normalement pas atteignable : le navigateur refuse le certificat expiré, l'app n'a plus d'état à afficher et seule la notification le dit ; il ne se voit que dans une page déjà ouverte ou si l'avertissement du navigateur est passé outre.
- **Actions** selon le mode : « Voir le live » (pas sur grand écran, dont le volet a son bouton), « Mise en place » (hors service), « Lancer la Surveillance » (en Sieste ou pendant le compte à rebours), « Lancer la Sieste » (en Surveillance : `POST /api/modes/sieste` sans durée, le babyphone prend celle qui est réglée), « Terminer la sieste » ou « Terminer la surveillance » selon `service`, dès que le babyphone est en service, démarrage compris. Un bouton refusé est grisé, avec le texte de son premier motif, lu avec lui par un lecteur d'écran.
- **Confirmation de « Terminer »** : une fenêtre `<dialog>` modale, « Terminer la sieste ? » avec « Plus aucune alerte ne partira. » (« Terminer la surveillance ? » seul pour la Surveillance), « Annuler » en premier et au focus. Une fenêtre ouverte alors que le service a fini ailleurs se ferme d'elle-même : on ne confirme pas la fin d'autre chose. Elle se ferme aussi quand l'alarme se met à sonner (rien n'est envoyé) : une fenêtre modale rend le reste de la page inerte, « Arrêter l'alarme » compris ; le parent arrête l'alarme, puis redemande.
- **Changement venu d'ailleurs** (D113) : un bandeau « Sieste lancée », « Surveillance lancée », « Sieste terminée » ou « Surveillance terminée », avec « Fermer », **sans changer d'écran**. Il suit le `service`, pas le `mode` : la fin d'un compte à rebours ou un redémarrage en pleine Sieste ne sont pas des nouvelles pour un parent. Un changement est celui de l'appareil quand il suit de moins de `OWN_ACTION_MS` (5 s) une requête qu'il a envoyée ; la requête est notée à son départ, pas à sa réponse, et le changement est daté de la réception de l'état (le flux peut apporter le nouvel état avant la réponse). Le premier état de l'app n'est pas un changement.
- Sans aucun état : « Connexion au babyphone… », ou « L'état du babyphone n'est pas connu. » si rien n'est venu.

### Pannes, température et heure (lot 10)

Le babyphone juge et l'app affiche. Les règles des pannes, les textes et les réponses de `POST /api/reboot` : `docs/features/surveillance.md` ; les seuils des couleurs et la correction : `docs/features/temperature.md`.

- **Avertissements** (`failureWarnings`, `src/state/failures.ts`) : du plus grave au moins grave, un au plus par partie (micro, détection, internet, envoi). L'écran d'état les montre tous, celui du micro avec « Refaire le test » ; le live (`FailureWarning`) seulement le premier, et aucun quand le babyphone ne répond plus. Sans internet : « Aucune alerte ne peut partir » / « Le babyphone n'a pas internet. ».
- **Redémarrage** (`RebootButton`) : « Redémarrer le babyphone » quand le babyphone le permet (`reboot_allowed`), sur l'écran d'état et, sur un téléphone, sur le live. Après confirmation, « Le babyphone redémarre… » jusqu'à ce que le mode passe à `starting`, qu'un état arrive après une coupure du flux, ou au bout de 3 min (`followRestart`, `src/state/restart.ts`). La fenêtre se ferme quand l'alarme sonne.
- **Température et humidité** (`ClimateLine`) : sur l'écran d'état avec « mesuré à 14:32 », ou « Capteur indisponible » ; sur le live sans l'heure, et rien sans mesure.
- **Aussi sur l'écran d'état** : la dernière panne réparée (« Détection relancée à 14:10 »), « Le babyphone n'est pas encore à l'heure », « Babyphone : 52 °C » ou l'avertissement « Le babyphone chauffe trop ».

### Les réseaux (lot 9)

Sur le Pi, le réseau passe par `nmcli` : essayé en partie le 2026-12-27 (`docs/plans/resultats-tests-prealables.md`, « Lot 9 », « Livrable »).

- **Réglages, « Réseaux du babyphone »**, pour tous les appareils : la liste enregistrée (le réseau utilisé, sa bande, sans bouton « Supprimer »), la suppression après confirmation, « Ajouter un réseau ».
- **« Ajouter un réseau »** : la liste de la page de configuration. L'app cherche à l'ouverture. Hors du Wi-Fi de configuration, le réseau choisi est **enregistré** sans être essayé ; sur ce Wi-Fi, que la recherche ne ferme pas, il est rejoint.
- **Ce qui est arrivé** à un choix n'est dit que tant que les Réglages restent ouverts ; la page de `10.42.0.1` le dit dans tous les cas. L'app attend 10 s de lectures identiques (`SETTLE_MS`), en supposant que le test d'internet du babyphone finit bien avant.
- **Sur le Wi-Fi de configuration** : un bandeau (« Choisir un réseau »), la Sieste grisée, et, pour un appareil non appairé, « Choisis d'abord le Wi-Fi du lieu » avec un lien vers la page. Chaque geste est signalé au plus une fois toutes les 30 s.
- **Limite** : le live d'un téléphone en paysage cache le bandeau.
- **La page de configuration** (`frontend/wifi.html`, `src/wifi/`) partage la liste avec l'app : ni routeur, ni flux d'état, ni service worker. Détail : `docs/features/reseau.md`.

### Appareils (`/phones`)

*Amendé le 2026-12-24 (lot 8)* : l'écran « Téléphones » est devenu « Appareils ».

- **La liste** vient de `recipients` dans l'état, **groupée par personne** (d'après `GET /api/nest`), la sienne en premier : le nom, « (cet appareil) », « Vu à l'instant / il y a N heures / il y a N jours », l'interrupteur « Reçoit les alertes » (`PATCH /api/phones/{id}`) et « Retirer ». Un changement s'affiche quand le flux l'apporte.
- **Dernier destinataire joignable en service** (le seul à recevoir les alertes avec un abonnement valide) : l'interrupteur est grisé, avec « Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service » (F-32), et « Retirer » aussi. Le **dernier appareil du super admin** ne se retire pas.
- **Abonnement invalide ou absent** (F-37) : le badge « Ne peut pas recevoir les alertes » et « Ouvre Marmotte sur cet appareil pour activer les notifications. » ; sur cet appareil, un lien vers les Réglages.
- **« Ajouter un appareil »** : pour qui, « en plus » ou « il remplace… », puis le QR code, le code d'invitation, le temps restant et « Partager ». **« Retirer »** : une confirmation, avec le code de sécurité quand il est exigé.
- **« Je prends les alertes »** (F-33, `POST /api/phones/take-alerts`) : grisé, avec sa raison et un lien vers les Réglages, quand les notifications de cet appareil ne sont pas activées ou que son abonnement est invalide.
- **« Tous les appareils »** : `receives_alerts` à vrai pour chaque appareil dont l'abonnement est valide (un `PATCH` par appareil, ensemble). Un échec partiel est dit (« 1 appareil sur 2 a été changé. Les autres n'ont pas pu l'être. … ») ; si tous échouent, c'est l'échec de l'ensemble. Grisé, avec sa raison, quand il n'y a rien à changer.

Les droits : `docs/features/appairage.md`.

### Réglages (`/settings`)

- **Babyphone** (`GET` et `PATCH /api/preferences`, chaque réglage s'enregistre seul) : sensibilité (basse, moyenne, haute), pause anti-rafale (30 à 600 s), durée du compte à rebours (5 à 300 s), caméra à la demande et, depuis le lot 10, « Correction de la température (en °C) » (−5 à +5, une décimale, virgule ou point) à côté de la température affichée. Les durées sont vérifiées avant l'envoi (entier, bornes). Un réglage qu'on ne peut pas lire est dit, avec « Réessayer ».
- **Le nid** (super admin seulement) : son nom, et le code de sécurité (l'ancien est demandé).
- **Cet appareil** : son nom (`PATCH /api/phones/{id}`, gardé sur l'appareil après la réponse), « Installer l'app » quand le navigateur le propose, et les notifications (activer, état, « Envoyer un test »).
- **Version** : `version` de l'état.

### Notifications, service worker et mise à jour

**Le service worker** (`src/sw.ts`, vite-plugin-pwa en mode `injectManifest`) :

- **Cache** : Workbox garde les fichiers de la construction (pages, scripts, styles, images, manifeste), pour que l'app s'ouvre sans réseau ; les anciens sont nettoyés. Rien d'autre : ni l'API, ni le flux.
- **Navigations** : toutes les routes de l'app reçoivent `index.html`, sauf `/api/`, `/push-test/`, `/live-test/` et `/admin/` (`NON_APP_PATHS`), qui vont au réseau.
- **`clients.claim()` à l'activation** : la page qui a enregistré le worker (la première visite) est tout de suite contrôlée, donc une alerte touchée met cette fenêtre devant au lieu d'en ouvrir une seconde. Un rechargement forcé contourne le worker : la page reste non contrôlée jusqu'à sa prochaine navigation normale, et un toucher entre-temps ouvre une seconde fenêtre, sans gravité.
- **`push`** : Chrome et Firefox lancent le worker ; iOS affiche seul le message déclaratif et ne le lance pas. Le message, `{"web_push": 8030, "notification": {title, body, lang, navigate, tag}}`, est affiché avec `showNotification(title, { body, lang, tag, data: { navigate } })`. Un contenu absent ou illisible donne quand même une notification, « Marmotte », qui ouvre `/`.
- **`notificationclick`** : la notification se ferme ; une fenêtre de l'app déjà ouverte (contrôlée par le worker, pas sur un chemin de `NON_APP_PATHS`) est mise devant (`focus()` d'abord, tant que le toucher le permet) puis envoyée sur `navigate` ; quand `navigate` est `/` (la notification de test, qui dit seulement que tout marche), elle est **seulement mise devant**, sans `navigate()` (celui-ci recharge la page) ; les alertes, qui pointent vers `/live`, gardent le focus puis `navigate()`. Sans fenêtre, ou si la navigation est refusée, une fenêtre s'ouvre dessus. Un `navigate` d'une autre origine devient `/` : une notification n'emmène jamais ailleurs.
- **Sur iOS, `notificationclick` ne s'exécute pas** : la notification est déclarative, donc c'est le système qui ouvre l'adresse `navigate`. Toucher la notification de test en plein premier lancement **recharge donc la page** ; la règle d'ouverture la renvoie sur `/welcome`, qui reprend à l'étape des notifications si l'appareil est appairé (« Reprise après un rechargement », plus haut). Le correctif du worker (seulement mettre devant) ne sert que sur Chrome et Firefox.

```mermaid
sequenceDiagram
    participant D as marmotte-detection
    participant N as marmotte-notifications
    participant P as Apple ou Google
    participant T as Téléphone
    participant A as App
    D->>N: alerte écrite dans la file
    N->>P: Web Push déclaratif
    P->>T: notification, écran verrouillé
    T->>A: toucher : ouvre navigate, soit /live
    A->>A: règle d'ouverture : rien de plus sur /live
    A->>A: le live, image et son ou Toucher pour le son
```

*Une alerte touchée mène toujours au live, quel que soit le mode. Sur iPhone, le toucher d'une notification ne compte sans doute pas comme un geste pour le son : on s'attend à « Toucher pour le son » (F-25, à confirmer à l'essai).*

**L'abonnement** (`enableNotifications`, `src/device/notifications.ts`) :

- La **permission est demandée à la première ligne du geste**, avant tout `await` : iOS ne l'accepte que dans le geste.
- La **clé VAPID est préchargée avant le toucher** : le panneau qui propose « Activer » la charge à l'affichage et la surveille, pour qu'entre la permission et `subscribe()` il n'y ait aucun appel réseau (sur iPhone, un aller-retour réseau à cet endroit risque de perdre le geste). Une clé qui n'a pas pu être chargée est demandée dans le geste, en repli.
- **« Activer » ne reste jamais grisé** : une fois l'autorisation donnée, le navigateur a 8 s pour son service worker, puis 20 s pour s'abonner (`SUBSCRIBE_TIMEOUT_MS`). Passé l'un de ces délais, le bouton revient avec « Le navigateur n'a pas répondu. Vérifie que cet appareil a internet, puis réessaie. » Le temps que met le parent à répondre à la demande d'autorisation ne compte pas. Un abonnement qui arrive après les 20 s, app ouverte, est quand même envoyé au babyphone : il a pu remplacer celui d'un second essai : sans cet envoi, les alertes partiraient vers une adresse morte. Le panneau passe alors à « activées ». App fermée avant cette réponse tardive : les alertes peuvent se perdre jusqu'à la prochaine ouverture, qui renvoie le bon abonnement.
- `serviceWorker.ready` est plafonné à `REQUEST_TIMEOUT_MS` : sans service worker (`npm run dev`), l'attente ne dure pas. Puis `pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })` (un abonnement fait avec une autre clé, par exemple après un effacement des données du babyphone, est terminé d'abord), puis `POST /api/notifications/subscriptions` (`endpoint`, `keys`), qui rattache l'abonnement à l'appareil qui appelle. L'appareil retient qu'il est abonné.
- Les échecs ont chacun leur texte : `denied` (autorisation refusée, à changer dans les réglages du navigateur ou de l'appareil), `unsupported` (le navigateur ne sait pas s'abonner : essayer Chrome, Firefox ou Safari, en https), `browser-silent` (le navigateur n'a pas répondu à temps), `refused-by-babyphone` (422 : l'adresse d'abonnement n'est pas utilisable, par exemple celle de Windows pour Edge), `babyphone-error` (le babyphone a échoué autrement, un 5xx ou un refus : « Le babyphone n'a pas pu enregistrer cet appareil. Réessaie dans un instant. »), `unreachable` (« Le babyphone ne répond pas. Vérifie le Wi-Fi, puis réessaie. »).
- **À chaque ouverture**, si l'autorisation est donnée, `resendSubscription` renvoie sans rien dire l'abonnement courant (ou un neuf si le navigateur a perdu le sien) : Apple peut mettre fin à un abonnement sans le dire, et le babyphone doit avoir le bon (P45, lot 8). Elle ne demande jamais rien, ne montre rien et ne lève jamais d'erreur.

**La mise à jour de l'app** : la nouvelle version du service worker s'installe en arrière-plan et **attend** (`registerType: "prompt"`) ; il n'y a aucun rechargement automatique. Un discret bandeau « Nouvelle version : toucher pour recharger » s'affiche alors sous l'en-tête de tous les écrans (`Banners`). Elle s'applique à l'ouverture suivante (voir « Ouverture de l'app »), avant la règle, jamais en plein live.

**Le manifeste** : nom « Marmotte », `display: standalone`, `start_url: /`, `scope: /`, `lang: fr`, couleur de fond `#f7f5f2`, icônes de 192 et 512 px, une version « maskable » et `apple-touch-icon`, toutes provisoires (lot 12).

### Identité de l'appareil

L'appareil garde, dans `localStorage` :

| Clé | Sens |
|---|---|
| `marmotte.paired` | Cet appareil a été appairé au moins une fois : distingue un retrait d'un appareil neuf |
| `marmotte.subscribed` | Le babyphone a l'abonnement de cet appareil (effacé à un retrait) |
| `marmotte.deviceName` | Le nom de l'appareil, tel que les parents le voient dans la liste |
| `marmotte.welcomeDone` | Le premier lancement est terminé (ou remis à « Plus tard ») |
| `marmotte.soundKeptMuted` | Le son du live est « coupé et gardé » |

Un stockage que le navigateur refuse (cookies bloqués, mode privé, plein) ne fait jamais lever une lecture ou une écriture : l'erreur est journalisée et l'appareil se comporte comme s'il n'avait rien gardé. `detectPlatform` (iPhone, iPad, Android, PC, installé ou non) sert au premier lancement et aux notifications.

### Client généré et cache

- **Le client** : hey-api (`@hey-api/openapi-ts` **0.99.0**, version figée : il est encore en 0.x) génère dans `src/api/generated/` les types, les fonctions d'appel (client fetch) et, par son greffon TanStack Query, `getStateOptions()`, `getStateQueryKey()`, `postSiesteMutation()`, etc. La configuration est `frontend/openapi-ts.config.ts` ; les énumérations deviennent des objets (`RefusalCode.NO_RECIPIENT`). Les noms viennent du back : `MarmotteApi.get_openapi_operation_id` donne à chaque route le nom de sa fonction de vue (`get_state`, `post_sieste`…), et un test du back vérifie qu'ils sont uniques.
- **`just api`** exporte le schéma (`cd backend && uv run python manage.py export_api_schema`, qui écrit `frontend/openapi.json` trié et indenté) puis génère le client (`npm run api:generate`). Le schéma et le code généré (`src/api/generated/`, et `src/routeTree.gen.ts` que le plugin de TanStack Router écrit) sont **versionnés**, jamais retouchés à la main, exclus d'ESLint et de Prettier ; la CI échoue s'ils ne sont plus à jour. Une montée de version du back change `info.version` du schéma, donc `frontend/openapi.json`.
- **Configuration** (`src/api/client.ts`) : adresse relative (même origine), `REQUEST_TIMEOUT_MS` (8 s) par appel (`AbortSignal.timeout`, avec un repli pour iOS avant 17.4, qui n'a pas `AbortSignal.any`), et un refus du back (401, 403, 409, 429, 503), `{"detail", "code"}`, devient une `ApiRefusal` ; un 401 `not_paired` dit à l'app qu'elle n'est plus appairée. Les entrées dans le nid ont `PAIRING_TIMEOUT_MS` (60 s). Un **502 ou un 504** (la réponse de nginx quand le web est arrêté ou trop lent, une page HTML et non un `ErrorOut`) devient une `GatewayError`, quel que soit son corps ; un 503 au format `ErrorOut` reste un refus de l'API. Toute autre erreur (réseau, délai, abandon : `TypeError`, `TimeoutError`, `AbortError`) et la `GatewayError` sont un babyphone **injoignable** (`isUnreachable`) : un code qui reçoit une erreur la trie par `instanceof ApiRefusal` ou `isUnreachable`, jamais en supposant un `ErrorOut`.
- **Textes des refus** (`api/refusals.ts`) : un `switch` exhaustif sur `RefusalCode` généré ; un code ajouté au back casse la compilation du front au lieu d'afficher un texte vide. Un code que l'app ne connaît pas (ou `not_found`) a son texte générique. Le code `too_many_requests` n'est pas un `RefusalCode` : c'est nginx qui le répond (429, limites par adresse), et son texte est « Trop de demandes, réessaie dans quelques secondes. ».
- **Le cache** (`queryClient`, un seul nouvel essai, `networkMode: "always"` pour les lectures et les actions) : TanStack Query met par défaut une requête en pause tant que l'appareil est hors réseau et l'envoie au retour du réseau, ce qui grisait « Lancer la Sieste », « Terminer » ou « Je prends les alertes » sans un mot, puis lançait l'action plus tard, en silence ; l'app a ses propres délais, donc la requête part et échoue avec le texte d'un babyphone injoignable. L'état n'y est écrit que par le flux, et par la lecture de l'ouverture, qui est un vrai état. **Aucune mutation n'écrit l'état du babyphone dans le cache** (ni mise à jour optimiste, ni nouvelle lecture HTTP de l'état) : le résultat d'une action arrive par le flux, et l'alarme lit « l'état à la dernière nouvelle » dans ce cache, qu'une écriture décalerait. Les réglages se lisent avec `GET /api/preferences` et se relisent après un `PATCH` (invalidation). La clé VAPID est lue une fois et gardée. Les téléphones se lisent dans l'état.
- **Outils de débogage** de TanStack (Router, Query) : en développement seulement, absents de la construction.

## Configuration & Utilisation

Aucun réglage propre à l'app. *Amendé le 2026-12-20 (lot 7)* : `MARMOTTE_FRONTEND_DIR` n'existe plus, `marmotte-web` ne sert plus l'app (voir « Qui sert l'app » plus bas) ; `MARMOTTE_APP_URL` (`backend/.env`) est l'adresse de l'app, celle que les notifications ouvrent : `https://<nom>` sur le Pi, `http://localhost:4173` sur le PC.

Constantes (dans le code, sans variable ; valeurs de départ à ajuster au livrable) :

| Constante | Valeur | Module | Effet |
|---|---|---|---|
| `REQUEST_TIMEOUT_MS` | 8 s | `api/client.ts` | Délai d'une requête, et plafond de la lecture de l'état à l'ouverture |
| `SUBSCRIBE_TIMEOUT_MS` | 20 s | `device/notifications.ts` | Délai du navigateur pour s'abonner aux notifications, après l'autorisation |
| `OFFER_TIMEOUT_MS` | 25 s | `api/client.ts` | Délai de l'offre du live |
| `PAIRING_TIMEOUT_MS` | 60 s | `api/client.ts` | Délai d'une entrée dans le nid (les essais de code font la queue) |
| `SSE_SILENCE_MS` | 20 s | `state/stateStream.ts` | Silence du flux avant « le babyphone ne répond pas » |
| `SUSPENDED_GAP_MS` | 5 s | `state/stateStream.ts` | Trou entre deux vérifications qui fait croire à une page gelée |
| `CLOSED_RETRY_MS` | 3 s | `state/stateStream.ts` | Une source fermée par le navigateur (502 de nginx) est remplacée après ce délai |
| `REOPEN_AFTER_MS` | 60 s | `state/opening.ts` | Arrière-plan au-delà duquel un retour est une ouverture |
| `OWN_ACTION_MS` | 5 s | `state/ownActions.ts` | Un changement de mode qui suit une action de l'appareil est le sien |
| `LIVE_RETRY_MS` | 5 s | `live/session.ts` | Pause entre deux essais du live perdu |
| `NO_VIDEO_RETRY_DELAY_MS` | 1,5 s | `live/session.ts` | Pause avant le nouvel essai d'une première réponse sans vidéo |
| `ICE_GATHERING_MAX_MS` | 2 s | `live/session.ts` | Plafond de la collecte ICE |
| `FIRST_DATA_TIMEOUT_MS` | 10 s | `live/session.ts` | Essai qui n'a rien reçu après la réponse : `broken` |
| `FROZEN_MS` | 3 s | `live/progress.ts` | Compteur immobile : image figée |
| `DURABLE_CUT_MS` | 2 min | `connection/diagnosis.ts` | Coupure durable du live, et délai de l'alarme |
| `MIC_TEST_RETRY_MS` | 3 s | `components/micLevel.ts` | Nouvelle demande du test du micro |
| `DOUBLE_TAP_MS` | 300 ms | `live/usePinchZoom.ts` | Deux touchers plus rapprochés : un double toucher, retour à 1x |
| `WIDE_QUERY` | 900 x 600 px | `components/useMediaQuery.ts` | Seuil du grand écran |

**Développer sur le PC** (à la racine du dépôt, `backend/.env` avec `MARMOTTE_SIMULATION=true`, base migrée) :

```bash
just go2rtc                       # go2rtc et la fausse caméra (ffmpeg requis)
just web                          # l'API, le flux, la boucle du web : port 8000
cd frontend && nvm use && npm run dev    # Vite sur le port 5173 : il relaie /api vers le port 8000
cd backend && uv run python -m marmotte.detection --wav .data/essai/bruit.wav --loop --realtime   # micro ok
```

`npm run dev` n'a **pas de service worker** (un cache cacherait les changements) : les notifications n'y marchent pas (« Activer » répond « Le navigateur n'a pas répondu » au bout de 8 s). Pour essayer l'app construite, le service worker et les notifications : `cd frontend && npm run build`, puis `npm run preview` (Vite, port 4173, qui relaie `/api` vers `just web` et sert les mêmes en-têtes que nginx, `Content-Security-Policy` comprise) ; `localhost` est un contexte sécurisé. `MARMOTTE_APP_URL=http://localhost:4173` dans `backend/.env`, avec `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`, pour qu'une notification touchée ouvre l'app (les pages `/push-test/` et `/live-test/` restent sur le port 8000, servies par Django). Les parcours à la main sont dans `docs/runbooks/tester-l-app.md`.

**Régénérer le client** après un changement de l'API du back ou de sa version : `just api`, puis commiter `frontend/openapi.json` et `frontend/src/api/generated/` avec le changement.

**Déployer** : `just deploy` construit l'app sur le PC (`npm ci` puis `npm run build`, **Node 24 dans le shell** : `nvm use` dans `frontend/`) et envoie `frontend/dist/` dans `/srv/marmotte/frontend/` sur le Pi (un dossier de fichiers ordinaires, créé par `just prepare-pi`, d'où nginx la sert), avec le back. La recette s'arrête avant de construire si ce dossier n'est pas modifiable. Le Pi n'a pas besoin de Node.

**Qui sert l'app** : nginx, sur le Pi (`system/nginx/nginx.conf`), et rien d'autre : `GET /` sur le web répond 404. Il reprend les règles de l'ancienne vue Django : `/assets/*` (noms à empreinte) en `Cache-Control: public, max-age=31536000, immutable` ; `index.html`, `sw.js` et le manifeste en `no-cache` ; toute autre adresse hors de `/api/`, `/push-test/` et `/live-test/` reçoit `index.html` (une route de l'app : `/live`, `/setup`…), toujours en `no-cache` ; un fichier absent sous `/assets/` donne 404 et jamais `index.html` (un vieil onglet qui demande un script à empreinte disparu ne doit pas recevoir une page HTML) ; un chemin qui sort du dossier (`..`, lien symbolique) ne livre jamais un fichier extérieur. Les adresses servies, les limites et les en-têtes : `docs/features/nom-et-https.md`. *Amendé le 2026-12-20 (lot 7)* : la vue Django `marmotte/webapp/` (et `MARMOTTE_FRONTEND_DIR`, et son 503 « L'app n'est pas construite ») est retirée ; c'était un module provisoire (D121, entrée 27 du backlog).

## Points d'attention

- **L'alarme sur iPhone** (essai du 2026-12-25) : elle est entendue avec le bouton silencieux. Avec un mode **Concentration**, elle n'a pas été entendue (un seul essai, cause non établie) : ne pas compter sur le son tant que l'essai n'est pas refait. Sans toucher préalable, ou si le son reste coupé, l'alarme ne peut être que visuelle sur iPhone, et le dit. Le verrou d'écran d'une app installée reste à essayer (`docs/runbooks/tester-l-app.md`).
- **Sur iPhone, le son du live après une alerte touchée** : on s'attend à « Toucher pour le son » (F-25, à confirmer à l'essai).
- **`navigator.onLine` ne prouve rien quand il est vrai** : sur iOS, il peut rester vrai sur un Wi-Fi sans issue. Le diagnostic retombe alors sur « Le babyphone ne répond pas », qui reste juste.
- **Edge et Brave** : l'adresse d'abonnement d'Edge (Windows) est refusée par le back, qui n'accepte que celles d'Apple, de Google et de Mozilla ; l'app le dit (« Ce navigateur ne peut pas recevoir les notifications de Marmotte ; utilise Chrome, Firefox ou Safari »). Brave a besoin de « Utiliser les services Google pour la messagerie Push » (`brave://settings/privacy`) : sans lui, `subscribe()` échoue et l'app répond que le navigateur ne sait pas s'abonner (entrée 26 du backlog). Brave sur iPhone ne sait pas installer une app web : l'installation passe par Safari.
- **`/push-test/`** (*amendé le 2026-12-24, lot 8*) : sur iPhone, c'est une app à part, jamais appairée, elle n'y marche plus. Sur PC, un appareil n'a qu'un abonnement : celui de la page remplace celui de l'app, que l'app rétablit à sa prochaine ouverture. La notification de test ouvre l'app (`/`).
- **Arrière-plan** : app cachée ou écran verrouillé, ni message ni alarme (F-45, V2).
- **Le bandeau « venu d'ailleurs » ne suit que le `service`** : un redémarrage du babyphone ou un micro qui tombe, faits ailleurs, ne donnent pas de bandeau ; l'écran d'état les montre, et le live avertit d'un micro en panne (lot 10).
- **Une autorisation retirée dans le navigateur**, app ouverte, ne fait pas revenir le rappel des notifications avant la prochaine ouverture.
- **Alerte et live indépendants** : une panne du live, de l'app ou du réseau de l'appareil ne touche jamais la détection ni l'envoi des alertes.
- **hey-api est en 0.x** : la version est figée, et chaque proposition de Dependabot passe par la CI ; une montée peut demander de retoucher `openapi-ts.config.ts`.
- **Textes, icônes et styles provisoires** : le lot 12 les remplace (les deux icônes de 512 px sont identiques).

## Tests & Vérification

```bash
cd frontend
npx vitest --run                    # les tests Vitest
npm run lint && npm run typecheck && npm run format:check
npm run build                       # tsc -b, puis Vite
npm run e2e                         # les parcours Playwright, sur l'app construite
just lint && just test              # tout, back et front
```

- **Vitest** : les modules sans React avec une horloge simulée (`vi.useFakeTimers()`), un faux `EventSource`, une fausse `RTCPeerConnection`, un faux `navigator` (`src/test/`), et les écrans avec Testing Library et une API simulée. Aucun test n'attend vraiment 1,5, 3, 5, 8, 20, 60 ou 120 s. Couverts : le flux et son silence, le live (une vidéo au premier essai, `video: false` puis vidéo, deux `video: false` avec les seules pistes son, jamais deux fois la même offre, `live_unavailable` puis nouvel essai à 5 s, image figée, fermeture en cachant l'app, caméra revenue), le diagnostic et son ordre, l'alarme (jamais sans contact préalable, hors service ou en Maintenance ; à 2 min ; « Arrêter », puis réarmement ; même en « coupé et gardé » ; le temps caché ne compte pas ; une horloge reculée ne la retarde pas), l'ouverture, « en service », l'identité de l'appareil, un texte pour chaque code de refus, les écrans et leurs boutons grisés.
- **Playwright** (`frontend/e2e/`, sur 3 profils : un iPhone en portrait et un iPad Pro en paysage avec WebKit, un PC avec Chromium) : le premier lancement jusqu'à l'état (guide d'installation sur iPhone, phrase neutre sur PC, et sur PC un rechargement au premier lancement, qui ramène aux notifications), la mise en place jusqu'à la Sieste puis le live, l'ouverture en service sur le live, une alerte qui ouvre `/live`, l'appareil hors réseau (`setOffline`), le flux silencieux (message en moins de 30 s), l'app ouverte sans babyphone (aucun écran noir), et l'état et le live côte à côte sur iPad. Le babyphone est simulé **dans la page** (`e2e/fakeBabyphone.ts` : requêtes interceptées, flux d'événements, `RTCPeerConnection` dont `getStats` croît), avec l'horloge de Playwright ; toute requête hors de l'origine de l'app fait échouer le test. Le service worker y est bloqué (`serviceWorkers: "block"`) : il se vérifie sur les appareils.
  - `reuseExistingServer: false` : le serveur de l'app construite (`npm run preview`, port 4173) est lancé par Playwright, jamais un serveur déjà lancé à la main (son proxy enverrait `/api` au vrai back) ; un port occupé arrête le run avec un message clair. `MARMOTTE_E2E=1` coupe le proxy `/api` de `vite preview` pour le seul run de Playwright.
  - **WebKit demande des bibliothèques système** : une fois, `cd frontend && sudo npx playwright install-deps webkit` (ou `sudo apt-get install libmanette-0.2-0`), après `npx playwright install chromium webkit`. Sans elles, seuls les parcours Chromium tournent.
- **CI** : le job du back exporte le schéma et échoue s'il diffère de `frontend/openapi.json` ; le job du front régénère le client et échoue s'il diffère (un fichier généré non suivi aussi), puis lint, types, format, Vitest, construction, contrôle de `routeTree.gen.ts`, et les parcours Playwright (navigateurs en cache, clé : la version de Playwright ; rapport gardé seulement sur un échec). *Amendé le 2026-12-24 (lot 8)* : `e2e/pairing.spec.ts` ajoute les parcours d'appairage (créer, rejoindre, code faux, retrait pendant le live sans alarme, invitation, retrait en fin de liste).
  *Amendé le 2026-12-29 (lot 10)* : `e2e/failures.spec.ts` suit une panne de la détection jusqu'au redémarrage (avertissement, bouton, confirmation, « Le babyphone redémarre… », retour).
- **À la main, sur les appareils** : le vrai live, les vraies notifications, le service worker, le zoom et l'alarme avec le bouton silencieux (`docs/runbooks/tester-l-app.md`). Le parcours sur le PC (Brave) a été essayé par l'auteur le 2026-12-09 : service worker et manifeste, notifications simulées et vraies, ouverture, mise en place, Sieste, « Terminer », bandeau d'un changement venu d'ailleurs, coupures, live (Jour / Nuit, son, disposition, reprise après un arrêt de go2rtc). Le zoom au doigt, Téléphones et Réglages n'ont pas d'essai à la main enregistré. Le livrable sur le Pi, l'iPhone et l'iPad reste à faire. *Amendé le 2026-12-25* : fait en partie le 2026-12-12 ; l'alarme avec le bouton silencieux a été essayée le 2026-12-25 (`docs/plans/resultats-tests-prealables.md`, sections « Lot 6 » et « Lot 8 »).

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `frontend/src/main.tsx`, `services.ts`, `router.tsx` | Démarrage, objets uniques, routeur |
| `frontend/src/sw.ts` | Le service worker : cache, `push`, `notificationclick` |
| `frontend/src/api/client.ts`, `refusals.ts`, `failureText.ts` | Configuration du client généré, textes des refus |
| `frontend/src/api/generated/` | Sortie de hey-api (versionnée, jamais retouchée) |
| `frontend/src/state/` | Flux d'état, ouverture, « en service », décomptes, changements venus d'ailleurs, bornes des réglages, pannes, redémarrage, climat |
| `frontend/src/live/` | Session du live, image figée, son, zoom |
| `frontend/src/connection/` | Diagnostic, alarme, moniteur, Web Audio, écran allumé |
| `frontend/src/device/` | Identité, plateforme, installation, notifications, partage, étapes du premier lancement |
| `frontend/src/pwa/` | Mise à jour du service worker, lecture d'un push |
| `frontend/src/components/` | Les écrans (`StatusScreen`, `LiveView`, `SetupFlow`, `PhonesScreen`, `SettingsScreen`, `WelcomeFlow`, `UnpairedScreen`), `ClimateLine`, `FailureWarning`, `RebootButton`, `pairing/`, `nest/`, `Banners`, `WatchLayout`, `RouteProblems` (adresse inconnue, erreur) |
| `frontend/src/routes/`, `routeTree.gen.ts` | Une route par fichier, et l'arbre généré (versionné) |
| `frontend/src/test/` | Les faux (API, `EventSource`, `RTCPeerConnection`, page, push) des tests |
| `frontend/src/styles/` | Variables et styles communs (provisoires) |
| `frontend/e2e/`, `playwright.config.ts` | Les parcours Playwright et le faux babyphone |
| `frontend/openapi.json`, `openapi-ts.config.ts` | Le schéma exporté du back, la configuration de hey-api |
| `frontend/vite.config.ts` | Vite, le plugin de TanStack Router, vite-plugin-pwa (manifeste, `injectManifest`) |
| `system/nginx/nginx.conf` | Ce qui sert l'app construite sur le Pi, et relaie `/api` (la vue Django `webapp` est retirée depuis le lot 7) |
| `backend/marmotte/api.py`, `base/management/commands/export_api_schema.py` | Noms courts des routes, export du schéma |
| `backend/marmotte/notifications/views/test_notification.py` | La notification de test, envoyée à tous les appareils abonnés, qui ouvre `/` |
| `justfile` | `just api`, `just web`, `just deploy` (envoie l'app dans `/srv/marmotte/frontend/`) |
| `.github/workflows/ci.yml` | Schéma, client et arbre des routes à jour, Playwright |

## Références

- Issue #8 (lot 6) ; plan : `docs/plans/2026-12-08-lot-6-app-socle.md`, conception : `docs/plans/2026-12-08-lot-6-app-socle-design.md`.
- Décisions et propositions : D112 à D121, P56, P57, P60, P73 ; exigences F-04, F-07, F-25, F-29, F-30, F-32 à F-37, F-43, F-56 à F-60.
- Lot 7 (nom et HTTPS) : issue #9, `docs/features/nom-et-https.md`.
- Voir aussi : `docs/features/appairage.md`, `docs/features/surveillance.md`, `docs/features/temperature.md`, `docs/runbooks/tester-l-app.md`, `docs/features/live.md` (les règles du client du live), `docs/features/notifications.md`, `docs/features/modes-et-etat.md` (le flux d'état, les modes), `docs/technique/choix-techniques-et-architecture.md` (§ 9.2, § 13), `docs/fonctionnel/specs-fonctionnelles.md`, `frontend/README.md`.
