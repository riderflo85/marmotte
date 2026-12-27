# Fonction : l'appairage et la sécurité

Dernière vérification : 2026-12-25 · df52d1d

> **État** : écrit d'après le code de la branche `feat/10-pairing` (lot 8, pas encore fusionnée). Les routes publiques, les refus, la limite des essais et le bouton simulé ont été essayés sur un PC, avec une base neuve ; le 2026-12-25, l'auteur a essayé l'appairage sur le Pi et un iPhone. Résultats et points non prouvés : `docs/plans/resultats-tests-prealables.md`, section « Lot 8 » ; procédure : `docs/runbooks/tester-l-appairage.md`.

## Résumé

Seuls les appareils du **nid** utilisent le babyphone. Toute l'API, le flux d'état et le relais du live demandent la **clé d'appareil**, gardée dans un cookie que le JavaScript ne lit pas. Le premier appareil crée le nid avec le **code de l'étiquette**, les suivants entrent sur **invitation**, avec le **code de sécurité** du nid. Un appareil se retire (ses accès sont coupés), et un bouton caché efface le nid.

## Contexte

Avant le lot 8, aucune route ne vérifiait qui appelait : toute personne du même Wi-Fi pouvait ouvrir le live, couper les alertes ou s'abonner. Le besoin est celui des parents chez des amis ou dans une salle, avec des inconnus sur le réseau. Il n'y a ni compte, ni identifiant, ni mot de passe à saisir au quotidien.

Ce que le lot 8 s'interdit :

- une protection qui **bloque un parent** à cause d'un inconnu ;
- une protection dont dépendent les **alertes** : la détection et les notifications ne passent pas par l'authentification ;
- une **route oubliée** qui resterait ouverte ;
- un babyphone en service sans personne à prévenir après une réinitialisation ;
- un secret en clair dans la base, un journal ou le dépôt.

Ce qu'il ne fait pas : l'admin Django, les journaux, la YubiKey, Face ID ou l'empreinte (lot « Administration », plan directeur), l'outil qui prépare la carte SD et imprime l'étiquette (lot 11 ; en attendant, une commande crée le code), l'appairage sur le Wi-Fi de configuration (le lot 9 l'a écarté : on choisit d'abord le Wi-Fi du lieu, puis on appaire). La conception est dans `docs/plans/2026-12-23-lot-8-appairage-design.md`.

## Architecture

```mermaid
flowchart TD
    NEW["Nouvel appareil"]
    DEV["Appareil du nid"]
    BTN["Bouton caché"]
    subgraph Pi["Raspberry Pi"]
        subgraph WEB["marmotte-web"]
            PAIR["/api/pairing<br/>essais limités"]
            AUTH["DeviceKeyAuth<br/>sur toute l'API"]
            BW["ResetButtonWatcher<br/>une lecture par seconde"]
            LS["LiveSessions<br/>relance de go2rtc"]
        end
        DB[("SQLite<br/>nid, personnes, appareils")]
        LABEL["DATA_DIR/label_code"]
        G2["go2rtc"]
    end
    NEW -- "codes" --> PAIR
    PAIR -- "vérifie" --> LABEL
    PAIR -- "crée l'appareil" --> DB
    PAIR -- "cookie" --> NEW
    DEV -- "cookie" --> AUTH
    AUTH -- "empreinte de la clé" --> DB
    BTN --> BW
    BW -- "efface" --> DB
    BW --> LS
    DEV -- "retire un appareil" --> LS
    PAIR -- "remplacement" --> LS
    LS -- "POST /api/exit" --> G2
```

*Le module `marmotte/nest/` porte le nid, les personnes, les invitations et l'appairage ; la clé vit sur `Phone` (`marmotte/phones/`), que l'interface appelle « appareil ».*

### Les données

| Table | Champs |
|---|---|
| `nest.Nest` | une seule ligne (clé 1) : `name`, `security_code_hash`, `created_at` |
| `nest.Person` | `name`, `is_admin` (une seule personne à vrai) |
| `nest.Invitation` | `code_hash`, `expires_at`, `inviter` (un seul par appareil), `person` **ou** `person_name`, `replaces` |
| `phones.Phone` | `name`, `person`, `receives_alerts`, `key_hash`, `last_seen_at`, `absence_notified_at`, `revoked_at`, `created_at` |

