# Fonction : le réseau autonome (Wi-Fi de configuration, réseaux enregistrés, câble)

Dernière vérification : 2026-12-27 · 9910ac5 ; parties du lot 10 : 2026-12-29 · 9ef174f

> **État** : écrit d'après le code de la branche `feat/11-autonomous-network` (lot 9, pas encore fusionnée). Le code a tourné en simulation sur un PC, dans les tests et, le 2026-12-27, **sur le Pi**, avec un iPhone. Le lieu inconnu, le redémarrage, le câble et la panne d'internet imitée marchent. Le livrable n'est essayé qu'en partie (`docs/plans/resultats-tests-prealables.md`, « Lot 9 », « Livrable »).

## Résumé

Le babyphone se branche n'importe où, sans écran ni SSH. Dans un lieu connu, il se connecte seul. Dans un lieu inconnu, il ouvre son propre Wi-Fi, le **Wi-Fi de configuration**, et une **page de configuration** permet de choisir le réseau du lieu. L'app garde les **réseaux enregistrés**, et le câble passe avant le Wi-Fi.

## Contexte

Avant le lot 9, un réseau s'ajoutait en SSH, par un câble branché à un ordinateur (`docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`). La radio du Pi est unique : pendant qu'il diffuse son Wi-Fi, il peut chercher les réseaux autour, mais il doit le fermer pour en rejoindre un. La conception et ses raisons : `docs/plans/2026-12-26-lot-9-reseau-design.md`.

Ce que le lot ne fait pas : allumer ou éteindre le Wi-Fi à la main depuis l'app, les Wi-Fi à page de connexion (hôtel) ou d'entreprise (802.1X : un identifiant en plus du mot de passe), l'appairage sur le Wi-Fi de configuration, l'outil qui prépare l'étiquette (lot 11).

## Architecture

```mermaid
flowchart TD
    TEL["Téléphone sur le Wi-Fi<br/>de configuration"]
    APP["App appairée"]
    subgraph Pi["Raspberry Pi"]
        NG["nginx"]
        subgraph WEB["marmotte-web"]
            API["/api/setup-wifi<br/>/api/networks"]
            NW["NetworkWatcher<br/>un tour toutes les 5 s"]
            DEC["decide<br/>fonction pure"]
        end
        CTL["NetworkControl<br/>nmcli sur le Pi, simulé sur PC"]
        NM["NetworkManager<br/>réseaux et mots de passe"]
        RUN["RUN_DIR/network.json"]
    end
    TEL -- "HTTP 10.42.0.1" --> NG
    APP -- "HTTPS" --> NG
    NG --> API
    API --> NW
    NW --> DEC
    NW --> RUN
    NW --> CTL
    CTL --> NM
```

*Le module `backend/marmotte/network/` porte tout. NetworkManager garde seul les réseaux et leurs mots de passe : rien en base, rien dans `DATA_DIR`.*

- **La tâche** (`NetworkWatcher`) est de la forme de celle de la caméra : elle suit le verrou de la boucle du web (`docs/features/live.md`). Web arrêté, le Wi-Fi de configuration ne s'ouvre pas.
- **Une opération à la fois** (essai, recherche, effacement) : une seconde demande est refusée (`network_busy`).
- **Mémoire** : `RUN_DIR/network.json` garde, pour le démarrage en cours, ce que la décision doit retenir si le web redémarre. `RUN_DIR` est le dossier d'exécution, en mémoire vive.
- **Sans le profil du Wi-Fi de configuration** (un « profil » est un réseau enregistré par NetworkManager), la tâche lit mais ne change rien : ni ajout, ni suppression, ni recherche, ni effacement par le bouton. Un Pi mal préparé reste joignable, un PC garde ses réseaux.

## Flux / Comportement

### La décision

À chaque tour, `decide` (`network/utils/decide.py`) rend une action : ne rien changer, ouvrir le Wi-Fi de configuration, chercher les réseaux connus, ou éteindre le Wi-Fi. « Connecté » veut dire que le câble ou un Wi-Fi connu a donné une **adresse** au Pi. La première règle qui s'applique gagne :

