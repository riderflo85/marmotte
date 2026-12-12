# Lot 6 : app socle — design

> **Statut** : du 2026-12-08, relu (questions d'un constructeur réglées), à valider par l'auteur. Plan d'exécution : à écrire après validation. Issue : #8.

## Intention

Donner aux parents **l'app Marmotte** : une PWA installée sur l'écran d'accueil, qui reçoit les alertes et, au toucher, **ouvre le live**. Elle montre l'état du babyphone en temps réel, guide la **mise en place** (cadrage, test du micro, choix du mode) et permet de **terminer** la sieste ou la surveillance. Elle gère aussi les destinataires, les réglages et les pannes (micro, caméra). Elle ne laisse jamais un écran noir : quand rien n'arrive, elle dit pourquoi (cet appareil, le babyphone, ou le live) et ce qu'il faut vérifier.

L'app vise trois sortes d'appareils :

- **le téléphone** de chaque parent : un coup d'œil de 30 s à 1 min en Sieste ou en Surveillance ;
- **une tablette (iPad Pro) ou un PC** : posés, écran allumé, le live peut tourner longtemps.

Les lots 3, 4 et 5 ont construit tout ce qui se passe sur le babyphone : notifications, modes, état, flux SSE, live. Ce lot écrit l'app qui s'en sert. Livrable : **l'app installée reçoit une alerte et ouvre le live**.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - **PWA** installable :
    - manifeste ;
    - service worker qui garde l'app en cache, pour qu'elle s'ouvre hors réseau ;
    - affichage des notifications sur Chrome ;
    - ouverture de `/live` au toucher.
  - **Client d'API typé** généré à partir du schéma OpenAPI (P57). La CI échoue si le schéma ou le client ne sont plus à jour.
  - **Écrans** :
    - premier lancement ;
    - état ;
    - live, avec le zoom au doigt (F-29) ;
    - mise en place (F-56) ;
    - téléphones et destinataires (F-32 à F-34, F-37) ;
    - réglages ;
    - messages hors réseau et de coupure (F-30, F-43).
  - **Ouverture conditionnée** :
    - en service, le live d'abord ;
    - sinon, l'état ;
    - une alerte touchée mène toujours au live (F-25).
  - **Le live côté client**, selon les règles du lot 5 :
    - une connexion neuve à chaque essai, et un seul nouvel essai sans image ;
    - le son seul quand la caméra est en panne ;
    - le noir et blanc la nuit ;
    - un seul bouton de son, à trois états ;
    - l'écran gardé allumé ;
    - la détection de l'image figée et la reconnexion automatique.
  - **Diagnostic d'une coupure** : l'appareil hors réseau, le babyphone qui ne répond pas, ou le live en panne. Message en moins de 30 s (F-43). L'appareil sonne lui-même après 2 min sans nouvelles du babyphone.
  - **Côté back** :
    - des noms courts pour les routes de l'API ;
    - l'export du schéma ;
    - le service de l'app construite, routes de l'app comprises (P60) ;
    - la notification de test qui ouvre `/` et part à tous les appareils abonnés.
  - **Déploiement** : `just deploy` construit le front et l'envoie sur le Pi de dev.
- **Non-objectifs** (autres lots ou V2) :
  - appairage, clé d'appareil, « Ce téléphone n'est plus appairé » (F-05, F-06, F-08 à F-10, F-47) : lot 8 ;
  - nom du babyphone et HTTPS durable : lot 7 ; on garde l'installation HTTPS du lot 3 sur le Pi de dev ;
  - température et sa correction, âge de la dernière image, « IA active » (F-38 à F-42) : lot 10 ;
  - notification envoyée par le babyphone quand son live tombe en panne (F-44) : lot 10 ;
  - réseaux Wi-Fi : lot 9 ; mises à jour : lot 11 ;
  - design final, 3D, textes et icônes définitifs : lot 12 (D73 à D75) ;
  - notifications dans Brave : backlog, entrée 26 ;
  - essai sur un vrai Android : au dernier lot, avec l'essai final ; ce lot essaie Chrome sur le PC ;
  - le veilleur qui verrait une coupure du babyphone sans app ouverte : V2 (D27, F-45).
- **Anti-objectifs** :
  - un écran noir ou une image figée sans explication ;
  - poster deux fois la même offre WebRTC (piège du lot 5 : le live meurt vers 30 s) ;
  - une alerte qui dépend de l'app ouverte (elles partent du babyphone, l'app n'y est pour rien) ;
  - une requête vers internet depuis l'app : polices, scripts, statistiques ou serveur STUN venus d'ailleurs. Tout est embarqué ; seules les notifications passent par Apple ou Google, et c'est le babyphone qui les envoie ;
  - un changement d'écran qui arrache le parent à ce qu'il fait, parce qu'un autre appareil a agi ;
  - un live qui continue en cachette, écran quitté ou app en arrière-plan : il garde la caméra à la demande allumée et vide la batterie ;
  - un test automatique qui attend en temps réel.

## Contraintes

- **Versions** (vérifiées sur npm le 2026-12-08) :
  - React 19.3, TypeScript 6.0, Vite 8.4, Vitest 5 (déjà là) ;
  - nouveaux :
    - `@tanstack/react-router` 1.171 et `@tanstack/router-plugin` 1.170 ;
    - `@tanstack/react-query` 5.108 ;
    - `@hey-api/openapi-ts` **0.99.0, version figée** (pas de `^`) ;
    - `vite-plugin-pwa` 2.0 (Workbox 7.4) ;
    - `@playwright/test` 1.65.

  Les nouveaux paquets sont sous licence MIT, sauf Playwright (Apache 2.0). Aucune dépendance Python nouvelle.
- **Même origine** : `marmotte-web` sert l'app et l'API (P60), donc ni CORS ni second serveur. Le service worker et les notifications exigent le HTTPS :
  - `localhost` sur le PC ;
  - le port 8443 du lot 3 sur le Pi de dev.
- **iPhone et iPad** :
  - l'app s'installe depuis Safari (D84) ;
  - les notifications sont au format déclaratif : iOS les affiche sans lancer le service worker ;
  - le son d'une vidéo ne démarre qu'après un geste ;
  - l'iPad dit « Macintosh » dans son identifiant de navigateur.
- **Règles du live** (lot 5, `docs/features/live.md`) :
  - `iceServers: []` ;
  - deux transceivers en réception seule ;
  - collecte ICE plafonnée à 2 s ;
  - `playsinline` ;
  - `video` lu avant `setRemoteDescription` ;
  - avec la réponse finale `video: false`, seules les pistes son sont branchées ;
  - le noir et blanc par `filter: grayscale(1)`.
- **Le flux SSE** (lot 4) :
  - envoie un état à la connexion, à chaque changement et au moins toutes les 15 s ;
  - porte des durées relatives, que l'app décompte elle-même ;
  - n'est pas protégé jusqu'au lot 8, comme toute l'API.
- **Refus de l'API** : `{"detail", "code"}` en 409 ou 503. L'app écrit ses propres textes à partir de `code`.
- **CI complète sous 15 min**.
- Code, identifiants et commits en anglais ; interface et documentation en français.
- **Commentaires** : chaque usage notable de TanStack (route, chargement, `queryOptions`, `setQueryData`, invalidation, mutation) porte un lien vers la page précise de la doc de TanStack. Les API du navigateur font de même avec MDN : service worker, Push, WebRTC, Wake Lock, Web Audio, `EventSource`.

## Approches

### Construire l'app

| | Principe | Pour | Contre |
|---|---|---|---|
| A. Léger | React Router, `openapi-fetch` avec les types générés, petit magasin maison pour l'état du flux SSE, lectures écrites à la main | Peu de notions, tout se lit d'un bout à l'autre | « Chargement », erreurs et nouvelles tentatives écrits à la main ; `openapi-typescript` déclare TypeScript 5 |
| **B. Outillé, famille TanStack** (retenu) | TanStack Router (routes typées), TanStack Query (cache, nouvelles tentatives, invalidation ; le flux SSE y écrit l'état), fonctions d'appel générées | Chargement, erreurs et nouvelles tentatives fournis ; routes et paramètres vérifiés à la compilation ; outils de débogage ; une doc de référence à lier depuis le code | Plus de notions (clés de cache, invalidation, génération du routeur) ; plus de code généré |

Écartée : un service worker écrit sans l'extension PWA, et pas de routeur. Les specs prévoient l'extension (§ 13.1), et on y perdrait plus qu'on n'y gagnerait.

**La logique délicate reste en dehors de React**, quelle que soit l'approche. Elle est écrite en TypeScript simple et testée seule :

- le live ;
- l'image figée ;
- le diagnostic d'une coupure ;
- l'alarme ;
- l'écran gardé allumé ;
- la surveillance du flux SSE.

React se contente d'afficher.

### Générer le client

TanStack ne fournit aucun générateur à partir d'un schéma OpenAPI : sa page « Community resources » renvoie à des outils tiers.

| Outil | Génère | Pour | Contre |
|---|---|---|---|
| **hey-api** 0.99 (retenu) | Client fetch, types, `queryOptions`, `queryKey` et `mutationOptions` pour TanStack Query | Le plus utilisé ; déclare TypeScript 6 ; produit les briques mêmes de la doc de TanStack | Encore en 0.x : une version mineure peut casser (d'où la version figée) |
| Orval 8 | Client, hooks TanStack Query, faux serveurs MSW, Zod | Version majeure stable | Sa propre couche de hooks par-dessus TanStack ; beaucoup de dépendances |
| openapi-react-query 0.5 | Types seuls, appels par chemin (`$api.useQuery("get", "/api/state")`) | Presque pas de code généré | `openapi-typescript` déclare TypeScript 5 : compatibilité à forcer |
| Kubb 5 | Comme Orval, par greffons | Très complet | Greffons à des versions majeures différentes (migration en cours) |

## Décisions de l'auteur (2026-12-08)

À consigner dans le journal privé des décisions :

- **D112 — ce qu'on voit à l'ouverture** :
  - babyphone en service (compte à rebours, Sieste ou Surveillance) : le **live d'abord**, en grand, avec accès au reste de l'app ;
  - pas en service (démarrage, mise en place, Maintenance) : l'**état**, avec le live et la mise en place à un toucher ;
  - une alerte touchée mène toujours au live ;
  - hors réseau : un message, jamais un écran noir.
- **D113 — navigation** :
  - « Terminer la sieste » ou « Terminer la surveillance » est sur l'écran d'état, avec une confirmation ;
  - quitter le live coupe sa connexion ;
  - l'écran ne change tout seul qu'à l'ouverture et après une action de l'appareil lui-même : lancer la Sieste ou la Surveillance mène au live, « Terminer » mène à l'état ;
  - un changement fait par un autre appareil s'annonce par un bandeau, sans changer d'écran.
- **D114 — tablette et PC** :
  - l'app s'adapte au téléphone (en portrait) comme à la tablette (iPad Pro) et au PC, où le live et l'état se tiennent côte à côte et peuvent rester affichés longtemps, écran allumé ;
  - sur tablette ou PC, on peut passer l'activation des notifications et les activer plus tard ;
  - au lot 8, ces appareils s'appairent comme un téléphone ;
  - § 2 et NF-07 des specs à amender.
- **D115 — son du live** :
  - le son démarre seul ;
  - quand le navigateur le refuse (toujours sur iPhone et iPad, souvent sur PC), l'image démarre muette, avec un grand « Toucher pour le son » ;
  - **un seul bouton à trois états**, dans l'ordre : son, coupé pour ce live, **coupé et gardé** ;
  - le dernier état est retenu par l'appareil : à l'ouverture suivante, le live démarre muet, avec l'icône visible ;
  - textes et icônes à revoir au lot 12 ;
  - F-25 à amender : sur iPhone, le son vient après un toucher (à vérifier sur l'iPhone).
- **D116 — coupure du live** :
  - l'écran gardé allumé pendant le live, et la reconnexion automatique ;
  - l'app distingue trois causes, la plus forte d'abord :
    - cet appareil n'a plus de réseau : « vérifie son Wi-Fi » ;
    - le babyphone ne répond plus alors que l'appareil a du réseau : « Le babyphone ne répond pas », avec quoi vérifier des deux côtés ;
    - le babyphone répond mais le live ne vient pas : « Le live est en panne sur le babyphone, nouvel essai… Les alertes continuent » ;
  - nouvel essai aussitôt, puis à intervalles réguliers ;
  - message en moins de 30 s (F-43, avancée au lot 6) ;
  - après **2 minutes** de coupure, avertissement fort ;
  - **sans nouvelles du babyphone pendant 2 minutes, l'appareil qui regarde sonne lui-même** (choix A), même son coupé et gardé ; sur iPhone, il faut un toucher préalable ;
  - la notification d'une panne envoyée par le babyphone lui-même (F-44) reste au lot 10 ;
  - un babyphone éteint ne peut prévenir personne : c'est le trou de F-45, que comblera le veilleur de la V2.
- **D117 — premier lancement** :
  - sur iPhone et iPad, dans Safari sans installation : un guide d'installation. On peut continuer quand même : le live marche, pas les notifications ;
  - ailleurs : un bouton « Installer » quand le navigateur le propose ;
  - puis le nom de l'appareil ;
  - puis les notifications : à quoi elles servent, « Activer » sur un geste, le conseil pour « Ne pas déranger » et « Concentration », et « Envoyer un test » ;
  - « Plus tard » est permis sur tout appareil, avec un rappel discret (F-07 à amender) ;
  - à chaque ouverture, l'app renvoie son abonnement sans rien dire (pour le lot 8 et P45).
- **D118 — écrans** :
  - **Mise en place** en trois étapes :
    - cadrage : le live, Jour / Nuit, « Suivant » ;
    - test du micro : « Fais du bruit pendant 5 s », jauge, réussite ou échec, « Refaire » ;
    - choix du mode : « Lancer la Sieste », avec la durée du compte à rebours modifiable, ou « Lancer la Surveillance ». Un bouton refusé est grisé, avec la raison.

    « Passer » mène au choix du mode.
  - **État** :
    - le mode en grand ;
    - le compte à rebours ;
    - micro, caméra et réseau ;
    - le micro en panne, avec « Refaire le test » ;
    - la caméra en panne, avec « J'ai compris » (F-60), qui la réduit à un petit indicateur ;
    - une grosse alerte « Aucun téléphone ne recevra les alertes » (F-37) ;
    - « Terminer ».
  - **Téléphones** :
    - la liste, avec « reçoit les alertes » ; l'interrupteur est grisé, avec l'explication, pour le dernier destinataire en service ;
    - le badge « ne reçoit plus les alertes » ;
    - « Je prends les alertes » et **« Tous les appareils »**, qui remplace « les deux » de F-33 (à amender) ;
    - un appareil sans notifications ne peut pas prendre les alertes, et l'app l'explique.
  - **Réglages** :
    - sensibilité, pause anti-rafale, durée du compte à rebours, caméra à la demande ;
    - le nom et les notifications de cet appareil ;
    - la version.

    La correction de température attend le lot 10.
- **D119 — notification de test** : elle part à **tous les appareils abonnés**, et seulement elle. Son toucher ouvre `/` au lieu de `/push-test/`.
- **D120 — construction** (approche B, choisie contre A, « léger ») : TanStack Router et TanStack Query, client généré par **hey-api**, à version figée. hey-api est choisi contre Orval, openapi-react-query et Kubb. Dans le code, des liens vers la doc de TanStack.
- **Pas d'Android sous la main** : l'essai sur un vrai Android est reporté au dernier lot, avec l'essai final ; ici, Chrome sur le PC tient lieu de chemin Google.
- **Backlog** : entrée 26, « Faire marcher les notifications sur Brave ».

## Vue d'ensemble

```mermaid
flowchart LR
    subgraph App["App (navigateur ou PWA installée)"]
        UI["Écrans React<br/>TanStack Router"]
        Q["TanStack Query<br/>(cache)"]
        SSE["Suivi du flux SSE"]
        LIVE["Session du live<br/>(RTCPeerConnection)"]
        DIAG["Diagnostic, alarme,<br/>écran allumé"]
        SW["Service worker<br/>(cache, notifications)"]
    end
    subgraph Pi["Pi"]
        WEB["marmotte-web<br/>app construite, API, SSE, relais"]
        G["go2rtc :8555"]
        N["marmotte-notifications"]
    end
    UI <--> Q
    Q -- "client généré (hey-api)" --> WEB
    SSE -- "EventSource /api/state/events" --> WEB
    SSE -- "setQueryData(état)" --> Q
    LIVE -- "offre SDP" --> WEB
    G -- "image et son" --> LIVE
    SSE --> DIAG
    LIVE --> DIAG
    N -- "Web Push (Apple, Google)" --> SW
    SW -- "ouvre /live" --> UI
```

Arborescence proposée du front :

```
frontend/
  openapi.json                 # schéma exporté du back (versionné)
  openapi-ts.config.ts         # configuration de hey-api
  playwright.config.ts
  e2e/                         # parcours Playwright
  public/                      # icônes, apple-touch-icon
  src/
    main.tsx                   # QueryClient, routeur, démarrage du suivi SSE
    sw.ts                      # service worker (injectManifest)
    api/generated/             # sortie de hey-api (versionnée, jamais retouchée)
    api/client.ts              # adresse, délais, lecture des refus
    api/refusals.ts            # code de refus → texte français
    state/                     # flux SSE → cache de Query, silence du flux, décomptes
    live/                      # session WebRTC, nouvel essai, image figée, zoom, son
    connection/                # diagnostic, alarme (Web Audio), écran allumé
    device/                    # identité de l'appareil, installation, notifications
    routes/                    # une route par fichier (TanStack Router)
    components/                # bandeaux, jauge, boutons, mise en page
    styles/                    # variables CSS, styles communs
```

## Ouverture et navigation

### Routes

| Chemin | Écran |
|---|---|
| `/` | État (accueil) |
| `/live` | Live (ouvert par les alertes) |
| `/setup` | Mise en place ; l'étape est un paramètre d'adresse typé (`?step=framing\|mic\|mode`) |
| `/phones` | Téléphones et destinataires |
| `/settings` | Réglages |
| `/welcome` | Premier lancement |

Des chemins en anglais, comme l'API. `/live` existe déjà dans les notifications du lot 3.

### En service

**En service** a le sens du § 2 des specs : la Sieste ou la Surveillance a été lancée et pas encore terminée. Dans l'état, c'est **`service` différent de `none`**, quel que soit `mode`. Cela comprend le compte à rebours, et le démarrage qui reprend une Sieste ou une Surveillance après un redémarrage (`mode` à `starting`, `service` à `sieste`). C'est aussi la règle du back pour le dernier destinataire, et « Terminer » y est accepté. Cette définition sert partout :

- à l'ouverture ;
- aux boutons « Terminer » et « Mise en place » ;
- au retour de `/setup` ;
- à l'interrupteur du dernier destinataire ;
- à l'alarme.

### Règles

1. **Premier lancement** pas terminé (repère local) : `/welcome`, d'où qu'on arrive, sauf `/live` (une alerte doit montrer le bébé d'abord).
2. **Ouverture** : l'app attend le premier état, au plus 8 s.
   - En service : elle va sur `/live` ;
   - sinon, elle reste sur l'état ;
   - sans réponse : elle reste sur l'état, avec le message de coupure.

   **Compte comme une ouverture** : un vrai lancement, et aussi un retour au premier plan après plus de `REOPEN_AFTER_S` (60 s) en arrière-plan. Une app installée reprend souvent là où on l'avait laissée au lieu de se relancer, mais pour le parent, toucher l'icône, c'est ouvrir l'app. Un retour plus rapide (un message lu en passant) laisse l'écran tel quel. Naviguer dans l'app vers `/` ne renvoie jamais au live.
3. **Ouverture sur `/live`** (alerte touchée) : le live, quel que soit le mode.
4. **Actions de l'appareil** :
   - lancer la Sieste ou la Surveillance mène à `/live` ;
   - « Terminer », après confirmation, mène à `/` ;
   - rien d'autre ne change l'écran.
5. **Changement venu d'ailleurs** : le mode change sans que cet appareil l'ait demandé (autre parent, redémarrage, micro en panne). Un bandeau le dit (« Sieste lancée », « Sieste terminée »…), sans changer d'écran.
6. **`/setup` en service** : retour à l'état (rien à mettre en place).

### Disposition

- **Téléphone** : un écran à la fois, avec une barre de navigation en bas (État, Live, Téléphones, Réglages). En paysage, le live prend tout l'écran : le parent tourne son téléphone pour voir plus grand.
- **Grand écran** (tablette, PC : assez large **et** assez haut, ce qui exclut un téléphone en paysage) : l'état et le live côte à côte, sur `/` comme sur `/live`, sous un même en-tête. Les seuils sont laissés au constructeur.
- **Qui tient le live** : une route de mise en page commune à `/` et `/live` (sans chemin propre, au sens de TanStack Router) tient la session du live et le verrou de l'écran.
  - Sur `/live`, le live tourne.
  - Sur `/` en grand écran, il tourne seul quand le babyphone est en service ; sinon, le volet du live affiche « Voir le live », à un toucher (D112).
  - Sur `/` en téléphone, il ne tourne pas.
  - Aller sur `/phones`, `/settings` ou `/setup`, c'est **quitter le live**, qui se ferme (D113). Le cadrage de la mise en place ouvre sa propre session.
  - Passer de `/` à `/live` en grand écran garde la même session ; en téléphone, revenir de `/live` à `/` la ferme.

Esquisses (téléphone) :

```
┌─────────────────────────┐   ┌─────────────────────────┐
│ ● Sieste           🔊   │   │ Sieste dans 25 s        │
│                         │   │ Micro ✓  Caméra ✓  Wi-Fi ✓│
│        [ image ]        │   │                         │
│     (zoom au doigt)     │   │ ⚠ Caméra en panne        │
│                         │   │   Les alertes continuent│
│ ☀ Jour / ☾ Nuit         │   │   [ J'ai compris ]      │
│                         │   │                         │
│                         │   │ [ Voir le live ]        │
│                         │   │ [ Terminer la sieste ]  │
├─────────────────────────┤   ├─────────────────────────┤
│ État  Live  Tél.  Régl. │   │ État  Live  Tél.  Régl. │
└─────────────────────────┘   └─────────────────────────┘
        Live (en service)                État
```

Esquisse (tablette ou PC) :

```
┌──────────────────────────────────────────────────────────┐
│ Marmotte · Sieste                       Tél. · Réglages   │
├───────────────────────────────────┬──────────────────────┤
│                                   │ Sieste               │
│            [ image ]              │ Micro ✓ Caméra ✓     │
│                                   │ Wi-Fi ✓              │
│                          🔊  ☾    │ [ Terminer la sieste ]│
└───────────────────────────────────┴──────────────────────┘
```

## Écrans

### Premier lancement (`/welcome`)

1. **Installation** :
   - iPhone ou iPad dans Safari, sans installation : le guide (Partager → « Sur l'écran d'accueil », option « Ouvrir comme app web »). L'iPad se reconnaît à un « Macintosh » tactile (`maxTouchPoints > 1`) ;
   - un navigateur qui propose l'installation (`beforeinstallprompt`, Chrome) : un bouton « Installer » ;
   - déjà installée (`display-mode: standalone`, ou `navigator.standalone` sur iOS) : étape sautée ;
   - « Continuer sans installer » est toujours là. Sur iPhone, l'app dit alors que les notifications ne marcheront pas.
2. **Nom de l'appareil** : proposé d'après l'appareil (« iPhone », « iPad », « PC »), modifiable, 40 caractères au plus (`Phone.name`).
3. **Notifications** :
   - une phrase sur leur rôle, puis « Activer » ; c'est le geste qui demande l'autorisation, puis abonne l'appareil et envoie l'abonnement ;
   - le conseil pour « Ne pas déranger » et « Concentration » ;
   - « Envoyer un test » ;
   - « Plus tard » ;
   - quand l'autorisation est refusée, ou que le navigateur ne sait pas s'abonner, l'app explique quoi faire, sans bloquer la suite.
4. Fin : la règle d'ouverture s'applique.

Le repère « premier lancement terminé » et le nom sont gardés par l'appareil (`localStorage`). Tant que les notifications ne sont pas actives, un **rappel discret** reste sur l'état : un lien vers les réglages, pas une fenêtre.

### État (`/`)

- **Mode en grand** :
  - « Démarrage… encore 1 min 30 » ;
  - « Mise en place » ;
  - « Sieste dans 25 s » ;
  - « Sieste » ;
  - « Surveillance silencieuse » ;
  - « Maintenance ».

  Les durées viennent du flux (relatives) et sont décomptées par l'app.
- **Indicateurs** : micro, caméra (ok, en panne, en veille, inconnue) et réseau du babyphone.
- **Micro en panne** (F-59) : « Les alertes ne peuvent pas partir », et « Refaire le test », qui ouvre le test du micro (même composant que la mise en place).
- **Caméra en panne** (F-60) : un avertissement et « J'ai compris » (`POST /api/camera/accept-failure`). Une panne acceptée devient un petit indicateur. « En veille » n'est pas une panne (F-31).
- **Aucun destinataire valide** (F-37) : une grosse alerte « Aucun téléphone ne recevra les alertes », avec un lien vers Téléphones. Elle se calcule avec `recipients` : aucun n'a à la fois `receives_alerts` et `subscription_valid`.
- **Actions** selon le mode :
  - « Voir le live » ;
  - « Mise en place » (pas en service) ;
  - « Lancer la Surveillance » (en Sieste ou pendant le compte à rebours, si le babyphone l'accepte) ;
  - « Lancer la Sieste » (en Surveillance, ce qui passe par le compte à rebours) ;
  - « Terminer la sieste » ou « Terminer la surveillance », selon `service`, dès que le babyphone est en service, démarrage compris.

  Un bouton refusé (`sieste_blocked_by`, `silent_blocked_by`) est grisé, avec le texte de son premier motif.
- **Confirmation de « Terminer »** : « Terminer la sieste ? Plus aucune alerte ne partira. »
- Quand le flux se tait, l'état reste affiché, **grisé**, avec l'âge de la dernière nouvelle (« il y a 45 s »), sous le message de coupure.

### Live (`/live`)

- La vidéo remplit la zone ; zoom au doigt (F-29) de 1x à 4x, déplacement de l'image agrandie, double toucher pour revenir à 1x. `touch-action: none` sur la zone, pour que la page ne zoome pas.
- **Jour / Nuit** : un interrupteur (`PATCH /api/preferences` `day_night`). La nuit, `grayscale(1)` d'après `camera.day_night` du flux.
- **Bouton du son** (D115) : 🔊 son → 🔇 coupé pour ce live → 🔕 coupé et gardé → 🔊.
  - « Coupé et gardé » est retenu par l'appareil : le live suivant démarre muet, avec 🔕 visible ;
  - sinon, le live essaie de démarrer avec le son. Si le navigateur refuse (`play()` rejeté avec `NotAllowedError`), il démarre muet, avec un grand « Toucher pour le son » ; ce toucher met le son.
- **Mode et bandeaux** par-dessus l'image : le mode, le compte à rebours, les messages de coupure et « Caméra indisponible, son seul ».
- **Écran gardé allumé** tant que le live est affiché.
- En portrait sur téléphone, le live prend l'écran ; le mode reste visible en haut.

### Mise en place (`/setup`)

1. **Cadrage** : le live (même composant), Jour / Nuit, « Suivant », « Passer ».
2. **Test du micro** : « Fais du bruit pendant 5 s (parle, tape dans tes mains) », puis « Lancer le test » (`POST /api/mic-test`).
   - Pendant le test, une jauge suit `mic.level_db` et un décompte `mic_test.remaining_s` ;
   - à la fin, ✓ « Le micro t'a entendu » ou ✗ « Le micro n'a rien entendu » ;
   - « Refaire » et « Suivant » ;
   - `detection_starting` (503) : « Le micro démarre, encore quelques secondes », puis un nouvel essai seul ;
   - `detection_unavailable` : l'explication, et « Suivant » reste possible ;
   - `test_running` : l'app suit le test en cours.
3. **Choix du mode** :
   - « Lancer la Sieste », avec la durée du compte à rebours (préremplie par le réglage `countdown_s`, de 5 à 300 s, modifiable ici : `POST /api/modes/sieste` avec `countdown_s`) ;
   - « Lancer la Surveillance » (`POST /api/modes/silent`) ;
   - chaque bouton est grisé avec la raison quand le babyphone le refuse. `no_recipient` renvoie vers Téléphones, `mic_not_ok` vers le test du micro ;
   - succès : `/live`.

« Passer » mène à l'étape 3.

### Téléphones (`/phones`)

- La liste vient de `recipients` dans le flux : le nom, « cet appareil » pour le sien, l'interrupteur « Reçoit les alertes » (`PATCH /api/phones/{id}`).
- **Dernier destinataire en service** : l'interrupteur est grisé, avec l'explication (F-32). L'app le calcule d'après l'état, et traduit aussi le refus `last_recipient`.
- **Abonnement invalide** (`subscription_valid` faux) : le badge « Ne reçoit plus les alertes » et « Ouvre Marmotte sur cet appareil pour les réactiver » (F-37).
- **« Je prends les alertes »** (F-33) : `POST /api/phones/{id}/take-alerts` avec l'identifiant de cet appareil.
- **« Tous les appareils »** : `receives_alerts` à vrai pour chaque appareil dont l'abonnement est valide (un `PATCH` par appareil).
- **Cet appareil sans notifications** (pas encore d'identifiant) : « Active les notifications de cet appareil pour recevoir les alertes », avec un lien vers les réglages. « Je prends les alertes » est alors grisé.

### Réglages (`/settings`)

- **Babyphone** (`GET` et `PATCH /api/preferences`) :
  - sensibilité (basse, moyenne, haute) ;
  - pause anti-rafale (30 à 600 s) ;
  - durée du compte à rebours (5 à 300 s) ;
  - caméra à la demande.
- **Cet appareil** :
  - son nom : un changement renvoie l'abonnement avec le nouveau nom, et le back met le nom à jour ;
  - ses notifications : activer, état, « Envoyer un test ».
- **Version** : `version` du flux.

## Connexion au babyphone : diagnostic, reconnexion, alarme

### Ce que l'app observe

- **Le réseau de l'appareil** : `navigator.onLine` et ses événements `online` et `offline`. Faux veut dire sûrement hors réseau ; vrai ne prouve rien.
- **Le flux SSE** : l'heure du dernier message reçu. Le babyphone en envoie un au moins toutes les 15 s. **Rien depuis `SSE_SILENCE_S` (20 s)** veut dire que le babyphone ne répond pas. L'app ferme alors son `EventSource` et en ouvre un neuf : un `EventSource` ne voit pas seul une connexion morte sans fermeture (Pi débranché), et il se reconnecte seul après une fermeture.
- **Le live** : l'état de la `RTCPeerConnection` et la progression de la réception. Les images décodées (`framesDecoded` de `getStats`, ou `requestVideoFrameCallback`), et les octets de son reçus en son seul. **Rien de neuf depuis `FROZEN_S` (3 s)** veut dire que l'image est figée.

### Diagnostic (une seule cause affichée, la première qui s'applique)

| Cause | Condition | Message (provisoire, textes au lot 12) |
|---|---|---|
| Cet appareil | `navigator.onLine` faux | « Cet appareil n'a plus de réseau. Vérifie son Wi-Fi. » |
| Le babyphone | flux silencieux depuis 20 s, ou jamais joint depuis l'ouverture | « Le babyphone ne répond pas. Es-tu sur le même Wi-Fi que lui ? Est-il branché ? » (F-30 et F-43 : l'app ne sait pas distinguer un appareil sur un autre réseau d'un babyphone éteint) |
| Le live | flux vivant, live qui ne vient pas ou se fige | « Le live est en panne sur le babyphone, nouvel essai… Les alertes continuent. » ; image figée : « Image figée, reconnexion… » |

### Reconnexion

- **Live** : un nouvel essai aussitôt, puis toutes les `LIVE_RETRY_S` (5 s) tant que la page du live est affichée et visible. Chaque essai est une `RTCPeerConnection` neuve et une offre neuve, jamais une offre reprise.
- **Flux** : `EventSource` se reconnecte seul après une fermeture ; la surveillance du silence le recrée après 20 s sans message.
- **Retour du flux** : le message de coupure disparaît, et un live coupé repart aussitôt.

### Coupure durable et alarme

- **Après `DURABLE_CUT_S` (2 min)** de coupure du live, avec un flux vivant : un avertissement fort, « Le live ne revient pas. Les alertes continuent. », sans son.
- **Alarme** (D116, choix A). Elle sonne quand **le babyphone n'a rien envoyé depuis 2 min**, quelle que soit la cause (cet appareil hors réseau compris), aux conditions suivantes :
  - le babyphone a été joint depuis l'ouverture ;
  - il était **en service** à la dernière nouvelle, mais pas en Maintenance (une mise à jour qui redémarre le Pi n'est pas une panne). En Surveillance, l'alarme est encore plus utile : aucune alerte ne part, et le live est la seule surveillance ;
  - l'app est visible.

  L'alarme fait trois choses :
  - un son répété (Web Audio), même en « coupé et gardé » ;
  - une vibration là où elle existe ;
  - un grand message.

  « Arrêter l'alarme » la fait taire jusqu'au retour du babyphone. Elle se réarme ensuite.
- **Déverrouillage du son** : le premier toucher dans l'app crée ou relance le contexte audio. Sans aucun toucher depuis l'ouverture (iPhone), l'alarme ne peut être que visuelle : l'app le dit sous le message. Sur iOS, `navigator.audioSession.type = "playback"` (là où il existe) laisse sonner l'alarme malgré le bouton silencieux. À vérifier sur l'iPhone.
- **App en arrière-plan ou écran verrouillé** : rien ne tourne, donc ni message ni alarme. C'est le trou de F-45, que comblera la V2.
- **Le temps caché ne compte pas.** Au retour au premier plan, l'app relance le flux s'il est mort (iOS le coupe souvent) et le live si on est dessus. Elle repart de zéro pour compter le silence et la coupure : « Reconnexion… » jusqu'au premier message, « Le babyphone ne répond pas » 20 s après le retour, l'alarme 2 min après le retour. Sinon, un parent qui déverrouille son téléphone après une longue absence déclencherait une fausse alarme, la nuit, avant même que le flux ait pu revenir.

### Écran gardé allumé et arrière-plan

- `navigator.wakeLock.request("screen")` pendant que le live est affiché. Le verrou est redemandé au retour au premier plan (le navigateur le relâche quand la page est cachée) et relâché en quittant le live. Sans l'API, rien.
- **App cachée** (`visibilitychange`) : le live est fermé, et rouvert au retour si on est toujours sur le live. Le flux SSE reste ouvert tant que le navigateur le laisse vivre.
- Une tablette ou un PC laissés ouverts sur le live gardent la caméra allumée, même en caméra à la demande : c'est voulu (D114), l'écran est visible.

## Le live côté client

Un module sans React (`live/`), qui suit les règles du lot 5 :

1. `new RTCPeerConnection({ iceServers: [] })`, deux transceivers en réception seule (vidéo, son), offre, collecte ICE plafonnée à 2 s.
2. `POST /api/live/offer` `{sdp}`, délai de 25 s (le relais attend go2rtc jusqu'à 20 s).
3. Lire `video` **avant** `setRemoteDescription`.
4. `video: false` au premier essai : fermer la connexion, attendre `NO_VIDEO_RETRY_DELAY_MS` (1,5 s), nouvelle connexion et nouvelle offre, **une seule fois**.
5. Second `video: false` : « Caméra indisponible, son seul », et ne brancher que les pistes son à l'élément vidéo (sinon Safari reste muet).
6. Son seul, puis la caméra repasse `ok` dans le flux : le live est rouvert pour retrouver l'image.
7. Erreurs : `live_unavailable` (503), réseau, délai dépassé. Elles relèvent du diagnostic et du rythme de reconnexion.
8. Fermeture : `close()` de la connexion et arrêt des pistes, en quittant le live, en cachant l'app, ou avant chaque nouvel essai.

La session expose un état simple (`connecting`, `playing`, `audio-only`, `frozen`, `retrying`, `failed`) que l'écran affiche. Le zoom et le bouton du son sont des composants à part.

## Données : client généré, flux SSE, TanStack Query

- **Client** : hey-api génère dans `src/api/generated/` les types, les fonctions d'appel (client fetch), et, par son greffon TanStack Query, `getStateOptions()`, `getStateQueryKey()`, `postSiesteMutation()`… Les noms viennent du back (voir « Côté back »).
- **Configuration du client** (`api/client.ts`) :
  - adresse relative (même origine) ;
  - délai de 8 s par appel (`AbortSignal.timeout`) : en 4G, une adresse du réseau local peut ne jamais répondre ;
  - un refus 409 ou 503 devient une erreur typée qui porte `code`.
- **Textes des refus** (`api/refusals.ts`) : un `switch` exhaustif sur le type `RefusalCode` généré. Un code ajouté au back casse la compilation du front, au lieu d'afficher un texte vide.
- **État** : le suivi du flux SSE écrit chaque message dans le cache avec `queryClient.setQueryData(getStateQueryKey(), état)`. Les écrans le lisent par `useQuery({ ...getStateOptions(), staleTime: Infinity })`. Le premier chargement (`GET /api/state`) sert à l'ouverture, avant le premier message du flux.
- **Le reste** :
  - réglages : `GET /api/preferences`, invalidé après un `PATCH` ;
  - clé VAPID : lue une fois et gardée ;
  - téléphones : lus dans l'état ; `GET /api/phones` n'est pas nécessaire.
- **Actions** (`useMutation`) : modes, test du micro, panne acceptée, destinataires, réglages, notification de test. Le résultat arrive par le flux : pas de mise à jour optimiste de l'état.
- **Décomptes** : l'heure de réception de chaque état est gardée. Les durées affichées sont la valeur reçue moins le temps écoulé depuis, sans jamais passer sous zéro.
- **Identité de l'appareil** (`device/`), gardée par l'appareil : `phone_id`, rendu par l'enregistrement de l'abonnement ; le nom ; le repère du premier lancement ; le son coupé et gardé. Avant le lot 8, c'est ce `phone_id` qui dit « cet appareil ».
- Outils de débogage de TanStack (Router, Query) en développement seulement.

## Notifications et service worker

- **Service worker** (`src/sw.ts`, mode `injectManifest` de vite-plugin-pwa) :
  - mise en cache de l'app construite (Workbox `precacheAndRoute`) ;
  - navigation vers `index.html` pour les routes de l'app, sauf `/api/`, `/push-test/`, `/live-test/` et `/admin/` ;
  - rien d'autre en cache : ni l'API, ni le flux.
- **`push`** (Chrome ; iOS ne le lance pas) : le message est au format déclaratif, `{"web_push": 8030, "notification": {title, body, lang, navigate, tag}}`. Le service worker l'affiche avec `showNotification(title, {body, lang, tag, data: {navigate}})`.
- **`notificationclick`** : une fenêtre de l'app déjà ouverte est mise devant et envoyée sur `navigate` ; sinon, une fenêtre est ouverte sur `navigate`.
- **Abonnement** :
  - `pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })` avec la clé de `GET /api/notifications/vapid-key` ;
  - puis `POST /api/notifications/subscriptions` (`name`, `endpoint`, `keys`), qui rend `phone_id` ;
  - à **chaque ouverture**, si l'autorisation est donnée, l'abonnement courant est relu (ou recréé) et renvoyé sans rien dire ;
  - un abonnement refusé par le back (422, par exemple l'adresse de Windows pour Edge) : « Ce navigateur ne peut pas recevoir les notifications de Marmotte ; utilise Chrome, Firefox ou Safari ».
- **Mise à jour de l'app** :
  - la nouvelle version du service worker attend : elle s'installe à l'ouverture suivante (au sens de « Règles » : un lancement, ou un retour après plus de 60 s), avant la règle d'ouverture, jamais en plein live ;
  - pendant ce temps, l'état affiche un discret « Nouvelle version : toucher pour recharger » ;
  - pas de rechargement automatique.
- **Manifeste** :
  - nom « Marmotte » ;
  - `display: standalone`, `start_url: /`, `scope: /`, `lang: fr` ;
  - icônes provisoires : 192 et 512 px, une version « maskable », et `apple-touch-icon` ;
  - le design viendra au lot 12.
- La page `/push-test/` du lot 3 reste un outil de diagnostic. Son service worker a la portée `/push-test/` ; un appareil qui l'utilise en plus de l'app a deux abonnements, donc deux entrées dans Téléphones. C'est à documenter.

## Côté back

| Changement | Détail |
|---|---|
| Noms des routes dans le schéma | Une classe `NinjaAPI` dont `get_openapi_operation_id` rend le nom de la fonction de vue (`get_state`, `post_sieste`, `patch_phone`…) au lieu de `marmotte_status_views_state_get_state`. Un test vérifie que chaque nom est unique ; les 17 noms actuels le sont |
| Export du schéma | Commande `manage.py export_api_schema` (dans `marmotte/base/`), qui écrit le schéma trié et indenté dans `frontend/openapi.json`. La commande de django-ninja demanderait `ninja` dans `INSTALLED_APPS`, ce qui change la façon dont `/api/docs` est servie |
| Service de l'app | Nouveau module `marmotte/webapp/`. Une vue sert les fichiers de `MARMOTTE_FRONTEND_DIR` (par défaut `frontend/dist` du dépôt) : `/assets/*` avec un cache d'un an (noms à empreinte), `sw.js`, `index.html` et le manifeste sans cache. Toute autre adresse hors de `/api/`, `/push-test/`, `/live-test/` et `/admin/` rend `index.html` (routes de l'app). Front pas construit : une page 503 qui dit de lancer `npm run build`. Pas de nouvelle dépendance : WhiteNoise, intergiciel synchrone, se placerait devant le flux SSE |
| Notification de test | `navigate_path` devient `/`, et elle part à **tous les appareils dont l'abonnement est valide**, destinataires ou non (`enqueue(..., to=…)`) |
| Réglage | `MARMOTTE_FRONTEND_DIR` (facultatif), dans `.env.example` et `CLAUDE.md` |

Tests du back : noms uniques et stables, export (contenu égal au schéma servi), vue de l'app :

- un fichier existant ;
- une route de l'app, qui rend `index.html` ;
- `/api/…`, jamais masquée ;
- la remontée de dossier (`../`) refusée ;
- les en-têtes de cache ;
- la page 503 sans front construit.

Le test des notifications vérifie les nouveaux destinataires et le chemin.

## Outils, CI et déploiement

- **Scripts du front** :
  - `npm run api:generate` : hey-api, à partir de `openapi.json` ;
  - `npm run e2e` : Playwright.
- **Recette `just api`** : export du schéma puis génération du client. Le fichier `routeTree.gen.ts` de TanStack Router est produit par son extension Vite ; il est versionné pour que `tsc -b` marche dans la CI.
- **Code généré** (`src/api/generated/`, `routeTree.gen.ts`) : versionné, exclu d'ESLint, et de Prettier s'il n'est pas déjà formaté.
- **CI** :
  - job du back : exporter le schéma et échouer s'il diffère de `frontend/openapi.json` (`git diff --exit-code`) ;
  - job du front : régénérer le client et échouer s'il diffère, puis lint, types, format, Vitest et construction (comme aujourd'hui), puis les parcours Playwright sur l'app construite. Les navigateurs sont gardés en cache.
- **Développement sur le PC** :
  - `npm run dev`, dont le proxy de Vite envoie `/api` vers `just web` (port 8000) ;
  - le service worker n'est pas actif en développement ;
  - pour l'essayer : `npm run build`, puis `just web` sert `frontend/dist` sur `http://localhost:8000`.
- **`just deploy`** : `npm ci` et `npm run build` sur le PC, puis envoi de `frontend/dist/` dans `~/marmotte/frontend/dist/` sur le Pi, avec le back. Le Pi n'a pas besoin de Node.

## Tests automatiques

- **Vitest, modules sans React** (horloge simulée, faux `EventSource`, fausse `RTCPeerConnection`, faux `navigator`) :
  - **live** : vidéo au premier essai ; `video: false` puis vidéo ; deux `video: false`, où seules les pistes son sont branchées ; jamais deux fois la même offre ; `live_unavailable` puis nouvel essai à 5 s ; image figée, nouvelle connexion ; fermeture en quittant ou en cachant l'app ; réouverture quand la caméra revient ;
  - **flux** : chaque message écrit dans le cache ; 20 s de silence, puis « ne répond pas » et un `EventSource` neuf ; décomptes ;
  - **diagnostic** : la table des causes et leur ordre ;
  - **alarme** : jamais sans contact préalable, hors service ou en Maintenance ; à 2 min ; « Arrêter », puis réarmement au retour ; sonne même en « coupé et gardé » ; le temps caché ne compte pas (caché 10 min puis visible : rien avant 2 min) ;
  - **ouverture** : retour au premier plan après plus de 60 s, nouvelle ouverture ; avant, écran inchangé ;
  - **en service** : `service` différent de `none`, démarrage qui reprend une Sieste compris ;
  - **identité** : renvoi de l'abonnement à l'ouverture, nom changé ;
  - **refus** : un texte pour chaque code.
- **Vitest et Testing Library, écrans** (API simulée) :
  - règle d'ouverture : en service, pas en service, sans réponse, `/live` direct ;
  - boutons grisés et leurs raisons ;
  - confirmation de « Terminer » ;
  - bandeau sur un changement venu d'ailleurs ;
  - étapes de la mise en place ;
  - dernier destinataire ;
  - « Tous les appareils » ;
  - bouton du son à trois états, et son état gardé.
- **Playwright** (app construite, API simulée par interception des requêtes, horloge de Playwright), sur trois profils : iPhone (WebKit), iPad en paysage (WebKit), PC (Chromium). Parcours :
  - premier lancement jusqu'à l'état ;
  - mise en place jusqu'à la Sieste, puis le live ;
  - ouverture en service, sur le live ;
  - hors réseau (`setOffline`), puis le message ;
  - flux silencieux, message en moins de 30 s ;
  - disposition côte à côte sur iPad.

  Le vrai live et les vraies notifications se vérifient sur les appareils.
- Aucun test n'attend vraiment 3, 20 ou 120 s.

## Livrable sur le vrai matériel

Procédure dans un runbook (`docs/runbooks/tester-l-app.md`), résultats dans `docs/plans/resultats-tests-prealables.md` (section « Lot 6 ») :

1. `just deploy`, puis l'app ouverte en HTTPS sur le port 8443 du Pi de dev.
2. **iPhone** :
   - installation depuis Safari ;
   - premier lancement : nom et notifications ;
   - la notification de test arrive et ouvre l'app sur l'état.
3. **Mise en place** jusqu'à la Sieste, compte à rebours compris ; l'app passe sur le live.
4. **Livrable** :
   - iPhone verrouillé, un pleur joué devant le micro (ou la détection lancée avec `--wav`) ;
   - l'alerte arrive ; la toucher ouvre l'app sur le live, avec l'image ;
   - noter si le son vient seul ou après un toucher (F-25).
5. **iPad Pro** :
   - disposition côte à côte ;
   - l'écran reste allumé 10 min sur le live ;
   - zoom au doigt.
6. **PC (Chrome)** : la notification est affichée par le service worker et son clic ouvre `/live`.
7. **Coupures** :
   - Wi-Fi de l'appareil coupé : « Cet appareil n'a plus de réseau » ;
   - câble réseau du Pi débranché : « Le babyphone ne répond pas » en moins de 30 s, puis l'alarme à 2 min ;
   - go2rtc arrêté : « Le live est en panne sur le babyphone » ;
   - chaque retour : la reconnexion se fait seule.
8. **Hors réseau** : l'iPhone en 4G ouvre l'app, qui affiche le message, sans écran noir. Une alerte arrive quand même.
9. **Son** : les trois états du bouton ; « coupé et gardé » retenu à la réouverture ; alarme avec le bouton silencieux de l'iPhone activé.
10. **Niveau du son du live** face au lot 0, prévu au lot 6 par `docs/plans/resultats-tests-prealables.md`. Il se mesure avec `volumedetect`, comme l'étape 10 de `docs/runbooks/tester-le-live-sur-le-pi.md`, qui ne l'avait pas lancé. Le live sur un vrai Android de la même ligne passe au dernier lot (mention datée).

## Documentation à mettre à jour

- `docs/features/app.md` (nouvelle, skill `write-doc`) : écrans, règles d'ouverture, flux, live, diagnostic, alarme, service worker, outils, tests.
- `docs/runbooks/tester-l-app.md` (nouveau).
- `docs/features/notifications.md` : la notification de test et ses destinataires, `/live` qui existe désormais, les deux abonnements possibles avec `/push-test/`.
- `docs/features/live.md` : l'app applique les règles du client ; renvoi vers `docs/features/app.md`.
- `docs/fonctionnel/specs-fonctionnelles.md`, avec des mentions datées :
  - § 2 et NF-07 : tablette (iPad Pro) et PC ;
  - F-07 : « Plus tard » ;
  - F-25 : le son après un toucher sur iPhone ;
  - F-30 et F-43 : la coupure au lot 6, son message et l'alarme ;
  - F-33 : « Tous les appareils ».
- `docs/technique/choix-techniques-et-architecture.md`, § 9.2 et § 13 (mentions datées) : pile du front, service de l'app par Django, tablette et PC.
- `docs/plans/2026-11-19-plan-directeur-v1.md` : § 3 (plan du lot 6), § 4 (F-43 au lot 6 aussi), essai Android au dernier lot.
- `CLAUDE.md` :
  - commandes : `just api`, `npm run api:generate`, `npm run e2e` ;
  - organisation du front ;
  - liens vers la doc dans les commentaires ;
  - `MARMOTTE_FRONTEND_DIR`.
- `frontend/README.md`, `backend/.env.example`.

## Laissé au constructeur

- Le découpage exact en fichiers et composants, selon l'arborescence ci-dessus.
- Le routage par fichiers (extension Vite de TanStack Router, recommandée par sa doc) ou par code.
- La façon de simuler l'API dans Vitest : MSW, ou un `fetch` injecté dans le client généré.
- Le seuil de largeur de la disposition côte à côte, la barre de navigation, les styles provisoires (CSS simple avec des variables, que le lot 12 remplacera).
- Le zoom au doigt : écrit à la main (événements de pointeur et `transform`) ou avec une petite bibliothèque sous licence MIT.
- Le son de l'alarme et son rythme, la mesure d'une image figée (`getStats` ou `requestVideoFrameCallback`).
- Les valeurs `SSE_SILENCE_S` (20 s), `FROZEN_S` (3 s), `LIVE_RETRY_S` (5 s), `DURABLE_CUT_S` (120 s), `REOPEN_AFTER_S` (60 s), délais des appels (8 s, et 25 s pour l'offre), à ajuster au livrable.
- Les icônes provisoires du manifeste.
- La configuration exacte de hey-api 0.99 (greffons, client fetch embarqué) et de vite-plugin-pwa 2.0 (`injectManifest`, `devOptions`).

## Choix faits à la conception, à relire

Ces points n'ont pas été tranchés par l'auteur. Ils sont proposés ici :

- **en service** = `service` différent de `none` (§ 2 des specs), démarrage qui reprend une Sieste compris, pour l'ouverture, les boutons et l'alarme ;
- l'**alarme** de 2 min ne sonne que si le babyphone a été joint depuis l'ouverture et qu'il était en service, Surveillance comprise, Maintenance exclue ; elle sonne aussi quand c'est cet appareil qui a perdu le réseau ; le temps passé en arrière-plan ne compte pas ;
- **app cachée** : le live se ferme, et se rouvre au retour ;
- **ouverture** : un lancement, ou un retour au premier plan après plus de 60 s ; naviguer vers `/` ne renvoie pas au live ;
- **grand écran** : l'état et le live côte à côte sur `/` et `/live`. Le live y tourne seul en service ; hors service, « Voir le live », à un toucher. Il se ferme sur les autres écrans. Un téléphone en paysage montre le live en plein écran, pas côte à côte ;
- `/welcome` n'intercepte pas `/live` ;
- la **notification de test** part à tous les appareils abonnés, y compris ceux qui ne reçoivent pas les alertes (lecture de « tous les abonnés ») ;
- « **Tous les appareils** » met à vrai chaque appareil dont l'abonnement est valide, sans nouvelle route ;
- une **nouvelle version** de l'app s'installe à l'ouverture suivante, avec un bandeau, jamais en plein live ;
- **chemins** de l'app en anglais (`/setup`, `/phones`, `/settings`, `/welcome`) ;
- l'app est servie par des **vues Django** (pas de WhiteNoise), et le schéma est exporté par notre **propre commande** ;
- le schéma et le **code généré** sont versionnés, et la CI vérifie qu'ils sont à jour ;
- **Playwright** sur trois profils (iPhone, iPad, PC), avec une API simulée.

## Reports et risques connus

- **Son automatique sur iPhone après une alerte** : un toucher de notification ne compte sans doute pas comme un geste pour le son. On s'attend à « Toucher pour le son ». F-25 est à amender d'après l'essai.
- **Alarme sur iPhone** : Web Audio et le bouton silencieux, `audioSession`, le verrou d'écran dans une app installée. À vérifier au livrable. Repli : une alarme seulement visuelle sur iPhone, documentée.
- **`navigator.onLine` sur iOS** : il peut rester vrai sur un Wi-Fi sans issue. Le diagnostic retombe alors sur « Le babyphone ne répond pas », qui reste juste.
- **Edge et Brave** : l'adresse d'abonnement d'Edge (Windows) est refusée par le back (seuls Apple, Google et Mozilla sont acceptés) ; Brave demande une option (backlog, entrée 26).
- **Deux abonnements** sur un appareil qui utilise aussi `/push-test/` : deux entrées dans Téléphones. Sans gravité ; les données d'avant le lot 8 sont jetables.
- **API sans protection jusqu'au lot 8** : toute personne sur le réseau local peut ouvrir l'app et agir (backlog, entrée 13).
- **hey-api en 0.x** : la version est figée, et chaque proposition de Dependabot passe par la CI ; une montée peut demander de retoucher `openapi-ts.config.ts`.
- **Android réel** non essayé avant le dernier lot : Chrome sur le PC tient lieu de chemin Google.