- **Appareil actif** : `revoked_at` vide. `Phone.objects` ne rend que ceux-là (listes, destinataires, limite de 6, authentification) ; `Phone.all_objects` rend aussi les appareils retirés.
- La ligne d'un appareil retiré reste, le temps de livrer ce qui l'attend ; la **purge du service des notifications** la supprime (à son démarrage, puis toutes les 24 h).
- Une **personne disparaît** avec son dernier appareil. Cela n'arrive jamais au super admin, dont le dernier appareil ne se retire pas.
- **Migration** (`phones.0002`) : les appareils et abonnements d'avant le lot 8 sont **supprimés**, et le babyphone repasse hors service. Chaque appareil est à appairer une fois.

### Les secrets

| Secret | Forme | Gardé |
|---|---|---|
| Clé d'appareil | 32 octets aléatoires | SHA-256, sur `Phone` ; effacé au retrait |
| Code de sécurité | choisi, 8 à 128 caractères, pris tel quel | hachage des mots de passe de Django, sur le nid |
| Code d'invitation | 6 signes, 5 minutes, usage unique | SHA-256 |
| Code de l'étiquette | 10 signes, permanent | hachage des mots de passe de Django, dans `DATA_DIR/label_code` |

Les codes tirés au sort utilisent 31 signes, sans `0`, `O`, `1`, `I` ni `L` ; à la saisie, la casse, les espaces et les tirets sont ignorés. Le code de l'étiquette est dans un **fichier** et non en base : il survit à la réinitialisation.

### La clé et le cookie

Le cookie s'appelle `__Host-marmotte-device` sur le Pi (`Secure`) et `marmotte-device` sur le PC (HTTP). Il est `HttpOnly`, `SameSite=Strict`, `Path=/`, valable un an, et **reposé à chaque `GET /api/state`** : l'app lit l'état à chaque ouverture, même sur `/live`.

### L'API est fermée par défaut

L'authentification (`DeviceKeyAuth`, `marmotte/nest/utils/auth.py`) est posée sur `MarmotteApi`. Seules ces routes sont publiques :

| Route publique | Rôle |
|---|---|
| `GET /api/health` | Le web répond |
| `GET /api/pairing` | Un nid existe-t-il ? Le Wi-Fi de configuration est-il ouvert (`setup_open`) ? Rien d'autre, ni le nom du nid |
| `POST /api/pairing/nest` | Créer le nid |
| `POST /api/pairing/join` | Rejoindre le nid |
| `POST /api/pairing/recover` | Retour du super admin |
| `GET /api/setup-wifi`, `POST /api/setup-wifi/{scan,join,touch}` | La page de configuration (lot 9) : publiques, mais seulement sur le Wi-Fi de configuration (`docs/features/reseau.md`) |

Un test parcourt toutes les routes et échoue si une autre répond sans clé (`nest/tests/test_auth.py`, `PUBLIC_ROUTES`). Une route nouvelle est donc fermée ; pour l'ouvrir : `auth=None` pour une lecture, `auth=PublicSameOrigin()` pour une écriture, et l'ajouter à cette liste.

- **Sans clé valide** (absente, inconnue ou retirée) : 401 `{"detail": …, "code": "not_paired"}`.
- **Écritures** : tout ce qui n'est ni `GET` ni `HEAD`, appairage compris, exige en plus `Sec-Fetch-Site: same-origin`, que le navigateur pose et qu'une page ne peut pas changer. Sinon : 403 `cross_site`.
- `/api/docs` et `/api/openapi.json` restent lisibles sans clé par Django ; sur le Pi, nginx les répond 404.
- Les pages d'essai `/push-test/` et `/live-test/` sont des vues Django ordinaires (servies quand leur réglage est vrai) ; leurs appels à l'API demandent la clé.