| # | Situation | Ce que fait le Pi |
|---|---|---|
| 1 | Le câble a internet depuis moins de 1 min | Ne change rien |
| 2 | Le câble a internet depuis 1 min | Éteint son Wi-Fi ; le Pi est « connecté » |
| 3 | Wi-Fi connu rejoint, et soit aucun câble, soit ce Wi-Fi a internet | Ne change rien ; le Pi est « connecté » |
| 4 | Wi-Fi rejoint, câble sans internet, test du Wi-Fi pas encore répondu | Attend |
| 5 | Wi-Fi de configuration ouvert | Le laisse ouvert. Le ferme pour chercher si personne n'y est depuis 5 min, ou si l'écran n'est pas touché depuis 10 min alors qu'une sieste ou une surveillance est en service, ou qu'un réseau enregistré est vu. **Jamais** tant que les recherches faites pendant l'émission ne voient aucun réseau enregistré |
| 6 | Le Wi-Fi de configuration alterne avec des recherches | Le rouvre après 60 s de recherche |
| 7 | Câble branché sans internet (dès l'allumage compris) | Ne change rien pendant 5 min, puis cherche les réseaux connus : la règle 6 prend la suite |
| 8 | Câble débranché après avoir servi, Wi-Fi éteint | Rallume le Wi-Fi et cherche tout de suite |
| 9 | Câble débranché après avoir servi, Wi-Fi allumé | Ne change rien pendant 5 min après la perte, puis ouvre le Wi-Fi de configuration |
| 10 | Le Pi a déjà été connecté depuis l'allumage | N'ouvre rien ; relance une recherche toutes les 2 min |
| 11 | Sinon | Ouvre le Wi-Fi de configuration 45 s après l'allumage |

« Après avoir servi » : le câble avait internet, ou était branché sans ; être « connecté » (règles 2 et 3) l'oublie. Une connexion en train de se faire donne 45 s de plus aux règles 6, 9 et 11. Trois cas ouvrent sans attendre : un réseau choisi sur le Wi-Fi de configuration échoue, un réseau choisi n'a pas internet alors que le câble branché n'en a pas non plus, le bouton efface les réseaux et le câble n'a pas internet.

```mermaid
stateDiagram-v2
    [*] --> Recherche
    Recherche --> Connecte : réseau connu ou câble
    Recherche --> Configuration : 45 s sans rien
    Configuration --> Recherche : personne 5 min, ou écran pas touché 10 min (en service ou réseau connu vu)
    Recherche --> Configuration : 60 s sans rien
    Configuration --> Essai : un réseau est choisi
    Essai --> Connecte : réussi
    Essai --> Configuration : échec
    Connecte --> Recherche : perte
```

*Une simplification du tableau : le câble a ses délais à lui.*

« Touché » veut dire un vrai geste (doigt, souris, clavier) sur l'app ou sur la page, signalé au plus une fois toutes les 30 s. Ouvrir la page ou la relire ne compte pas.

### La recherche sans fermer le Wi-Fi de configuration

Pendant que le Wi-Fi de configuration est ouvert, le Pi cherche les réseaux autour toutes les 60 s (la première fois 60 s après l'ouverture), sans le fermer. Le résultat (`known_seen`) décide de la règle 5 :

| La recherche | Le Pi ferme-t-il ensuite (personne 5 min, ou 10 min sans geste) ? |
|---|---|
| voit un réseau enregistré | Oui, en service ou non |
| voit d'autres réseaux, aucun enregistré (ou rien n'est enregistré), et aucun réseau masqué n'est enregistré | **Non**, il reste ouvert |
| échoue, ou ne voit aucun réseau enregistré alors qu'elle ne voit rien du tout ou qu'un réseau masqué est enregistré (il ne se montre jamais) | Oui si personne n'y est ; avec un téléphone, seulement en service : on ne peut rien dire |

La liste de la page ne bouge pas avec ces recherches-là : seulement avec celles que le parent demande (↻). Seule une liste vide (après un redémarrage du web) se remplit avec elles.

Un réseau enregistré visible mais dont le mot de passe a changé ferme donc le Wi-Fi de configuration environ une minute toutes les 11 minutes quand personne ne touche l'écran. De même avec un câble sans internet quand le Wi-Fi enregistré de la même box est à portée, et un parent qui regarde la vidéo sans toucher l'écran est alors coupé.

À chaque changement, le journal du web dit le nombre de téléphones comptés sur le Wi-Fi de configuration et ce que voient les recherches (`Setup Wi-Fi: …`), sans nom de réseau ni adresse.

### Le câble

- **Il a internet** : le Wi-Fi du Pi s'éteint au bout d'1 minute, et la route du câble reprend sa place.
- **Il perd internet** : après 5 minutes, le Pi rallume le Wi-Fi et essaie les réseaux connus qu'il voit, du plus fort au plus faible (30 s chacun, 2 min au plus), jusqu'à un qui donne internet. Aucun : le Wi-Fi de configuration s'ouvre 60 s plus tard, soit environ 6 à 7 minutes après la coupure.
- **Il est débranché** : le Wi-Fi revient tout de suite ; la page de configuration seulement après 5 minutes sans rien.
- **Le test d'internet** passe toutes les 30 s, sur le câble, et en Wi-Fi quand aucun câble n'a internet (seul depuis le lot 10 : sans câble, il ne touche pas aux routes). Il ouvre une connexion TCP (rien n'est envoyé) sur le port 443, **par l'interface testée** (`eth0` ou `wlan0`), vers des serveurs que Marmotte contacte déjà : l'API d'Infomaniak si une zone DNS est réglée, et les serveurs de notifications des appareils abonnés. Une seule réponse en 5 s suffit ; toutes les adresses d'un serveur sont essayées. Sans aucun serveur à essayer, le Pi considère qu'il a internet.
- **Sans internet** (lot 10) : après **3** tests ratés de suite sur la liaison utilisée (`INTERNET_LOST_TESTS`), donc 60 à 90 s, l'état porte `internet_lost` et l'app dit « Aucune alerte ne peut partir » / « Le babyphone n'a pas internet. », avec « Réseau : sans internet ». Un test réussi suffit à revenir, en 30 s environ. La Sieste n'est pas refusée. Un Wi-Fi qui coupe plus souvent que toutes les 60 s n'est jamais dit « sans internet » (le compte repart à chaque coupure) ; une recherche de réseaux ratée garde l'avertissement. Journal du web : `The internet is lost: no alert can leave`, puis `The internet is back`.
- **Route** : quand le Pi teste ou utilise le Wi-Fi à la place d'un câble sans internet, il demande à passer par le Wi-Fi en premier (la « route par défaut » est le chemin que prend tout ce qui sort).

### Choisir un réseau

```mermaid
sequenceDiagram
    participant T as Téléphone
    participant W as marmotte-web
    participant N as NetworkManager
    T->>W: POST /api/setup-wifi/join
    W-->>T: 202
    W->>N: 2 s plus tard, ferme le Wi-Fi, cherche, crée les profils
    W->>N: essaie 60 s au plus
    alt réussi
        W->>N: garde les profils, supprime les anciens du même nom
    else échec
        W->>N: supprime les nouveaux, rouvre le Wi-Fi
    end
```

*La réponse part avant la coupure du Wi-Fi.*

- **Échec** : mot de passe refusé, réseau introuvable, pas d'adresse, pas d'internet (câble sans internet seulement : le réseau reste alors enregistré), ou « la connexion a échoué ». Un réseau déjà enregistré qui marchait n'est jamais détruit par un mauvais mot de passe.
- **La page de configuration** dit ce qui est arrivé dans tous les cas, quand le Wi-Fi réapparaît.
- **L'app** ne le dit que tant que l'écran des Réglages reste ouvert. Elle attend que deux lectures disent la même chose pendant 10 s (`SETTLE_MS`) : cela suppose que le babyphone finit son test d'internet bien avant.
- **« Ajouter un réseau »** sur le Wi-Fi de configuration cherche à l'ouverture, comme ailleurs, sans fermer ce Wi-Fi ; la dernière liste est montrée pendant la recherche.

### Dans l'app

La section « Réseaux du babyphone » des Réglages : voir, ajouter, supprimer (`docs/features/app.md`). Hors du Wi-Fi de configuration, un ajout **enregistre** sans essayer. Sur le Wi-Fi de configuration, un bandeau le dit, la **Sieste est refusée** (`setup_network`), la Surveillance reste permise, et un appareil non appairé est renvoyé vers la page.

### Les profils

- Un réseau ajouté a **deux profils** : `marmotte <ssid> 5 GHz` (5 GHz seulement, préféré) et `marmotte <ssid>` (toutes bandes, en secours). `<ssid>` est le nom du réseau Wi-Fi.
- Un profil pas encore vérifié n'est jamais rejoint seul, et un web qui redémarre l'efface.
- La liste regroupe les profils par nom, ceux créés à la main compris. Le Wi-Fi de configuration n'y est pas.
- Réglages NetworkManager : priorité 10 pour le profil 5 GHz, 0 pour l'autre, qui est réessayé sans limite ; économie d'énergie du Wi-Fi coupée. Un réseau WPA3 seul reçoit `sae`, les autres `wpa-psk`.

### Le mot de passe

- **Accepté** : 8 à 63 octets (une lettre accentuée en compte deux : NetworkManager compte des octets), ou 64 chiffres hexadécimaux, sans caractère de contrôle. Il est pris tel quel, espaces compris.
- Il n'est ni journalisé, ni renvoyé par l'API, ni cité dans une erreur. La page et l'app l'envoient par une requête simple, que le cache de l'app ne garde pas.
- Sur le PC, il ne vit que dans la mémoire du web. Sur le Pi, NetworkManager le garde dans le profil. Il le reçoit par l'**entrée standard** de `nmcli connection edit`, jamais en argument (la liste des processus le montrerait).
- `nmcli` garde les lignes tapées dans un historique : il est placé dans un dossier privé de `RUN_DIR`, effacé aussitôt.
- Cette commande finit par 0 même quand elle n'a rien enregistré : le code cherche « Error: » dans sa sortie. Cette sortie répète le mot de passe, elle n'est donc jamais journalisée.

### Sur le Pi : ce que fait `nmcli`

`network/utils/nmcli.py` parle à NetworkManager par `nmcli`, et à la radio par `iw` (bande du réseau rejoint, téléphones présents sur le Wi-Fi de configuration).

- **Éteindre le Wi-Fi** : le web demande à NetworkManager de lâcher `wlan0` (`managed no`). Il n'a pas le droit de couper la radio (`nmcli radio`).
- **Passer par le Wi-Fi** : la priorité de la route du câble (`route-metric`, la plus petite gagne) passe à 700, derrière le Wi-Fi (600).
- **Droits** (règle polkit, `system/polkit/50-marmotte.rules` ; polkit décide qui peut donner un ordre) : `network-control`, `settings.modify.system`, `wifi.scan` et `wifi.share.protected` de NetworkManager, pour l'utilisateur de Marmotte.
- **Noms sur le Wi-Fi de configuration** : `/etc/NetworkManager/dnsmasq-shared.d/marmotte.conf`, lu par `dnsmasq` (le petit serveur qui répond aux noms). Trois lignes : `address=/#/10.42.0.1` (tout nom mène au babyphone), `local=/#/` et `no-resolv` (rien ne part vers internet par le câble, sinon de vraies réponses reviennent).
- **Préparation** : l'étape « réseau » de `prepare-pi.sh` installe `iw`, `dnsmasq-base` et ce fichier, règle le pays du Wi-Fi sur `FR` et allume la radio. La règle polkit est posée à l'étape des services.

### Le bouton de réinitialisation

Il efface le nid (`docs/features/appairage.md`) **puis tous les réseaux enregistrés**, sauf le Wi-Fi de configuration, avec ou sans nid. S'il y avait des appareils, le Pi attend le départ de leurs notifications « Le nid a été effacé », 20 s au plus. Le Wi-Fi de configuration s'ouvre ensuite, sauf si le câble a internet.

### L'état du réseau

`network` dans `GET /api/state` porte `status`, `link`, `ssid`, `band` (`2.4` ou `5`) et `internet_lost` (jamais vrai sur le Wi-Fi de configuration, sans liaison ou sans son profil).

| `link` | Sens | `status` |
|---|---|---|
| `ethernet` | Le câble porte le Pi | `ok` |
| `wifi` | Un Wi-Fi le porte | `ok` |
| `setup` | Wi-Fi de configuration ouvert, même câble branché | `failed` |
| `none` | Rien (ou pas encore lu) | `failed`, ou `unknown` avant la première lecture |

En 2,4 GHz, l'app prévient que l'image peut se figer.

## Configuration & Utilisation

Aucune variable nouvelle. Les valeurs sont des constantes de `network/constants.py`, sauf mention :

| Constante | Valeur |
|---|---|
| `SETUP_OPEN_AFTER_S`, `CONNECTING_GRACE_S` | 45 s, 45 s |
| `SETUP_OPEN_S`, `SEARCH_S`, `UNTOUCHED_S` | 300 s, 60 s, 600 s |
| `CABLE_ONLINE_S`, `CABLE_LOST_S`, `INTERNET_POLL_S` | 60 s, 300 s, 30 s |
| `JOIN_DELAY_S`, `JOIN_TIMEOUT_S` | 2 s, 60 s |
| `INTERNET_LOST_TESTS` | 3 |
| `KNOWN_TRY_S`, `KNOWN_TRIES_S`, `RETRY_KNOWN_S` | 30 s, 120 s, 120 s |
| `NETWORK_POLL_S`, `FAREWELL_S` | 5 s, 20 s |
| `SETUP_SEARCH_POLL_S` | 60 s |
| `SCAN_TIMEOUT_S`, `INTERNET_TIMEOUT_S` | 20 s, 5 s |
| `SETUP_ADDRESS` | `10.42.0.1` |
| `ETHERNET_INTERFACE`, `WIFI_INTERFACE` | `eth0`, `wlan0` |
| `PAGE_POLL_MS`, `SCAN_POLL_MS`, `TOUCH_EVERY_MS` (front, `src/network/`) | 5 s, 2 s, 30 s |

### Le Wi-Fi de configuration

Nom `Marmotte`, profil `marmotte-setup`, WPA2, 2,4 GHz sur le **canal 6** (fixe : laissé libre, le Pi avait pris le 13, que des téléphones achetés hors d'Europe ne voient pas), adresse `10.42.0.1`, jamais rejoint seul. Son mot de passe de 12 caractères est tiré au hasard et affiché **une seule fois**.

```bash
just setup-wifi                                    # du PC : mot de passe et QR code
just setup-wifi <hôte> <clé ssh> --replace         # mot de passe perdu : en tire un nouveau
```

À lancer par le câble ou le réseau de la maison, **jamais par le Wi-Fi du Pi** : la session serait coupée avant l'affichage. La recette lance `manage.py create_setup_wifi` sur le Pi.

### Les routes

| Route | Accès | Rôle |
|---|---|---|
| `GET /api/networks` | appairé | Réseaux enregistrés, réseau utilisé, essai en cours, dernier échec |
| `GET /api/networks/nearby` | appairé | Réseaux à portée, d'après la dernière recherche |
| `POST /api/networks/scan` | appairé | 202 : lance une recherche |
| `POST /api/networks/touch` | appairé | 204 : l'écran vient d'être touché |
| `POST /api/networks` | appairé | 202 `{"joining"}` : rejoindre (Wi-Fi de configuration ouvert), sinon enregistrer |
| `POST /api/networks/{id}/remove` | appairé | 204, ou 404 |
| `GET /api/setup-wifi` | page | Réseaux à portée, essai, dernier échec, adresse de l'app, fin du certificat |
| `POST /api/setup-wifi/scan`, `/join`, `/touch` | page | Comme ci-dessus |

Les quatre routes `/api/setup-wifi*` sont **publiques** (sans clé d'appareil), mais demandent : l'en-tête `X-Marmotte-Setup: 1`, posé par nginx sur le Wi-Fi de configuration seulement ; ce Wi-Fi ouvert ; et, pour une écriture, `Origin: http://10.42.0.1` (l'adresse de la page, que le navigateur ajoute). `GET /api/pairing` dit aussi `setup_open`.

Refus : `setup_wifi_closed` et `cross_site` (403), `network_busy`, `network_known`, `network_in_use` et `setup_network` (409), `network_unavailable` (503).

### La page de configuration, nginx et le pare-feu

- La page est une seconde entrée Vite (`frontend/wifi.html`, `frontend/src/wifi/`), sans routeur ni service worker, et hors du cache du service worker.
- **nginx, port 80** : une requête arrivée sur `10.42.0.1` reçoit la page, `/assets/` et `/api/setup-wifi` ; toute autre adresse est renvoyée vers `http://10.42.0.1/`. Sur un autre réseau, rien ne change. Le port 443 efface l'en-tête réservé.
- **Pare-feu** : rien de ce qui entre par `wlan0` n'est transmis plus loin (un téléphone sur ce Wi-Fi n'atteint pas la maison), et les ports 80 et 443 de `10.42.0.1` ne répondent que par `wlan0`. SSH n'est pas touché.

### Sur le PC (simulation)

`MARMOTTE_SIMULATION=true` remplace le réseau par des réseaux fictifs (`network/utils/simulated.py`) :

| Réseau | Comportement |
|---|---|
| `Maison` | Enregistré au départ ; là tant que `home-wifi` est `on` |
| `Livebox-1234` | Un seul bon mot de passe : `marmotte-test` |
| `Voisins` | Refuse tout mot de passe, en 2,4 GHz |
| `Cave` | Listé, mais introuvable à l'essai |
| `Café` | Ouvert, sans internet |
| `Bureau` | D'entreprise : grisé |

```bash
uv run python manage.py simulate show                 # dont cable, home wifi, setup phone, saved wifi
uv run python manage.py simulate cable unplugged      # ou online, offline
uv run python manage.py simulate home-wifi off        # ou on
uv run python manage.py simulate wifi-internet off    # ou on : internet par le Wi-Fi
uv run python manage.py simulate setup-phone on       # ou off : un téléphone sur le Wi-Fi de configuration
uv run python manage.py simulate reset-button
```

La page s'essaie avec `npm run dev`, à `http://localhost:5173/wifi.html` : Vite ajoute l'en-tête et l'origine à la place de nginx. Procédure : `docs/runbooks/tester-le-reseau.md`.

## Points d'attention

- **Essayé en partie sur le Pi** : pas de coupure de box pendant une Sieste, pas de réseau WPA3 seul, pas d'Android, entre autres (liste dans les résultats). Les tests de nginx ne tournent que dans la CI ou sur le Pi.
- **Un partage d'iPhone, allumé pendant que ce même iPhone était sur « Marmotte », n'a pas accepté le Pi** (2026-12-27, sur un iPhone, cause inconnue). Le Pi fait sa part : il voit le partage, ferme « Marmotte » après 10 min sans geste et essaie de le rejoindre ; toutes ses demandes de connexion ont été rejetées, avant même le mot de passe. **Éteindre puis rallumer le partage sur l'iPhone a suffi** : le Pi, relancé à la main en boucle, s'est ensuite connecté, sans autre changement. Conseil au parent, partage déjà enregistré : sur « Marmotte », allumer le partage avec « Maximiser la compatibilité », rester sur son écran et ne plus toucher à la page de « Marmotte ». Au bout d'environ 10 minutes, « Marmotte » se ferme et le babyphone essaie de rejoindre le partage. S'il n'y arrive pas (l'iPhone n'affiche aucune connexion au partage), éteindre puis rallumer le partage, ne pas revenir sur « Marmotte », rester sur l'écran du partage et attendre encore environ 6 minutes. **Pas essayé** : ce déroulé en entier, sans rien faire à la main sur le Pi ; quitter « Marmotte » avant d'allumer le partage ; choisir le partage depuis un autre appareil sur « Marmotte » (↻, l'écran « Partage de connexion » ouvert sur l'iPhone).
- **Un iPhone a une fois refusé « Marmotte »** (« connexion impossible ») avec le bon mot de passe, après le bouton. L'éteindre et le rallumer a suffi. Cause inconnue.
- **Sans le profil du Wi-Fi de configuration**, l'app lit les réseaux, mais ajouter, supprimer et chercher répondent 503 (`network_unavailable`).
- **Une box rallumée que la recherche ne verrait pas** pendant l'émission laisserait le Pi sur son Wi-Fi de configuration : à vérifier sur le Pi.
- **Un Pi débranché dans les 20 s** qui suivent le bouton peut garder ses Wi-Fi : tenir de nouveau le bouton les efface.
- **Tenir le bouton puis arrêter le web** : l'arrêt attend la fin de l'effacement.
- **Le bandeau** du Wi-Fi de configuration est caché par le live d'un téléphone tourné en paysage.
- **Un Wi-Fi connu sans internet**, sans câble, compte comme connecté : les alertes ne partent pas. Depuis le lot 10, l'app le dit ; aucune notification ne le peut (`docs/features/surveillance.md`).
- **Qui lit l'étiquette** peut faire changer le babyphone de réseau, mais n'obtient ni l'image ni le nid.
- **Un bug du réseau peut rendre le Pi injoignable en Wi-Fi** : le câble marche toujours, et le bouton efface les Wi-Fi.
- **Un Android en « DNS privé »** pourrait ne pas trouver le babyphone par son nom sur ce Wi-Fi : utiliser `http://10.42.0.1`.
- **La caméra peut se figer en 2,4 GHz** quand le lieu n'a que cela.
- **Le partage de connexion d'un iPhone** se cache quand personne n'y est relié : F-51 n'est pas déclarée tenue avant une Sieste d'une heure sur un partage, pas encore essayée.

## Tests & Vérification

```bash
cd backend && uv run pytest marmotte/network marmotte/status marmotte/nest -m "not hardware"
cd backend && uv run pytest -m hardware marmotte/network   # sur le Pi seulement
cd backend && uv run pytest marmotte/naming/tests/test_nginx.py   # vrai nginx : sur le Pi ou en CI
cd frontend && npx vitest --run
cd frontend && npm run build && npm run e2e                       # e2e/wifi.spec.ts, e2e/networks.spec.ts
```

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/network/utils/decide.py` | La décision, sans Django ni horloge |
| `backend/marmotte/network/utils/watcher.py` | La tâche et ses opérations |
| `backend/marmotte/network/utils/control.py` | L'interface vers le réseau |
| `backend/marmotte/network/utils/{nmcli,nmcli_output,command}.py` | Le réseau du Pi (`nmcli`, `iw`) |
| `backend/marmotte/network/utils/internet.py` | Le test d'internet |
| `backend/marmotte/network/utils/simulated.py` | Le réseau simulé du PC |
| `backend/marmotte/network/management/commands/create_setup_wifi.py` | La création du Wi-Fi de configuration |
| `justfile` (`setup-wifi`), `frontend/scripts/wifiQr.mjs` | La commande du PC et le QR code |
| `system/prepare-pi.sh`, `system/polkit/`, `system/networkmanager/` | La préparation du Pi, les droits, les noms |
| `backend/marmotte/network/utils/{memory,nearby,setup_auth}.py` | Mémoire, liste à portée, accès de la page |
| `backend/marmotte/network/views/` | Les routes |
| `backend/marmotte/status/runtime.py` | Création de la tâche, bouton |
| `frontend/src/wifi/` | La page de configuration |
| `frontend/src/components/network/`, `frontend/src/network/` | La liste, les mots de passe, les Réglages, le bandeau |
| `system/nginx/nginx.conf`, `system/nftables/nftables.conf` | La page sur `10.42.0.1`, le pare-feu |

## Références

- Issue : #11. Exigences : F-02, F-03, F-09, F-46, F-48 à F-51.
- Voir aussi : `docs/plans/2026-12-26-lot-9-reseau-design.md`, `docs/features/app.md`, `docs/features/appairage.md`, `docs/features/nom-et-https.md`, `docs/features/modes-et-etat.md`, `docs/runbooks/tester-le-reseau.md`.
