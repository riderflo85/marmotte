# Lot 8 : appairage et sécurité — design

> *Amendé le 2026-12-24 (lot 8), relecture finale* : un appareil remplacé est prévenu lui aussi (« Cet appareil a été retiré du nid », seul message à l'entrée sur invitation ; au retour du super admin, il reçoit aussi « Le super admin a appairé un nouvel appareil ») ; et, en service, seul un destinataire **joignable** (abonnement valide) compte pour la règle du dernier destinataire (retrait, interrupteur, « Je prends les alertes »). Cela remplace ce que le texte ci-dessous dit d'autre.

> **Statut** : du 2026-12-23, relu (questions d'un constructeur réglées), validé par l'auteur le 2026-12-23. Plan d'exécution : `docs/plans/2026-12-23-lot-8-appairage.md`. Issue : #10. Exigences : F-05, F-06, F-08 à F-10, F-27, F-47, et le critère de F-37 laissé ouvert (P45).

## Intention

Que **seuls les appareils de la famille** puissent utiliser le babyphone, même quand un inconnu est sur le même Wi-Fi (chez des amis, dans une salle). Aujourd'hui, aucune route de l'API ne vérifie qui appelle : toute personne du réseau peut ouvrir le live, couper les alertes ou s'abonner.

Les appareils se regroupent dans un **nid**. Un nouvel appareil n'y entre qu'avec un code de sécurité que l'app n'affiche jamais : tenir un téléphone déverrouillé ne suffit pas pour inviter le sien. Il n'y a ni compte, ni identifiant, ni mot de passe à saisir au quotidien.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - le **nid** (un nom, un code de sécurité), des **personnes** avec un rôle, et leurs **appareils** (6 au plus en tout) ;
  - une **clé par appareil**, qui protège l'API, le flux d'état et le relais du live ;
  - la création du nid avec le **code de l'étiquette**, puis l'entrée des autres appareils sur **invitation** ;
  - le **retrait** d'un appareil, qui coupe aussi ce qu'il avait d'ouvert ;
  - la **limite des essais** de code ;
  - le **bouton de réinitialisation** ;
  - l'avertissement quand un destinataire **ne donne plus signe de vie** (P45, entrée 17 du backlog).
- **Non-objectifs** :
  - l'admin Django, les journaux, les statistiques, la YubiKey, Face ID et l'empreinte : **un lot à part** (« Administration »), voir la fin du document ;
  - l'outil qui prépare la carte SD et imprime l'étiquette (F-01) : lot 11 ; ici, une commande provisoire crée le code ;
  - l'appairage par le réseau de configuration : lot 9 ;
  - plusieurs nids sur un babyphone ;
  - le style définitif des écrans et des textes : lot 12.
- **Anti-objectifs** :
  - une protection qui **bloque un parent** à cause d'un inconnu ;
  - une protection dont dépendent les **alertes** : la détection et les notifications ne passent pas par l'authentification ;
  - une **route oubliée** qui resterait ouverte ;
  - un babyphone « en service » sans personne à prévenir, après une réinitialisation ;
  - un secret en clair dans la base, dans un journal ou dans le dépôt.

## Contraintes

- Sur iPhone, l'app installée a un stockage **séparé de Safari** : l'appairage se fait **dans l'app installée**. Le QR code ne peut donc pas transmettre le code d'invitation.
- Safari efface après 7 jours ce qu'écrit le JavaScript, pas un cookie `HttpOnly` posé par le serveur (D67). Chrome limite un cookie à 400 jours.
- `EventSource` ne donne pas le statut d'un refus : l'app doit relire l'état par une requête ordinaire pour savoir qu'elle n'est plus appairée.
- L'image et le son vont **directement** de go2rtc au téléphone : refuser les requêtes d'un appareil retiré ne coupe pas un live déjà ouvert.
- `Delivery` et `PushSubscription` sont supprimés **en cascade** avec `Phone` : supprimer la ligne tout de suite supprimerait aussi la dernière notification.
- nginx n'accepte que `GET`, `HEAD`, `POST` et `PATCH` : le retrait est un `POST`.
- Seul le web écrit le mode, les réglages et les destinataires.

## Approches

### Reconnaître un appareil

| | Pour | Contre |
|---|---|---|
| **Clé sur `Phone`, authentification django-ninja sur toute l'API (retenu)** | Fermé par défaut : une route oubliée est refusée ; peu de code ; seule l'empreinte de la clé est gardée | Le cookie, son renouvellement et le contrôle de l'origine sont à notre charge |
| Sessions et `User` de Django | Cookie et CSRF fournis | Tables et middlewares en plus ; `User` et `Phone` à garder en accord ; clé de session en clair dans la base, contraire à D67 |
| nginx vérifie chaque requête (`auth_request`) | Une seule barrière | Absent du PC de développement ; chaque vue doit quand même savoir qui appelle |

### Surveiller le bouton

| | Pour | Contre |
|---|---|---|
| **Une tâche de `marmotte-web` (retenu)** | Même forme que `CameraWatcher` ; le web est le seul à écrire le mode | Ne répond pas si le web est arrêté, mais l'appairage non plus |
| Un service séparé | Suit la préférence D82 | Un service de plus, qui devrait demander au web d'agir |

## Décisions de l'auteur (2026-12-23)

À consigner dans le journal des décisions quand l'auteur le voudra :

1. **Bouton en service** : il **termine** la Sieste, la Surveillance ou le compte à rebours, prévient les anciens appareils, puis efface tout (contre « la Sieste continue » et « refusé en service »).
2. **Signe de vie** (P45) : contrôle **au lancement d'une Sieste**, après **7 jours** sans ouverture, une seule notification par absence.
3. **Clé sur `Phone`**, bouton dans `marmotte-web`.
4. **Le nid** : un nom et un code de sécurité, créés par le super admin et demandés à chaque nouvel appareil. Le nom sert à rattacher l'appareil au bon nid, ce n'est pas un secret. Une personne peut avoir plusieurs appareils. Pas de compte avec mot de passe.
5. **Invitation** : tout membre peut inviter, le code de sécurité étant exigé sur le nouvel appareil.
6. **Retrait** : chacun retire ses appareils ; pour celui d'un autre, un membre donne le code de sécurité ; le super admin n'en a pas besoin.
7. **Un lot à part** pour l'administration et la confirmation par YubiKey, Face ID, empreinte ou code de secours.
8. **Retour du super admin** : s'il perd son seul appareil ou son appairage, il revient avec le **code de l'étiquette et le code de sécurité**, sans effacer le nid (contre « le bouton seulement »). C'est une exception à F-05. Sans le code de sécurité, il reste le bouton.

L'entrée 13 du backlog demande qu'un téléphone ne change que ses propres alertes : **F-34 l'emporte** (n'importe quel appareil appairé règle les alertes des autres), et l'entrée est à corriger.

## Vue d'ensemble

```mermaid
flowchart LR
    NEW["Nouvel appareil"]
    DEV["Appareil appairé"]
    BTN["Bouton caché"]
    subgraph Pi
        AUTH{"Clé d'appareil<br/>valide ?"}
        PAIR["Appairage<br/>essais limités"]
        API["API, flux d'état,<br/>relais du live"]
        DB[("Nid, personnes,<br/>appareils")]
        WATCH["Tâche du bouton"]
    end
    NEW -- "nom, code de sécurité,<br/>invitation" --> PAIR
    PAIR -- "crée l'appareil" --> DB
    PAIR -- "cookie" --> NEW
    DEV -- "cookie" --> AUTH
    AUTH -- "oui" --> API
    AUTH -- "non : 401" --> DEV
    AUTH -. "empreinte" .- DB
    BTN --> WATCH -- "efface" --> DB
```

## Les données

Un module `marmotte/nest/` porte le nid, les personnes, les invitations et l'appairage. `Phone` reste dans `marmotte/phones/` et garde son nom dans le code ; l'interface dit « appareil ».

| Table | Champs |
|---|---|
| `nest.Nest` | une seule ligne : nom, empreinte du code de sécurité, date de création |
| `nest.Person` | prénom ou surnom, `is_admin` (une seule personne à vrai) |
| `nest.Invitation` | empreinte du code, fin de validité, appareil qui invite, personne visée **ou** nom de la nouvelle personne |
| `phones.Phone` (ajouts) | personne, empreinte de la clé, `last_seen_at`, `absence_notified_at`, `revoked_at` |

- **Appareil actif** : `revoked_at` est vide. Toutes les lectures (liste, destinataires, copie du dernier recours de la détection, limite de 6, authentification) ne voient que les appareils actifs. Un gestionnaire (« manager ») unique porte cette règle, pour ne pas l'oublier.
- **Une personne disparaît** avec son dernier appareil. Cela n'arrive jamais au super admin, dont le dernier appareil ne se retire pas.
- **Migration** : les appareils et abonnements d'avant le lot 8 sont **supprimés**, comme annoncé depuis le lot 3 (données jetables). Chaque appareil est à appairer une fois après la mise à jour. La migration remet aussi le babyphone hors service, puisqu'il n'a plus de destinataire.

### Les secrets

| Secret | Forme | Gardé |
|---|---|---|
| Clé d'appareil | 32 octets aléatoires | SHA-256 (la clé est assez longue pour ne pas demander de hachage lent) |
| Code de sécurité | choisi, 8 caractères au moins | hachage des mots de passe de Django |
| Code d'invitation | 6 caractères, 5 minutes, usage unique | SHA-256 |
| Code de l'étiquette | 10 caractères, permanent | hachage des mots de passe de Django, dans un fichier de `DATA_DIR` |

Les codes tirés au sort utilisent 31 signes, sans `0`, `O`, `1`, `I` ni `L`. À la saisie, les espaces, les tirets et la casse sont ignorés. Le code de sécurité est pris tel quel. Le nom du nid se compare sans la casse, les accents ni les espaces autour.

Le code de l'étiquette est dans un **fichier**, pas en base : il survit à la réinitialisation, et l'outil du lot 11 pourra l'écrire avant le premier démarrage. En attendant, `uv run python manage.py create_label_code` le crée et l'affiche **une seule fois**. La commande refuse d'écraser un code existant sans `--replace`.

## Reconnaître un appareil à chaque requête

- **Le cookie** : `__Host-marmotte-device`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/`, valable un an. Sur le PC de développement (HTTP), le même sans `Secure` ni le préfixe `__Host-`. Il est reposé à chaque `GET /api/state`. L'app lit donc l'état à **chaque** ouverture, sans l'attendre, y compris sur `/live`, où elle ne le fait pas aujourd'hui (`frontend/src/state/opening.ts`).
- **Fermé par défaut** : l'authentification est posée sur `MarmotteApi`. Seules ces routes sont publiques : `GET /api/health`, `GET /api/pairing`, `POST /api/pairing/nest`, `POST /api/pairing/join` et `POST /api/pairing/recover`. Un test parcourt toutes les routes de l'API et échoue si une autre répond sans clé.
- **Vues asynchrones** : le flux d'état et le relais du live sont asynchrones, les autres vues synchrones. L'authentification doit marcher dans les deux cas, sans lire la base depuis la boucle d'événements.
- **Refus** : 401 avec `{"detail": "…", "code": "not_paired"}`, la même réponse pour une clé absente, inconnue ou retirée.
- **Contre une requête forgée par un autre site** : `SameSite=Strict` laisse passer un autre sous-nom du même domaine. Tout `POST` et `PATCH`, appairage compris, exige donc en plus l'en-tête `Sec-Fetch-Site: same-origin`, que le navigateur pose et qu'une page ne peut pas changer. Sinon : 403, code `cross_site`. Pas de jeton CSRF ni de middleware.
- **`last_seen_at`** est mis à jour par toute requête reconnue, et par un flux d'état resté ouvert, **au plus une fois par heure** pour ménager la carte SD.
- **« Cet appareil »** est reconnu par sa clé. L'identifiant gardé par l'app (`marmotte.phoneId`) disparaît.

## Entrer dans le nid

### Créer le nid

L'app lit `GET /api/pairing`, qui dit seulement si un nid existe (jamais son nom). Sans nid :

```
┌───────────────────────────────┐
│ Créer le nid                  │
│ Code de l'étiquette   [_____] │
│ Nom du nid            [_____] │
│ Code de sécurité      [_____] │
│ Ton prénom            [_____] │
│ Nom de l'appareil     [_____] │
│                       [Créer] │
└───────────────────────────────┘
```

La personne devient super admin. L'app rappelle de noter le code de sécurité, qu'elle ne montrera plus, et **conseille d'ajouter un deuxième appareil** à son nom. Dès qu'un nid existe, le code de l'étiquette ne permet plus d'en créer un (F-05) ; il ne sert plus qu'au retour du super admin.

### Inviter, puis rejoindre

1. Sur un appareil appairé, « Ajouter un appareil » : choisir une personne du nid, ou en saisir une nouvelle, qui sera simple membre.
2. L'app affiche le **QR code** de l'adresse de l'app et le **code d'invitation**, avec son temps restant. Une nouvelle invitation du même appareil remplace la précédente.
3. Sur le nouvel appareil, l'app installée demande le nom du nid, le code de sécurité, le code d'invitation et le nom de l'appareil.
4. L'appareil est créé, l'invitation est consommée et le cookie est posé, en une seule transaction. L'appareil qui invite et ceux du super admin reçoivent « Nouvel appareil dans le nid ».

**Partager** (ajouté par l'auteur le 2026-12-24) : sous le QR code, un bouton passe par la feuille de partage du système (mail, messages, WhatsApp…), avec au choix le lien ou le QR code en image, dessinée dans l'app ; sans partage possible, le bouton copie le lien, et l'adresse reste lisible à l'écran. Seuls partent l'adresse de l'app et une phrase : **jamais** le code d'invitation, le code de sécurité ni le nom du nid. Le code d'invitation se donne de vive voix ou se recopie depuis l'écran.

Règles :

- **Seul le super admin invite un appareil à son propre nom** : sinon, un membre pourrait se faire passer pour lui.
- **6 appareils actifs au plus**. Le refus vient dès l'invitation, et de nouveau à l'entrée. Il nomme l'appareil resté le plus longtemps sans ouvrir l'app, pour aider à choisir lequel retirer. À l'entrée, ce nom n'est donné que si les trois éléments sont justes.
- Une erreur ne dit pas **lequel** des trois éléments est faux, et ne consomme pas l'invitation. L'app affiche : « Le nom, le code de sécurité ou le code d'invitation ne convient pas. »
- Retirer un appareil annule son invitation en cours.
- **Deux personnes du nid ne portent jamais le même nom** (casse, accents et espaces autour ignorés) : à l'invitation, l'app demande un surnom ou un autre nom et propose le nom numéroté (« Paul (1) », puis « Paul (2) ») ; si le nom a été pris entre l'invitation et l'entrée, la personne est créée avec ce nom numéroté.

### Remplacer un appareil

Un iPhone dont l'app est réinstallée, ou qui perd son cookie, revient comme un appareil neuf. Son ancienne ligne garderait une place et compterait encore comme destinataire : on pourrait couper le dernier téléphone réellement prévenu. Donc :

- à l'invitation, quand la personne a déjà des appareils, l'app demande : « C'est un appareil en plus » ou « Il remplace… » ;
- à l'entrée, l'appareil remplacé est retiré dans la même transaction. S'il était destinataire, le nouveau **l'est aussi** : l'app le dit et mène droit aux notifications, puisque les alertes n'arrivent qu'une fois l'abonnement fait ;
- un remplacement ne compte pas dans la limite de 6 et n'est pas soumis aux refus du retrait. Le code de sécurité vient d'être donné, et seul le super admin peut remplacer l'un des siens ;
- si, malgré tout, un appareil s'abonne avec l'adresse d'un autre **de la même personne**, c'est le même téléphone : l'ancien est retiré de la même façon, sans notification.

### Le retour du super admin

Réinstaller l'app ou perdre le cookie suffit à mettre le super admin dehors, et personne ne peut l'inviter à son nom. Sur l'écran « Rejoindre le nid », un lien « Je suis le super admin et je n'ai plus d'appareil » demande le **code de l'étiquette**, le **code de sécurité** et le nom de l'appareil. Il faut donc avoir le boîtier en main et connaître le code.

- L'appareil créé est à son nom. S'il n'en avait qu'un, il le **remplace**, avec les règles ci-dessus : un téléphone volé est ainsi écarté.
- S'il en avait plusieurs, l'appareil s'ajoute, et il retire lui-même les autres. Si le nid est plein, il remplace celui des siens resté le plus longtemps sans ouvrir l'app.
- Tous les appareils du nid sont prévenus : « Le super admin a appairé un nouvel appareil ».
- La limite des essais s'applique, et une erreur ne dit pas quel code est faux.

### Sans installation, sur téléphone et tablette

« Continuer sans installer » reste possible (D117, F-07) : on peut y **rejoindre** le nid pour voir le live. Sur iPhone et iPad, l'app prévient que cet accès prend une place, et que l'app installée ensuite sera à appairer à part. **Créer** le nid demande l'app installée sur iPhone, iPad et Android : le super admin ne se retrouve pas dehors après l'installation. Le retour du super admin suit la même règle. Sur PC, le navigateur suffit.

### La place dans le premier lancement

L'appairage prend place entre l'installation et les notifications : installation, **appairage** (avec le nom de l'appareil), notifications. « Plus tard » reste permis pour les notifications, pas pour l'appairage.

Un appareil naît donc à l'appairage, et non plus à son abonnement :

- `POST /api/notifications/subscriptions` rattache l'abonnement à l'appareil qui appelle, et ne crée plus de `Phone` ;
- une adresse d'abonnement déjà connue passe à l'appareil qui appelle (voir « Remplacer un appareil »), et **les alertes suivent le navigateur** : si l'appareil qui la détenait était destinataire, celui qui appelle le devient ;
- un appareil est créé avec `receives_alerts` à **faux**, mis à vrai à son **premier** abonnement. Sinon, un PC sans notifications compterait comme destinataire, et on pourrait couper le dernier vrai.

## La limite des essais

- **5 erreurs, puis 5 minutes d'attente**, par adresse (par réseau `/64` en IPv6). Une réussite remet le compte à zéro. Jamais de compte commun à tous (D124).
- Le compte couvre la création, l'entrée et le retour du super admin. Un membre qui se trompe de code de sécurité en retirant un appareil est compté de la même façon, mais **par appareil**.
- Réponse : 429, code `too_many_attempts`, avec les secondes restantes, que l'app décompte.
- Le compte est tenu en mémoire dans le web, avec une horloge qui ne recule pas, et un nombre d'adresses borné.
- Le code de sécurité n'est vérifié (hachage lent) que si ce qui l'accompagne est juste : le nom et l'invitation, ou le code de l'étiquette. Celui-ci se vérifie lentement aussi, mais la limite des essais borne ce qu'un inconnu peut coûter au processeur du Pi.

## Retirer un appareil

`POST /api/phones/{id}/remove`, avec le code de sécurité quand il est exigé.

| Qui retire | Son propre appareil | Celui d'un autre |
|---|---|---|
| Membre | sans code | avec le code de sécurité |
| Super admin | sans code | sans code |

Refus :

- le **dernier appareil du super admin** (`last_admin_device`) ;
- le **dernier destinataire** pendant que le babyphone est en service (`last_recipient`, F-08, D107). Pour un téléphone volé, on prend d'abord les alertes sur un autre appareil.

Effets, dans l'ordre :

1. En une transaction : `revoked_at` est daté, l'empreinte de la clé effacée, `receives_alerts` mis à faux, l'invitation en cours annulée, et une **dernière notification** mise en file pour lui seul : « Cet appareil a été retiré du nid ».
2. Son **flux d'état** se ferme : le flux vérifie à chaque tour, sans requête en base, que l'appareil est toujours actif.
3. **go2rtc est relancé seulement si cet appareil a pu ouvrir un live** : le web retient en mémoire quels appareils ont obtenu une réponse du relais depuis la dernière relance de go2rtc. Après un redémarrage du web, il ne le sait plus et relance. L'appel est celui du changement d'adresse (lot 7). Le live des autres est coupé, puis revient seul : au lot 7, l'image est revenue **36 à 51 s** après une relance (lors d'un changement d'adresse), sans alarme ni caméra « en panne ». Les alertes ne sont pas touchées : la détection ne passe pas par go2rtc. Si la relance échoue, le retrait tient, l'erreur est journalisée et la relance est retentée. Sur le PC, rien ne relance `just go2rtc` : c'est à faire à la main.
4. La ligne est supprimée par la purge des notifications, une fois la dernière livraison terminée.

Limite connue : le dernier recours de la détection garde une copie des abonnements vieille d'une minute au plus. Une alerte peut donc encore partir vers l'appareil retiré pendant cette minute, et seulement si la base est en panne.

## « Cet appareil n'est plus appairé » (F-47)

- Sur un **401**, l'app arrête le flux d'état, le live et l'alarme : une coupure voulue ne doit pas sonner comme une panne.
- Quand le navigateur ferme le flux pour de bon, l'app relit `GET /api/state` pour distinguer un 401 d'un babyphone muet.
- Un appareil qui a déjà été appairé affiche « Cet appareil n'est plus appairé », avec la marche à suivre : demander une invitation à un appareil du nid, passer par le retour du super admin, ou tenir le bouton caché en dernier recours. Un appareil neuf va directement au premier lancement.
- Le repère « déjà appairé » est gardé par l'app. S'il est perdu, l'appareil voit le premier lancement : sans gravité.

## Les écrans

« Téléphones » devient « Appareils » :

```
┌────────────────────────────────────────────┐
│ Le nid                                     │
│ Personne A · super admin                   │
│   iPhone        Alertes [oui]  Vu à l'instant
│   PC portable   Alertes [non]  Vu il y a 3 jours   [Retirer]
│ Personne B                                 │
│   iPhone        Alertes [oui]  Vu il y a 8 jours   [Retirer]
│ [Ajouter un appareil]                      │
└────────────────────────────────────────────┘
```

- Un retrait demande une confirmation, avec le champ du code de sécurité quand il est exigé. Un retrait impossible est grisé, avec sa raison.
- Chacun renomme ses propres appareils (`PATCH /api/phones/{id}`, champ `name`) ; le nom ne passe plus par l'abonnement.
- Dans les réglages, le super admin change le nom du nid et le code de sécurité. **L'ancien code est demandé**, pour qu'un téléphone déverrouillé ne suffise pas. Un code oublié ne se retrouve pas : il faut le bouton.
- « Je prends les alertes » agit sur l'appareil qui appelle (`POST /api/phones/take-alerts`). En service, un appareil sans notifications ne peut pas prendre les alertes à ceux qui les reçoivent (`last_recipient`) : plus personne ne serait prévenu.

## Le bouton de réinitialisation

- **Câblage** : bouton entre **GPIO 27** (broche 13) et la masse (broche 14), tirage interne vers le haut (`gpio=27=ip,pu` dans `config.txt`, posé par `prepare-pi.sh`). GPIO 17, juste à côté, porte le filtre IR-Cut : la documentation du câblage le dit clairement.
- **Lecture** : une fois par seconde, par `pinctrl get 27`, l'outil déjà utilisé pour le filtre. Aucune dépendance de plus.
- **Déclenchement** : 10 lectures « appuyé » de suite. Une lecture en échec remet le compte à zéro et est journalisée ; elle n'efface jamais rien.
- **Sécurités** : le bouton doit avoir été vu **relâché** depuis le démarrage du web (un fil en court-circuit n'efface pas le nid), puis relâché de nouveau avant un second effacement.
- **Effet**, en une transaction : terminer le service s'il y en a un, mettre en file « Le nid a été effacé » pour chaque appareil, retirer tous les appareils, supprimer le nid, les personnes et les invitations. Puis go2rtc est relancé et les flux se ferment. Le code de l'étiquette redevient valable, puisqu'il n'y a plus de nid.
- **En maintenance** : ignoré et journalisé, pour ne pas toucher à la base pendant une mise à jour.
- **Gardé** : les réglages, le code de l'étiquette, les clés VAPID, le nom du babyphone et son certificat.
- **Sur le PC** : `manage.py simulate reset-button` imite un appui de 10 s.

Le boîtier n'a pas de voyant : on vérifie le résultat en ouvrant l'app, qui propose de créer le nid.

## Un destinataire sans signe de vie (P45)

Au lancement d'une Sieste, chaque destinataire dont `last_seen_at` dépasse **7 jours** est signalé :

- titre « `<appareil>` ne donne plus signe de vie », texte « Marmotte n'y a pas été ouverte depuis 8 jours. Ouvre-la pour vérifier ses alertes. » ;
- envoyée aux **autres** destinataires et à l'appareil qui lance la Sieste ; les destinataires eux-mêmes sans signe de vie ne la reçoivent que si personne d'autre ne peut la recevoir ;
- **une seule fois par absence** : `absence_notified_at` est effacé dès que l'appareil revient ;
- le lancement n'est ni refusé ni retardé, et aucun appareil n'est retiré tout seul.

Une horloge du Pi en retard (avant sa mise à l'heure) raccourcit les absences : l'avertissement attend alors la Sieste suivante, sans fausse alerte.

## Routes ajoutées ou changées

| Route | Accès | Rôle |
|---|---|---|
| `GET /api/pairing` | public | un nid existe-t-il ? |
| `POST /api/pairing/nest` | public, limité | créer le nid |
| `POST /api/pairing/join` | public, limité | rejoindre le nid |
| `POST /api/pairing/recover` | public, limité | retour du super admin |
| `GET /api/nest` | appairé | nom, personnes, « cet appareil », ses droits |
| `PATCH /api/nest` | super admin | nom, code de sécurité |
| `POST /api/nest/invitations` | appairé | créer une invitation |
| `POST /api/phones/{id}/remove` | appairé | retirer |
| `POST /api/phones/take-alerts` | appairé | remplace `/{id}/take-alerts` |
| `PATCH /api/phones/{id}` | appairé | alertes ; `name` pour ses propres appareils |

Une action réservée au super admin répond 403, code `admin_only`. `openapi.json` et le client généré suivent (`just api`).

## Tests automatiques

- **Back** : toutes les routes refusées sans clé ; clé fausse ou retirée ; `Sec-Fetch-Site` ; création, invitation expirée, réutilisée ou pour le super admin ; septième appareil ; remplacement ; retour du super admin (un appareil, plusieurs, nid plein, un code faux) ; limite des essais, dont deux adresses indépendantes ; tableau des droits du retrait et ses refus ; dernière notification livrée après un retrait ; fermeture d'un flux ouvert ; relance de go2rtc ; bouton (court, long, en échec, collé au démarrage, en service, en maintenance) ; signe de vie ; migration.
- **Front** : premier lancement avec appairage, 401 pendant le flux et pendant le live (sans alarme), décompte de l'attente, droits affichés.
- **Playwright** : créer le nid, rejoindre, être retiré, avec le faux babyphone actuel étendu à l'appairage. Ces parcours vérifient les écrans, pas la sécurité : celle-ci repose sur les tests du back et sur le livrable.
- **Matériel** (`hardware`) : lecture de GPIO 27.

## Livrable sur le vrai matériel

1. Avec `curl`, sans cookie : l'API, le flux d'état et le relais du live répondent tous 401.
2. Créer le nid sur l'iPhone, ajouter un second appareil : les deux reçoivent leurs notifications.
3. Un code faux 5 fois depuis un appareil : il attend, et un autre appareil entre pendant ce temps.
4. Retirer un appareil pendant qu'il regarde le live : l'image s'arrête, le message s'affiche, l'alarme ne sonne pas, la dernière notification arrive.
5. Tenir le bouton 10 s pendant une Sieste : elle se termine, tous sont prévenus, le code de l'étiquette marche de nouveau.
6. Supprimer puis réinstaller l'app sur l'iPhone du super admin, et revenir avec le code de l'étiquette et le code de sécurité : le nid est intact, l'ancien appareil a disparu.
7. Fermer l'app de l'iPhone, éteindre le téléphone, revenir le lendemain, puis après plus de 7 jours : toujours appairé.

Le point 7 dure plus que le lot : il se note dans les résultats, sans retenir la fusion.

## Documentation à mettre à jour

- Nouveau : `docs/features/appairage.md`, `docs/runbooks/tester-l-appairage.md` (câblage du bouton compris).
- `docs/fonctionnel/specs-fonctionnelles.md` : F-05, F-06, F-08 à F-10, F-37, F-47 et le tableau des notifications (mentions datées).
- `docs/technique/choix-techniques-et-architecture.md` : § 12, modèle de données, broche du bouton.
- `docs/features/` : `app.md`, `live.md`, `modes-et-etat.md`, `nom-et-https.md`, `notifications.md`, qui annoncent toutes une API sans protection.
- `docs/plans/2026-11-19-plan-directeur-v1.md` : le lot « Administration ». `CLAUDE.md`, `backend/README.md`, `frontend/README.md`.
- Backlog : entrées 13 (à corriger sur F-34, puis à clore) et 17.

## Laissé au constructeur

- Le découpage des fichiers de `marmotte/nest/`, les noms exacts des schémas et des codes de refus.
- La façon dont le flux apprend un retrait en mémoire (un ensemble d'appareils actifs tenu par le web, par exemple).
- La bibliothèque du QR code : petite, sous licence libre, sans appel à internet, de préférence dans le front.
- La façon de fondre l'étape de l'appairage dans `welcomeSteps.ts`.
- Les textes, provisoires jusqu'au lot 12.

## Choix faits à la conception, à relire

Proposés dans ce document, sans avoir été discutés un à un :

- l'ancien code de sécurité demandé pour le changer ;
- le remplacement d'un appareil à l'invitation, et la relance de go2rtc seulement quand l'appareil retiré a pu ouvrir un live ;
- la création du nid réservée à l'app installée sur iPhone, iPad **et Android** (Android ajouté par l'auteur à la relecture) ; sur PC, le navigateur suffit ;
- la page `/push-test/` limitée au PC ;
- des parcours Playwright avec un faux babyphone, sans vrai back ;
- GPIO 27 et la lecture par `pinctrl` ;
- l'en-tête `Sec-Fetch-Site` à la place d'un jeton CSRF ;
- le code de l'étiquette à 10 caractères, dans un fichier ;
- la suppression des appareils existants par la migration ;
- la notification d'absence envoyée aussi à l'appareil qui lance la Sieste.

## Reports et risques connus

- **Lot « Administration »** (à placer dans le plan directeur, issue à créer avec l'accord de l'auteur) : admin Django réservé au super admin, journaux (entrée 38), statistiques, entrées 41 et 42. Confirmation par **WebAuthn** : YubiKey, Face ID, empreinte ou Windows Hello, avec un code de secours. Le même code sert à l'app installée et au navigateur ; l'app propose ce que l'appareil sait faire. Première tâche : l'essayer dans l'app installée de l'iPhone, où des échecs sont signalés sous iOS 18.
- **Un téléphone déverrouillé en main** donne accès au live et aux réglages, comme toute app.
- **Le code de sécurité connu d'un ancien membre** : le changer après un départ. L'app le rappelle quand la dernière machine d'une personne est retirée.
- **Un inconnu derrière la même adresse** qu'un nouvel appareil (répéteur, second routeur) peut lui imposer les 5 minutes d'attente.
- **La durée de vie du cookie sur iPhone** reste à observer. S'il disparaît, l'appareil continue de recevoir les alertes, mais doit être appairé de nouveau pour ouvrir l'app.
- **`/push-test/`** : sur iPhone, cette page est une app à part, jamais appairée, donc elle n'y marche plus ; « Envoyer un test » de l'app la remplace, et le runbook le dira. Sur PC, un appareil n'a qu'un abonnement. S'abonner depuis cette page remplace celui de l'app, que l'app rétablit à sa prochaine ouverture.