### Routes du nid

| Route | Accès | Rôle |
|---|---|---|
| `GET /api/nest` | appairé | Nom, personnes, « cet appareil », super admin ou non |
| `PATCH /api/nest` | super admin | Nom du nid, code de sécurité (avec l'ancien) |
| `POST /api/nest/invitations` | appairé | 201 : code, durée, adresse de l'app |
| `PATCH /api/phones/{id}` | appairé | `receives_alerts`, et `name` pour ses propres appareils |
| `POST /api/phones/take-alerts` | appairé | L'appareil qui appelle devient seul destinataire |
| `POST /api/phones/{id}/remove` | appairé | Retrait, 204 |

Codes de refus : `not_paired` (401), `cross_site` et `admin_only` (403), `too_many_attempts` (429, avec `retry_after_s`), et en 409 `pairing_refused`, `nest_exists`, `nest_full` (avec `phone_name`), `name_taken` (avec `suggested_name`), `last_admin_device`, `last_recipient`, `wrong_security_code`.

## Flux / Comportement

### Entrer dans le nid

```mermaid
sequenceDiagram
    participant D as Appareil du nid
    participant W as marmotte-web
    participant N as Nouvel appareil
    N->>W: GET /api/pairing
    W-->>N: nest_exists
    D->>W: POST /api/nest/invitations
    W-->>D: code (5 min), adresse de l'app
    D-->>N: QR code de l'adresse, code de vive voix
    N->>W: POST /api/pairing/join, nom du nid, code de sécurité, invitation
    W-->>N: 201 et cookie
    W-->>D: notification « Nouvel appareil dans le nid »
```

*Le premier appareil passe par `POST /api/pairing/nest` à la place des deux premiers échanges.*

- **Créer le nid** (`nest_exists` faux) : code de l'étiquette, nom du nid, code de sécurité (saisi deux fois dans l'app), prénom, nom de l'appareil. La personne devient super admin. L'app rappelle de noter le code de sécurité, qu'elle ne montrera plus, et conseille un deuxième appareil à son nom. Dès qu'un nid existe, le code de l'étiquette n'en crée plus (`nest_exists`).
- **Inviter** : tout membre peut inviter, pour une personne du nid ou une nouvelle. **Seul le super admin invite un appareil à son propre nom**. Une nouvelle invitation du même appareil remplace la précédente ; retirer un appareil annule la sienne, et celles qui devaient le remplacer.
- **Rejoindre** : nom du nid (comparé sans la casse, les accents ni les espaces autour), code de sécurité, code d'invitation, nom de l'appareil. Une erreur ne dit pas **lequel** est faux, et ne consomme pas l'invitation. Les appareils du super admin et celui qui invite sont prévenus du nouvel appareil ; l'appareil remplacé reçoit seulement « Cet appareil a été retiré du nid ».
- **6 appareils actifs au plus** : le refus (`nest_full`) vient dès l'invitation, et de nouveau à l'entrée. Il nomme l'appareil resté le plus longtemps sans ouvrir l'app.
- **Noms uniques** : deux personnes ne portent jamais le même nom (casse, accents et espaces autour ignorés). À l'invitation, `name_taken` propose le premier nom numéroté libre (« Parent B (1) ») ; si le nom a été pris entre l'invitation et l'entrée, la personne est créée avec ce nom.

### Remplacer un appareil

Une app réinstallée, ou un cookie perdu, revient comme un appareil neuf, et l'ancien garderait une place et des alertes. À l'invitation, quand la personne a déjà des appareils, l'app demande « C'est un appareil en plus » ou « Il remplace… ».

- À l'entrée, l'ancien est retiré dans la même transaction et son live est coupé. Il reçoit « Cet appareil a été retiré du nid » (« Il ne reçoit plus les alertes du babyphone »), et ce seul message, même si c'est lui qui invite ou un appareil du super admin : un téléphone qui marche encore ne perd pas ses alertes sans un mot. Il ne compte pas dans la limite de 6.
- S'il recevait les alertes, le nouveau les reçoit aussi (l'app mène droit aux notifications : les alertes n'arrivent qu'une fois l'abonnement fait).
- Si un appareil s'abonne avec l'adresse d'un autre **de la même personne**, c'est le même navigateur : l'ancien est retiré sans notification et sans couper le live. Si c'est celui d'une autre personne, il reste dans le nid mais perd ses alertes, sans notification. Dans les deux cas, les alertes suivent le navigateur.
- Un premier abonnement met les alertes de l'appareil à vrai ; les suivants ne changent pas le choix.

### Le retour du super admin

Sur « Rejoindre le nid », « Je suis le super admin et je n'ai plus d'appareil » demande le **code de l'étiquette**, le **code de sécurité** et le nom de l'appareil.

- Un seul appareil à son nom : il est **remplacé** (un téléphone volé est écarté).
- Plusieurs : le nouveau s'ajoute ; si le nid est plein, il remplace celui des siens resté le plus longtemps sans ouvrir l'app.
- Tous les appareils sont prévenus, **l'appareil remplacé compris** : « Le super admin a appairé un nouvel appareil ». Le remplacé reçoit en plus « Cet appareil a été retiré du nid » : hors vol, son propriétaire doit savoir pourquoi.

### La limite des essais

- **5 erreurs, puis 5 minutes** d'attente (429, avec les secondes restantes, que l'app décompte). Une réussite remet le compte à zéro. Jamais de compte commun à tous.
- Création, entrée et retour partagent un compte **par adresse** (IPv4, ou réseau `/64` en IPv6). Seul `pairing_refused` compte : ni `nest_full`, ni `nest_exists`.
- Le code de sécurité demandé pour retirer un appareil ou changer le code se compte **par appareil**.
- À la maison en IPv6, tous les appareils partagent souvent le même `/64` : 5 codes faux d'un invité font attendre toute la famille pour **appairer**, ni les alertes ni le live (choix de l'auteur).
- Le compte est en mémoire (perdu à un redémarrage du web), sur une horloge qui ne recule pas, et borné à 1 000 adresses.
- Les essais passent **un à la fois** dans le web (hachage lent) : ils font la queue derrière les autres, et l'app attend jusqu'à 60 s.

### Les droits

| Action | Membre | Super admin |
|---|---|---|
| Régler les alertes de n'importe quel appareil (F-34), « Je prends les alertes » | oui | oui |
| Renommer un appareil | les siens (même personne) | les siens |
| Inviter | oui, sauf au nom du super admin | oui |
| Retirer ses propres appareils | sans code | sans code |
| Retirer l'appareil d'un autre | avec le code de sécurité | sans code |
| Changer le nom du nid ou le code de sécurité | non | oui (le code demande l'ancien) |

Refus d'un retrait, dans cet ordre : **dernier appareil du super admin** (`last_admin_device`), puis **dernier destinataire joignable** pendant que le babyphone est en service (`last_recipient`). Est joignable un destinataire dont l'abonnement est valide : un appareil sans abonnement, ou à l'abonnement mort, ne compte pas pour un autre destinataire et se retire ou se coupe toujours. La même règle vaut pour l'interrupteur et pour « Je prends les alertes » (en service, refusé à un appareil injoignable tant qu'un destinataire est joignable). Pour un téléphone volé, on prend d'abord les alertes sur un autre appareil.

### Retirer un appareil

1. Dans une transaction : ce qui attendait pour lui est abandonné, `revoked_at` est daté, l'empreinte de la clé effacée, `receives_alerts` mis à faux, les invitations annulées, et la dernière notification « Cet appareil a été retiré du nid » mise en file.
2. Son **flux d'état** se ferme à son tour suivant.
3. **go2rtc est relancé seulement si cet appareil a pu ouvrir un live** depuis la dernière relance (après un redémarrage du web, il ne le sait plus et relance). Le live des autres est coupé, puis revient seul (2 à 3 s à l'essai du 2026-12-25 ; 36 à 51 s mesurés au lot 7 après une relance lors d'un changement d'adresse). Les alertes ne passent pas par go2rtc. Une relance en échec est retentée. Sur le PC, rien ne relance `just go2rtc`.
4. La purge supprime la ligne plus tard.

### « Cet appareil n'est plus appairé » (F-47)

Sur un 401 `not_paired`, l'app arrête le flux d'état et le live, vide le cache des réponses, et **ne sonne pas** d'alarme : une coupure voulue n'est pas une panne. Un appareil déjà appairé affiche l'écran `/unpaired`, avec la marche à suivre ; un appareil neuf va au premier lancement. Un 502 ou un babyphone muet ne se lisent jamais comme un retrait.

### Un destinataire sans signe de vie

Au lancement d'une **Sieste** (pas d'une Surveillance), chaque autre destinataire à l'abonnement valide, resté plus de **7 jours** sans ouvrir l'app, est signalé : « `<appareil>` ne donne plus signe de vie », « Marmotte n'y a pas été ouverte depuis N jours. Ouvre-la pour vérifier ses alertes. ».

- La notification va aux destinataires qui ne sont pas silencieux et à l'appareil qui lance ; si aucun d'eux ne peut la recevoir, aux autres silencieux. S'il n'y a personne, rien n'est noté : la Sieste suivante le dira.
- **Une fois par absence** ; le lancement n'est ni refusé ni retardé, et rien n'est retiré tout seul.
- `last_seen_at` est mis à jour par toute requête reconnue et par un flux ouvert, **au plus une fois par heure**.

### Le bouton de réinitialisation

```mermaid
stateDiagram-v2
    [*] --> attente
    attente --> arme : lu relâché
    arme --> compte : lu appuyé
    compte --> compte : lu appuyé, moins de 10 lectures
    compte --> arme : lu relâché
    compte --> efface : 10 lectures de suite
    efface --> attente
```

*Une lecture en échec remet le compte à zéro : elle n'efface jamais rien.*

- **Câblage** : GPIO 27 (broche 13) vers la masse (broche 14), tirage interne vers le haut (`gpio=27=ip,pu`, posé par `prepare-pi.sh`). La broche 11 (GPIO 17, filtre de la caméra) est à côté.
- Une lecture par seconde par `pinctrl get 27`, par une tâche de `marmotte-web`, donc seulement quand le web tourne.
- Le bouton doit avoir été vu **relâché** depuis le démarrage du web, puis de nouveau avant un second effacement.
- **Effet**, en une transaction : le service en cours est terminé (avec sa notification), chaque appareil reçoit « Le nid a été effacé » et est retiré, le nid, les personnes et les invitations sont supprimés ; puis go2rtc est relancé si besoin et les flux se ferment. Ensuite (lot 9 ; vu sur le Pi avec un nid), **tous les Wi-Fi enregistrés sont effacés**, sauf le Wi-Fi de configuration, après le départ des notifications (20 s au plus) ; le Wi-Fi de configuration s'ouvre, sauf si le câble a internet (`docs/features/reseau.md`).
- **Gardé** : les réglages, le code de l'étiquette, les clés VAPID, le nom et le certificat.
- **En maintenance**, l'appui est ignoré et journalisé. Sans nid, il n'efface aucun nid ; les Wi-Fi sont quand même effacés (lot 9 ; effacement des Wi-Fi vu sur le Pi le 2026-12-27 avec un nid, pas sans nid).

### Partager l'invitation

Sous le QR code, « Partager » propose le lien ou le QR code en image (feuille de partage du système) ; sans partage, « Copier le lien ». Seuls partent l'adresse de l'app et une phrase : **jamais** le code d'invitation, le code de sécurité ni le nom du nid. Le code d'invitation se donne de vive voix ou se recopie depuis l'écran.

### Côté app

| Module | Rôle |
|---|---|
| `state/pairing.ts` | `PairingStore` (`unknown`, `paired`, `unpaired`) et `followPairing` : ce qu'un retrait arrête |
| `state/enterNest.ts` | Un essai d'entrée, avec la vérification quand la réponse ne vient pas |
| `state/invitation.ts` | L'arrivée de l'invité, l'invitation devenue sans objet |
| `components/pairing/` | L'étape d'appairage du premier lancement : créer, rejoindre, revenir |
| `components/nest/` | Invitation, partage, retrait, réglages du nid |
| `components/PhonesScreen.tsx` | L'écran « Appareils » (`/phones`) |
| `components/UnpairedScreen.tsx` | `/unpaired` |

Le premier lancement est : installation, **appairage** (avec le nom de l'appareil), notifications. « Plus tard » reste permis pour les notifications, pas pour l'appairage. Sur iPhone, iPad et Android, **créer** le nid et le retour du super admin demandent l'app installée ; **rejoindre** marche aussi dans un onglet, et Safari prévient que cela prend une place. Sur PC, le navigateur suffit. Le repère « déjà appairé » (`marmotte.paired`) est gardé sur l'appareil.

## Configuration & Utilisation

Aucune variable nouvelle. Le cookie suit le mode de Django (`settings/dev.py`, `settings/prod.py`). Les valeurs sont des constantes :

| Constante | Valeur | Module |
|---|---|---|
| `INVITATION_TTL`, `MAX_DEVICES` | 5 min, 6 | `nest/utils/pairing.py` |
| `MAX_ATTEMPTS`, `ATTEMPTS_WAIT_S` | 5, 300 s | `nest/utils/attempts.py` |
| `SEEN_EVERY`, `ABSENT_AFTER` | 1 h, 7 jours | `nest/utils/seen.py`, `phones/utils/absence.py` |
| `RESET_GPIO`, `RESET_HOLD_READINGS` | 27, 10 lectures | `common/reset_button.py`, `nest/utils/button_watch.py` |

**Le code de l'étiquette** (dans `backend/`) ; il n'est affiché qu'une fois :

```bash
uv run python manage.py create_label_code             # refuse d'écraser un code
uv run python manage.py create_label_code --replace   # en crée un neuf
```

**Sur le PC**, le bouton se simule (`MARMOTTE_SIMULATION=true`, web lancé) : `uv run python manage.py simulate reset-button` l'imite enfoncé 12 s.

### Appeler l'API à la main

Sans clé, `curl` reçoit 401. Sur le PC (`http://localhost:8000`), garder le cookie dans un fichier et envoyer `Sec-Fetch-Site` aux écritures. Sans nid, avec le code affiché par `create_label_code` :

```bash
curl --max-time 65 -c /tmp/marmotte-cookie -H 'Sec-Fetch-Site: same-origin' -H 'Content-Type: application/json' \
  -d '{"label_code":"<code>","nest_name":"Test burrow","security_code":"test-code-1234","person_name":"Parent A","device_name":"PC curl"}' \
  http://localhost:8000/api/pairing/nest
curl --max-time 5 -b /tmp/marmotte-cookie http://localhost:8000/api/state
curl --max-time 5 -b /tmp/marmotte-cookie -X POST -H 'Sec-Fetch-Site: same-origin' http://localhost:8000/api/modes/end
```

Quand un nid existe, remplacer la première commande par une entrée sur invitation (le code vient de « Ajouter un appareil ») : `POST /api/pairing/join` avec `{"nest_name", "security_code", "invitation_code", "device_name"}`. Sur le Pi, mêmes commandes en `https://<nom>`, avec un autre fichier de cookie (le cookie vaut pour le nom qui l'a donné) ; l'appareil « PC curl » prend une place et se retire ensuite.

## Points d'attention

- **Un téléphone déverrouillé en main** donne accès au live et aux réglages, comme toute app. Le code de sécurité n'est demandé que pour rejoindre (sur le nouvel appareil), revenir comme super admin, retirer l'appareil d'un autre et changer le code ; un appareil du **super admin** déverrouillé retire n'importe quel appareil sans code.
- **Safari 16.4 ou plus** (iPhone, iPad, Mac) : les écritures de l'API demandent l'en-tête `Sec-Fetch-Site`, qu'un Safari plus ancien n'envoie pas. C'est aussi le minimum des notifications sur iPhone.
- **Après un départ**, changer le code de sécurité : l'app le rappelle au super admin quand le dernier appareil d'une personne est retiré (seulement sur l'écran qui retire).
- **Un inconnu derrière la même adresse** (répéteur, second routeur, `/64` IPv6) peut imposer 5 minutes d'attente à un nouvel appareil.
- **Un code de sécurité oublié** ne se retrouve pas : il faut le bouton.
- **La durée de vie du cookie sur iPhone** reste à observer. S'il disparaît, les alertes arrivent toujours, mais l'appareil est à appairer de nouveau pour ouvrir l'app.
- **`/push-test/`** : sur iPhone, c'est une app à part, jamais appairée : elle n'y marche plus, « Envoyer un test » de l'app la remplace. Sur PC, un appareil n'a qu'un abonnement : celui de la page remplace celui de l'app, que l'app rétablit à sa prochaine ouverture.
- **Dernier recours de la détection** : sa copie des abonnements a une minute au plus. Une alerte peut encore partir vers un appareil retiré pendant ce temps, seulement si la base est en panne.
- **Ce qui attend pour un appareil remplacé ou effacé** part quand même (jusqu'à 10 minutes pour une alerte).
- **App appairée de nouveau sans être réinstallée** : le navigateur garde son abonnement, donc « Cet appareil a été retiré du nid » s'affiche en général sur l'appareil qui vient de rejoindre ou de revenir (parti avant que l'app ait renvoyé son abonnement).
- **Remplacer le seul destinataire pendant une Sieste** ne laisse personne alerté tant que le nouveau n'a pas activé ses notifications.
- **Si la réponse d'un essai se perd** (délai), un appareil « fantôme » peut rester dans la liste : le retirer.
- **Limites mineures** : « Parent B (1) » déjà pris donne « Parent B (1) (1) » ; un double espace ou un caractère invisible fait un autre nom ; une personne ne se renomme pas, et le super admin ne se transmet pas.
- **Invitations en même temps** : l'écran de l'une peut annoncer « a rejoint le nid » pour un autre appareil ; seul le message est faux (backlog).

## Tests & Vérification

```bash
cd backend && uv run pytest marmotte/nest marmotte/phones
cd backend && uv run pytest -m hardware marmotte/nest   # sur le Pi : lecture de GPIO 27
cd frontend && npx vitest --run
cd frontend && npm run build && npm run e2e             # e2e/pairing.spec.ts, avec un faux babyphone
```

Les parcours Playwright vérifient les écrans, pas la sécurité : celle-ci repose sur les tests du back et sur le livrable (`docs/runbooks/tester-l-appairage.md`).

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/api.py` | Authentification posée sur toute l'API |
| `backend/marmotte/nest/utils/auth.py` | Clé, origine des écritures, code de sécurité |
| `backend/marmotte/nest/utils/pairing.py` | Créer, inviter, rejoindre, revenir |
| `backend/marmotte/nest/utils/{attempts,device_key,label,codes}.py` | Essais, cookie, code de l'étiquette, codes |
| `backend/marmotte/nest/utils/{revoke,reset,button_watch,seen}.py` | Retrait, effacement, bouton, signe de vie |
| `backend/marmotte/phones/utils/{removal,edit,absence,recipients}.py` | Retrait demandé, renommage, absence, destinataires |
| `backend/marmotte/live/utils/live_sessions.py` | Relance de go2rtc pour couper un live |
| `backend/marmotte/common/reset_button.py` | Lecture du bouton, réel et simulé |
| `frontend/src/state/`, `components/pairing/`, `components/nest/` | L'app (voir « Côté app ») |
| `system/prepare-pi.sh` | La ligne `gpio=27=ip,pu` |

## Références

- Issue : #10. Exigences : F-05, F-06, F-08 à F-10, F-27, F-37, F-47.
- Voir aussi : `docs/features/app.md`, `docs/features/notifications.md`, `docs/features/modes-et-etat.md`, `docs/features/live.md`, `docs/features/nom-et-https.md`, `docs/runbooks/tester-l-appairage.md`.
