# Lot 9 : réseau autonome — design

> **Statut** : validé par l'auteur le 2026-12-26, avec deux changements demandés à cette occasion : « 10 minutes sans toucher l'écran » et « Le câble et internet ». Corrigé le même jour à la relecture du plan : voir « Corrections après la relecture du plan ». Issue : #11. Exigences : F-02, F-03, F-46, F-48 à F-51 (et F-09, étendue aux Wi-Fi). Décisions de départ : D13, D14, D69, D70 ; P3, P4, P46 à P50. Le plan d'exécution s'écrit après validation.

## Intention

Brancher le babyphone **n'importe où, sans écran, sans ordinateur et sans SSH** : chez les grands-parents, chez des amis, sur le partage de connexion d'un téléphone. Dans un lieu connu, il se connecte seul. Dans un lieu inconnu, il ouvre son propre Wi-Fi et une page permet de choisir le réseau du lieu. Depuis l'app, on prépare un lieu à l'avance.

Aujourd'hui, un nouveau réseau s'ajoute en SSH, par un câble branché à un ordinateur (`docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`).

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - le **Wi-Fi de configuration**, ouvert au démarrage quand aucun réseau connu ne répond, et qui **n'empêche jamais** de retrouver un réseau connu ;
  - la **page de configuration**, utilisable par un téléphone jamais appairé ;
  - dans l'app, la **liste des réseaux** : voir, ajouter, supprimer ;
  - l'app utilisable sur le Wi-Fi de configuration (F-50) ;
  - une **sieste complète sur un partage de connexion** (F-51), malgré les coupures relevées le 2026-12-25 ;
  - le **bouton de réinitialisation** efface aussi les Wi-Fi ;
  - **le câble d'abord** : le Wi-Fi du Pi s'éteint quand le câble porte internet, et revient quand il ne le porte plus ;
  - le web, la détection et les notifications **démarrent avec le Pi** et se relancent seuls : sans cela, le Wi-Fi de configuration ne s'ouvrirait jamais dans un lieu inconnu ;
  - l'état réel du réseau, à la place du réseau « supposé bon » (`AssumedNetworkProbe`).
- **Non-objectifs** :
  - allumer ou éteindre le Wi-Fi **à la main** depuis l'app (reste de l'entrée 41 du backlog) : lot « Administration » (#54) ;
  - les Wi-Fi à page de connexion (hôtel) ou à identifiant (entreprise) : on passe par un partage de connexion ;
  - l'**appairage sur le Wi-Fi de configuration**, que le lot 8 renvoyait ici : on choisit d'abord le Wi-Fi du lieu, puis on installe l'app et on appaire, puisque les notifications demandent internet ;
  - regarder le bébé sur le Wi-Fi de configuration : il sert à choisir un réseau, le live n'y est pas garanti ;
  - l'outil qui prépare la carte SD et imprime l'étiquette (F-01), l'image du système, les mises à jour, et le durcissement des services (utilisateur dédié, droits réduits) : lot 11 ;
  - vérifier qu'un **Wi-Fi seul** a internet : le test sert à la règle du câble, et ne contacte aucun nouveau serveur (D11) ;
  - le style et les textes définitifs : lot 12 ; l'essai sur un vrai Android : lot 13.
- **Anti-objectifs** :
  - un babyphone resté sur son propre Wi-Fi **toute une nuit** alors que la box est revenue ;
  - un parent coupé en pleine saisie du mot de passe ;
  - un mot de passe mal tapé qui **détruit** un réseau enregistré qui marchait ;
  - un mot de passe Wi-Fi dans un journal, une ligne de commande, une réponse de l'API ou le dépôt ;
  - une page de configuration refusée parce que le certificat a expiré.

## Contraintes

- **Une seule radio** : le Pi diffuse son Wi-Fi ou en cherche un autre. Faire les deux à la fois est possible en théorie, mais des plantages de la puce sont signalés sous Trixie, sur un Pi 5, avec le micrologiciel qu'a aussi le Pi de développement (7.45.265, [raspberrypi/linux#7092](https://github.com/raspberrypi/linux/issues/7092)).
- NetworkManager (1.52 sous Trixie) ne cherche **jamais seul** pendant qu'il diffuse un Wi-Fi ; il accepte une recherche **demandée**, en prévenant qu'elle peut gêner les téléphones connectés.
- **Le 2,4 GHz fige la caméra** quand le Pi émet beaucoup (entrée 39 du backlog) ; pas le 5 GHz. Les alertes ne sont pas touchées.
- Sur le Wi-Fi de configuration, il n'y a pas internet : pas de notifications, pas de mise à l'heure, pas de renouvellement du certificat.
- Un navigateur n'envoie `Sec-Fetch-Site` qu'en HTTPS : la protection de l'API (`require_same_origin`) refuserait toute écriture d'une page en HTTP.
- nginx ferme sans réponse toute requête du port 80 qui ne porte pas le nom du babyphone : la page ne s'ouvrirait pas.
- nginx n'accepte que `GET`, `HEAD`, `POST` et `PATCH`.
- Un iPhone cache son partage de connexion quand aucun appareil n'y est relié et que son écran « Partage de connexion » est fermé.
- Python ne pilote rien en root ; sans règle, NetworkManager refuse les ordres du web.

## Approches

### Qui pilote le réseau, et d'où vient la page

| | Pour | Contre |
|---|---|---|
| **1. Une tâche de `marmotte-web`, et une page légère à part (retenu par l'auteur)** | Même forme que le nom, la caméra et le bouton ; peu de code ; la même liste dans la page et dans l'app | Le web reçoit le droit de piloter le réseau ; web arrêté, le Wi-Fi de configuration ne s'ouvre pas |
| 2. Un service `marmotte-network` à part | Lui seul a ce droit ; suit D82 | Un dialogue entre deux programmes à écrire ; web arrêté, ni la page ni l'app ne répondent de toute façon |
| 3. Une tâche du web, et un écran de l'app en HTTPS comme page | Aucune page de plus | Refusée quand le certificat a expiré, donc après un long rangement : le babyphone ne pourrait plus retrouver internet pour le renouveler |

Écartés d'emblée : comitup et wifi-connect (D69) ; laisser NetworkManager ouvrir seul le Wi-Fi de configuration comme réseau de dernier choix (il ne le refermerait jamais pour chercher).

### Quand fermer le Wi-Fi de configuration

| | Pour | Contre |
|---|---|---|
| **Alterner entre diffuser et chercher (retenu par l'auteur)** | Une box lente à redémarrer est retrouvée seule | Le Wi-Fi disparaît par moments |
| Ne jamais l'ouvrir si une sieste était en cours | Le plus sûr la nuit | Bloqué dans un nouveau lieu si l'on a débranché sans « Terminer la sieste » |
| L'ouvrir et le garder (règle d'origine, P48) | Le plus simple | Après une coupure de courant la nuit, plus aucune alerte jusqu'au matin |

## Décisions de l'auteur (2026-12-26)

À consigner au journal des décisions après validation ; la première amende P48.

1. **Alterner**, et garder le Wi-Fi ouvert tant qu'un téléphone y est connecté.
2. **Exception de 10 minutes** : si une sieste ou une surveillance est en service et que personne n'a **touché l'écran** de l'app ni de la page depuis 10 minutes, le Wi-Fi se ferme quand même le temps d'une recherche. (D'abord « plus affichée depuis 10 minutes » ; changé à la validation : le live garde l'écran allumé, donc l'app affichée, toute la nuit.)
3. **Tous les appareils du nid** ajoutent et suppriment des réseaux.
4. **Le bouton caché efface aussi les Wi-Fi.**
5. **La liste** ressemble à celle d'un iPhone : pas de puce devant les noms, le mot de passe demandé après avoir touché un réseau, du plus fort au plus faible avec une icône, les réseaux enregistrés signalés, les détails de `nmcli` à portée.
6. **Approche 1.**
7. **Le démarrage automatique des trois programmes** passe du lot 11 au lot 9, dans une forme simple (contre un démarrage provisoire, et contre le report de deux essais au lot 11).
8. **Le QR code** se dessine avec `uqr`, déjà dans le front : pas de nouvelle bibliothèque.
9. **Le câble** (demandé à la validation) : quand il est branché et fournit bien internet, le Wi-Fi du Pi se coupe. Si internet est perdu par le câble et ne revient pas seul en 5 minutes, le Wi-Fi et la page de configuration reviennent.

## Vue d'ensemble

```mermaid
flowchart LR
    TEL["Téléphone sur le<br/>Wi-Fi de configuration"]
    APP["App appairée"]
    subgraph Pi
        NGINX["nginx"]
        WEB["marmotte-web<br/>tâche du réseau"]
        NM["NetworkManager<br/>réseaux et mots de passe"]
    end
    BOX["Box ou partage<br/>de connexion"]
    TEL -- "HTTP, 10.42.0.1<br/>page de configuration" --> NGINX
    APP -- "HTTPS, nom du babyphone" --> NGINX
    NGINX --> WEB
    WEB -- "nmcli" --> NM
    NM --> BOX
```

Un module `marmotte/network/` porte la tâche, l'interface vers NetworkManager (réelle et simulée) et les routes. **NetworkManager garde seul les réseaux et leurs mots de passe** : rien en base, rien dans `DATA_DIR`.

## Le Wi-Fi de configuration

### Quand il s'ouvre

« Connecté » veut dire : le câble ou un Wi-Fi connu donne au Pi une adresse IPv4 locale ou une adresse IPv6 globale (les règles de `common/local_address.py`). Un câble sans adresse, branché droit sur un ordinateur, ne compte pas.

1. **45 s** après l'allumage sans être connecté, le Pi ouvre son Wi-Fi. Si une connexion est en train de se faire à cet instant, il attend son issue, 45 s de plus au maximum. Une box que le Pi commence à rejoindre pendant la recherche faite juste avant d'ouvrir a droit au même délai.
2. Dès que le Pi a été connecté **une fois** depuis l'allumage, une coupure du Wi-Fi n'ouvre plus rien : NetworkManager retente les réseaux connus (F-46), et le web relance lui-même la connexion toutes les 2 minutes tant qu'elle manque. Un redémarrage du web ne l'oublie pas : c'est noté dans `RUN_DIR` avec l'identifiant du démarrage, de même que **la règle du câble en cours** et l'instant de la perte. Sans cela, un web relancé juste après un câble débranché appliquerait la règle 2, et le Wi-Fi de configuration ne s'ouvrirait jamais.
3. Trois cas l'ouvrent sans attendre, même après une connexion : l'échec d'un réseau choisi sur ce Wi-Fi (sauf si le Pi vient d'en rejoindre un autre, connu), un réseau choisi qui n'a pas internet alors que le câble branché n'en a pas non plus, et le bouton de réinitialisation quand le câble n'a pas internet.
4. **Le câble a perdu internet, ou a été débranché, et rien ne l'a remplacé en 5 minutes** : voir « Le câble et internet ».

### Quand il se ferme

| Situation | Ce que fait le Pi |
|---|---|
| Personne n'y est connecté depuis 5 minutes | Fermé 60 s pour chercher, puis rouvert 5 minutes, et ainsi de suite |
| Un téléphone connecté, rien en service | Reste ouvert, sans limite. *Amendé le 27 décembre 2026* : sauf si les recherches voient un réseau enregistré et que l'écran n'est pas touché depuis 10 minutes ; il est alors fermé 60 s pour chercher |
| Un téléphone connecté, sieste, compte à rebours ou surveillance en service, écran de l'app ou de la page touché il y a moins de 10 minutes | Reste ouvert |
| Le même, écran pas touché depuis 10 minutes (ou depuis l'ouverture) | Fermé 60 s pour chercher, puis rouvert si rien n'est trouvé |
| Le câble a internet depuis 1 minute | Fermé, téléphone connecté ou non, et le Wi-Fi du Pi s'éteint |
| Un réseau est choisi | Fermé le temps de l'essayer |

- **« Touché »** : à chaque geste (doigt, souris, clavier), et au plus une fois toutes les 30 s, l'app sur le Wi-Fi de configuration et la page le signalent par une route à elles. Le web note l'instant. **Seul un vrai geste compte** : ni l'ouverture de la page, que le téléphone peut faire seul en rejoignant ce Wi-Fi, ni les lectures périodiques, ni le flux d'état, que l'app garde ouvert en arrière-plan.
- **Pourquoi l'exception** : un téléphone rejoint seul un Wi-Fi qu'il a déjà connu. Sans elle, l'iPhone d'un parent endormi garderait le Pi sur son propre Wi-Fi.
- **Si l'essai sur le Pi montre qu'une recherche demandée ne coupe pas les téléphones**, le Pi cherche une fois par minute sans fermer, et ne ferme que s'il **voit** un réseau connu, sous les mêmes conditions que le tableau. L'alternance reste pour un réseau masqué, qu'une recherche ne montre pas.
- Les durées sont des constantes nommées, à régler sur le Pi, mesurées avec une horloge qui ne recule pas.

### Le câble et internet

**Le câble a internet** depuis 1 minute : le Wi-Fi du Pi s'éteint, celui de configuration comme celui qui rejoint les réseaux connus. La caméra n'est plus gênée par la radio (entrées 39 et 41 du backlog).

**Câble débranché, ou sans adresse** :

1. Le Wi-Fi revient **tout de suite**, pour chercher les réseaux connus.
2. Un réseau connu est rejoint : il compte **sans test d'internet**, la règle du câble est oubliée, et une coupure de ce Wi-Fi suit la règle 2 ci-dessus.
3. Toujours pas connecté 5 minutes après la perte : le Wi-Fi de configuration s'ouvre, avec les règles d'alternance ci-dessus.

**Câble branché, internet coupé** :

1. Le Pi attend 5 minutes, puis rallume le Wi-Fi et cherche les réseaux connus.
2. Il essaie ceux qu'il voit **l'un après l'autre**, du plus fort au plus faible, jusqu'à un qui donne internet : il le garde, et les alertes passent par lui. Laissé seul, NetworkManager s'arrêterait au premier, souvent le Wi-Fi de la box en panne, sans jamais essayer un partage de connexion allumé à côté. Chaque réseau a 30 s, l'ensemble 2 minutes au plus.
3. Aucun n'en donne : le Wi-Fi de configuration s'ouvre, avec les règles d'alternance ci-dessus. Chaque recherche suivante refait l'essai du point 2 : seul un réseau qui donne internet empêche la réouverture.

**Internet revient par le câble** : au bout d'1 minute sans interruption, le Wi-Fi s'éteint de nouveau.

- **Un Wi-Fi qui a remplacé le câble** repart de zéro : s'il perd internet à son tour, les 5 minutes se comptent depuis cette perte. Un seul test raté ne coupe donc pas un partage de connexion qui marche.
- **Un internet qui va et vient** : les 5 minutes ne repartent de zéro qu'après 1 minute d'internet sans interruption. Sinon, une box qui répond un instant de temps en temps empêcherait le Wi-Fi de revenir.
- **Un réseau choisi par le parent, câble branché sans internet** : le test se fait aussitôt, avant toute autre décision. Sans internet, le Wi-Fi de configuration rouvre, et la page dit « ce réseau n'a pas internet » ; le réseau reste enregistré.
- **Un câble qui n'a jamais eu internet** suit la même règle, les 5 minutes comptées depuis qu'il a une adresse.
- **Le test** : ouvrir une connexion, par le câble, vers l'un des serveurs que Marmotte **contacte déjà** (Infomaniak, et les serveurs de notifications des appareils du nid), sans rien lui envoyer. Un seul qui répond suffit : une panne d'Infomaniak ne doit pas passer pour une coupure. Sans aucun serveur à tester (nid neuf, pas de nom chez Infomaniak), le câble est tenu pour bon. Toutes les 30 s, et seulement quand un câble est branché. Le même test, par le Wi-Fi, dit si un réseau connu donne internet dans ce cas. La route du câble passe derrière celle du Wi-Fi dès le premier de ces tests, et y reste jusqu'à ce que le câble ait de nouveau internet depuis 1 minute ; le nom du babyphone suit (`read_ipv4` lit la route par défaut).
- **L'extinction ne survit jamais à un redémarrage** : un babyphone débranché de la maison doit retrouver le Wi-Fi des grands-parents. NetworkManager et systemd retiennent tous deux l'état de la radio (`nmcli radio wifi off`) : on retire plutôt l'interface à NetworkManager, réglage qui s'oublie seul. Le web la rend aussi à chaque démarrage, avant tout autre choix.
- **Chercher les réseaux depuis l'app**, sur le câble, rallume le Wi-Fi le temps de la recherche (20 s au plus), sans rejoindre de réseau. L'image peut se figer un instant.
- **Ce que voit le parent** pendant une panne d'internet à la maison : au bout d'une minute, son téléphone ne trouve déjà plus le babyphone par son nom (limite connue du lot 7). Le Wi-Fi de configuration, en 2,4 GHz, ne lui retire donc pas une image qu'il aurait encore.

### Ses réglages

- Nom **`Marmotte`**, WPA2, 2,4 GHz (portée et compatibilité ; le live n'y est pas un but), adresse fixe `10.42.0.1/24`, mode « partagé » de NetworkManager, qui distribue les adresses.
- Son profil n'est jamais lancé par NetworkManager lui-même (`autoconnect no`), et n'apparaît jamais dans la liste des réseaux.
- **Tous les noms répondent `10.42.0.1`** : un fichier dans `/etc/NetworkManager/dnsmasq-shared.d/`, avec une seule ligne `address=/#/10.42.0.1` (*amendé le 2026-12-26, essais sur le Pi* : trois lignes, `address=/#/10.42.0.1`, `local=/#/` et `no-resolv`). C'est ce qui ouvre la page seule sur le téléphone, et ce qui fait marcher l'app par son nom (P50).
- **Mot de passe** : 12 caractères tirés de l'alphabet des codes de l'étiquette. Une commande provisoire, `manage.py create_setup_wifi`, crée le profil et affiche une seule fois le nom, le mot de passe et l'adresse `http://10.42.0.1` ; `--replace` en fait un neuf. Du PC, `just setup-wifi` la lance sur le Pi et dessine en plus le **QR code** dans le terminal, avec `uqr` (le Pi n'a pas Node). Le mot de passe passe de l'une à l'autre par l'entrée standard. L'outil du lot 11 prendra la suite.
- Sans ce profil, le Pi n'ouvre rien et le journalise ; il cherche les réseaux connus, comme aujourd'hui. Il ne change alors rien d'autre au réseau : ni règle du câble, ni ajout, ni suppression, ni effacement par le bouton. Un Pi mal préparé reste joignable, et un PC sous Linux garde ses réseaux.

## La page de configuration

Servie en **HTTP** sur `10.42.0.1`, à un téléphone qui n'est peut-être pas appairé. Le mot de passe de l'étiquette protège déjà ce Wi-Fi, et la page ne donne accès à rien d'autre qu'au choix du réseau.

```
Choisis le Wi-Fi du lieu                 ↻

Papi et Mamie                 🔒 ▂▄▆█  ⓘ
Enregistré · 5 GHz
Livebox-1234                  🔒 ▂▄▆   ⓘ
5 GHz
Voisins                       🔒 ▂▄    ⓘ
2,4 GHz · l'image peut se figer
Autre réseau…
```

```
           Livebox-1234
Mot de passe [                ] (voir)
   Annuler              Rejoindre
```

- **Une ligne par nom de réseau** : les bornes de même nom sont regroupées, avec le meilleur signal. La ligne dit « 5 GHz » dès qu'une borne l'offre.
- **Tri** par signal décroissant ; quatre barres, aux seuils de `nmcli` (plus de 80, 55, 30 et 5 %). L'icône a un texte pour les lecteurs d'écran.
- **Toucher un réseau** : enregistré, il est essayé tout de suite ; ouvert, aussi ; sinon, le mot de passe est demandé. Un réseau enregistré dont le mot de passe est refusé le redemande.
- **ⓘ** : signal en %, canal, débit, sécurité.
- **↻** : relance la recherche, en prévenant que le Wi-Fi peut se couper un instant. La première liste est prise **juste avant** l'ouverture du Wi-Fi.
- **« Autre réseau… »** : nom, sécurité et mot de passe à la main, pour un réseau masqué. Pour un iPhone, la page conseille d'ouvrir l'écran « Partage de connexion » et de choisir dans la liste : l'apostrophe des noms d'iPhone (’) se tape mal.
- Un réseau d'entreprise (802.1X) est listé, grisé, avec sa raison.
- La page se relit toutes les 5 s tant qu'elle est visible, sans lancer de recherche.
- La page montre les réseaux enregistrés **à portée**, jamais les autres, ni le nid, ni l'image, ni un mot de passe.

### Après le choix

1. Le Pi répond au téléphone, et la page affiche :

   > Le babyphone rejoint « Livebox-1234 », son Wi-Fi va disparaître. Remets ton téléphone sur ce réseau, puis ouvre Marmotte dans 2 minutes environ. Si le Wi-Fi du babyphone réapparaît, reviens ici : la page dira pourquoi.

   Elle donne aussi l'**adresse de l'app**, à ouvrir dans Safari ou Chrome pour une première installation. Si le certificat a expiré, elle dit que l'app demandera quelques minutes de plus. C'est l'**horloge du téléphone** qui en juge, d'après la date de fin que donne le Pi : la sienne est fausse sans internet, surtout après un long rangement.
2. Environ 2 s plus tard, le Pi ferme son Wi-Fi et essaie le réseau, **60 s** au plus.
3. **Réussi** : l'un des profils essayés (les deux qui viennent d'être créés, ou ceux déjà enregistrés si aucun mot de passe n'a été tapé) est lui-même actif et a reçu une adresse ; une connexion par le câble, ou par un ancien profil du même nom, ne compte pas. Le réseau est gardé. Si un mot de passe vient d'être tapé, ses nouveaux profils **remplacent tous les anciens du même nom**, supprimés seulement à ce moment : sinon, le Pi pourrait réessayer l'ancien mot de passe au prochain allumage. L'absence d'internet n'est pas un échec : le réseau est gardé de la même façon, et seul le cas du câble branché rouvre le Wi-Fi de configuration (« Le câble et internet »). `NameWatcher` met le nom à jour (environ 2 minutes, mesuré au lot 7). Le certificat se renouvelle quand l'horloge du Pi se remet à l'heure : `marmotte-certbot.timer` gagne `OnClockChange=yes`. Sans cela, certbot, lancé 2 minutes après l'allumage avec une horloge en retard, pourrait ne rien trouver à renouveler et ne réessayer que 12 heures plus tard.
4. **Échoué** : ce qui vient d'être créé est supprimé, un réseau déjà enregistré sous ce nom est **gardé tel quel**, et le Wi-Fi rouvre, sauf si le Pi vient de rejoindre un autre réseau connu. La page dit pourquoi : mot de passe refusé, réseau introuvable, pas d'adresse reçue, ou « la connexion a échoué ».

### Comment elle est faite

- Une **seconde entrée Vite**, `wifi.html`, dans le même dossier construit : ni routeur, ni flux d'état, ni service worker. Elle partage avec l'app la liste et la demande de mot de passe. Elle n'est **pas** dans le cache du service worker.
- **nginx**, port 80 : une requête arrivée sur `10.42.0.1` reçoit la page, les fichiers de `/assets/` et le relais de `/api/setup-wifi` ; toute autre adresse (les pages de test d'Apple et de Google) est redirigée vers `http://10.42.0.1/`. Sur tout autre réseau, rien ne change : connexion fermée.
- nginx pose un en-tête réservé sur ce relais, et l'efface partout ailleurs. Les routes de la page refusent une demande sans lui, ou quand le Wi-Fi de configuration n'est pas ouvert.
- **Origine** : les **écritures** de la page (`POST`) exigent `Origin: http://10.42.0.1`, à la place de `Sec-Fetch-Site`. Les lectures n'exigent rien de tel, comme dans `require_same_origin` : un navigateur n'envoie pas `Origin` quand une page lit sa propre adresse.

## Dans l'app

Une section des Réglages :

```
Réseaux du babyphone
  Maison                  connecté · 5 GHz
  Papi et Mamie           enregistré      [Supprimer]
  iPhone de Paul          enregistré      [Supprimer]
  [ Ajouter un réseau ]
```

- **« Ajouter un réseau »** ouvre la même liste que la page.
- **Hors du Wi-Fi de configuration**, l'app **enregistre** sans changer de réseau. Elle dit qu'un mot de passe faux ne se verra que sur place. Sur le câble, le réseau ajouté servira quand le Wi-Fi reviendra.
- **Sur le Wi-Fi de configuration**, choisir un réseau le fait rejoindre tout de suite, comme sur la page (F-50).
- **Un réseau déjà enregistré ne se remplace pas** hors du Wi-Fi de configuration (`network_known`) : le nouveau mot de passe ne pourrait pas être vérifié, et l'ancien serait perdu. Pour en changer, on supprime le réseau, puis on l'ajoute.
- **Le réseau utilisé ne se supprime pas** (`network_in_use`) ; le bouton est absent et la raison est dite.
- **Supprimer** demande une confirmation.
- **Sur le Wi-Fi de configuration**, un bandeau dit « Le babyphone est sur son propre Wi-Fi : aucune alerte ne peut partir. Choisis un réseau. » **La Sieste ne se lance pas** (nouveau code `setup_network`, aussi dans `sieste_blocked_by`). Une Sieste déjà en service continue : elle reprendra ses envois avec le réseau. La Surveillance reste permise.
- **Un appareil non appairé** qui ouvre l'app sur le Wi-Fi de configuration voit « Choisis d'abord le Wi-Fi du lieu », avec un lien vers la page, à la place de l'appairage. `GET /api/pairing` le lui dit.
- **En 2,4 GHz**, la ligne du réseau et l'écran d'état préviennent que l'image peut se figer.

## Les réseaux enregistrés

- **5 GHz préféré, 2,4 GHz en secours** : chaque réseau ajouté crée **deux profils** du même nom de réseau, l'un limité au 5 GHz avec une priorité plus haute, l'autre sans limite. Les alertes passent avant l'image : un 5 GHz hors de portée ne doit jamais empêcher la connexion.
- Le profil 5 GHz garde le nombre d'essais par défaut (4, puis une pause) : sans fin, il empêcherait le secours de prendre la main. Le profil de secours essaie **sans fin**, sauf dans un cas : NetworkManager bloque un réseau dont la connexion casse pendant l'échange de clés, parce qu'il croit le mot de passe faux. Seul un ordre de connexion explicite le débloque : c'est ce que fait le web toutes les 2 minutes, et à chaque recherche.
- **Économie d'énergie du Wi-Fi coupée** sur tous ces profils : c'est l'un des suspects des coupures sur le partage de connexion.
- La liste regroupe les profils **par nom de réseau**, ceux créés à la main compris ; supprimer un réseau supprime tous ses profils. Le câble et le Wi-Fi de configuration ne sont jamais touchés.
- **Le mot de passe** ne passe jamais en argument d'une commande (tout programme du Pi pourrait le lire) : par l'entrée standard, ou par un fichier privé de `RUN_DIR` effacé aussitôt. Il n'est ni journalisé, ni renvoyé, ni cité dans une erreur.

## Le partage de connexion (F-51)

Le journal du 2026-12-25 montre la perte du Wi-Fi de l'iPhone, puis « réseau introuvable » 15 s plus tard, et aucun retour pendant les 3 minutes suivantes. Cause non établie. Deux effets se cumulent sans doute : une coupure brève, puis l'iPhone qui cache son partage puisque plus personne n'y est relié.

Le lot applique les réglages ci-dessus (5 GHz, économie d'énergie coupée, essais sans fin), puis **mesure** : une heure de sieste sur le partage, et une coupure provoquée. Si le Pi ne revient toujours pas seul, le constat est documenté et dit au parent (« ouvre l'écran Partage de connexion »), avec une entrée au backlog. Ce résultat ne bloque pas le reste du lot, mais F-51 n'est pas déclarée tenue.

## Le bouton de réinitialisation

- Il efface aussi **tous les Wi-Fi enregistrés**, sauf le profil du Wi-Fi de configuration, imprimé sur l'étiquette.
- **Les appareils sont prévenus d'abord** : les Wi-Fi ne sont effacés que quand les notifications « Le nid a été effacé » sont parties, ou au bout de 20 s.
- **Sans nid**, le bouton efface quand même les Wi-Fi (aujourd'hui, il ne fait rien dans ce cas).
- Le Wi-Fi de configuration s'ouvre ensuite, sauf si le câble a internet. En maintenance, le bouton reste ignoré, **avec ou sans nid** : aujourd'hui, `reset_nest` sort avant ce contrôle quand il n'y a pas de nid, l'ordre est donc à inverser.

## L'état du réseau

`network` dans l'état du babyphone gagne, à côté de `status` : la liaison (`ethernet`, `wifi`, `setup`, `none`), le nom du réseau et la bande. La liaison vaut `setup` dès que le Wi-Fi de configuration est ouvert, même câble branché : la Sieste est alors refusée, puisqu'aucune alerte ne partirait. `status` vaut `ok` quand le Pi est connecté et que ce Wi-Fi est fermé, `failed` sinon, `unknown` tant que la tâche n'a rien lu.

- L'attente du démarrage (2 min au plus) devient réelle pour le réseau ; son plafond ne change pas, donc une Sieste reprend même sans réseau.
- Rien à changer dans `NameWatcher` : sur le Wi-Fi de configuration, le Pi n'a pas de route vers l'extérieur, donc pas d'adresse à publier ni de fausse notification. À confirmer sur le Pi.

## Le démarrage automatique

Trois unités systemd, `marmotte-web`, `marmotte-detection` et `marmotte-notifications`, dans `system/`, installées et activées par `prepare-pi.sh`.

- **Elles n'attendent pas le réseau** (`After=NetworkManager.service`, jamais `network-online.target`) : dans un lieu inconnu, il n'y en a pas, et le web doit justement ouvrir le Wi-Fi de configuration à 45 s.
- **Même utilisateur** qu'aujourd'hui, celui de `just deploy`, et les programmes du `.venv`, sans `uv run`, qui pourrait vouloir internet.
- **Relancées sans fin** quand elles s'arrêtent, avec une courte pause (`Restart=always`, sans limite de tentatives) : la détection et les notifications refusent de démarrer tant qu'une migration manque.
- **Un seul dossier d'exécution en mémoire vive**, `/run/marmotte`, recréé à chaque allumage par une ligne de `tmpfiles.d`. `RUN_DIR` le prend par défaut **dès qu'il existe** : un programme lancé à la main lit et écrit donc au même endroit que les services, sans variable à poser (entrée 19 du backlog). Sur un PC, rien ne change.
- **Le délai d'arrêt par défaut** (90 s) laisse la détection finir ses envois : entrée 15 du backlog.
- **`just deploy`** arrête les trois services avant d'envoyer le back, puis les relance après les migrations, même si le déploiement échoue en route. Il dit si l'un d'eux ne reste pas actif.
- **L'ordre reste `just prepare-pi`, puis `just deploy`.** Tant que le back n'est pas déployé, systemd passe les unités sans erreur (`ConditionPathExists=` sur le Python du `.venv`) ; le premier déploiement les lance. Si les unités manquent, sur un Pi préparé avant ce lot, `just deploy` s'arrête avant de construire et dit de lancer `just prepare-pi`, comme il le fait déjà pour `/srv/marmotte/frontend`.
- **Lancer un programme à la main** pour un essai demande d'arrêter d'abord son service ; les runbooks le disent.

## Droits et préparation du Pi

`prepare-pi.sh` gagne une étape, relançable :

- une **règle polkit** qui donne à l'utilisateur de Marmotte, et à lui seul, le contrôle du réseau, la modification des profils, la recherche et le partage protégé. La coupure de la radio (`nmcli radio`) n'en fait pas partie : l'extinction n'en a pas besoin. Une seconde lui permet de démarrer, arrêter et relancer **les trois services de Marmotte, et eux seuls**, pour que `just deploy` ne demande pas de mot de passe ;
- les trois unités systemd, et la ligne de `tmpfiles.d` ;
- le fichier de `dnsmasq-shared.d` ;
- le **pays du Wi-Fi** (`FR`), sans lequel la radio est bloquée ;
- `dnsmasq-base` et `iw` (qui lit les téléphones connectés), s'ils manquent ;
- la radio rallumée (`nmcli radio wifi on`), si quelqu'un l'avait coupée à la main : le web n'en a pas le droit.

Le pare-feu admet déjà `10.42.0.0/24`, une adresse privée. Il gagne deux règles : rien de ce qui entre par le Wi-Fi du Pi n'est transmis plus loin, et `10.42.0.1` ne répond en HTTP que par ce Wi-Fi. Le mode « partagé » fait en effet du Pi un routeur : câble branché, qui a lu l'étiquette atteindrait sinon la box et les appareils de la maison.

## Sur le PC

- NetworkManager est derrière une interface Python, avec une version simulée (P63) : des réseaux fictifs, un mot de passe toujours refusé, un réseau introuvable. C'est elle qui tourne sur un Mac.
- `manage.py simulate` permet de passer de la box au Wi-Fi de configuration, et d'y connecter un téléphone fictif.
- La décision d'ouvrir ou de fermer est une **fonction pure** (instant, connexion, internet par le câble, téléphones, service, dernier geste), testée sans attendre.

## Routes ajoutées

| Route | Accès | Rôle |
|---|---|---|
| `GET /api/networks` | appairé | réseaux enregistrés, réseau utilisé |
| `GET /api/networks/nearby` | appairé | réseaux à portée, d'après la dernière recherche |
| `POST /api/networks/scan` | appairé | relancer la recherche, sans en attendre la fin (20 s, plus que le délai de l'app) |
| `POST /api/networks/touch` | appairé | dire que l'écran vient d'être touché |
| `POST /api/networks` | appairé | enregistrer ; rejoindre sur le Wi-Fi de configuration |
| `POST /api/networks/{id}/remove` | appairé | supprimer |
| `GET /api/setup-wifi` | page de configuration | réseaux à portée, dernier échec, adresse de l'app, fin du certificat |
| `POST /api/setup-wifi/scan` | page de configuration | relancer la recherche |
| `POST /api/setup-wifi/join` | page de configuration | choisir un réseau |
| `POST /api/setup-wifi/touch` | page de configuration | dire que l'écran vient d'être touché |

Les quatre dernières s'ajoutent à `PUBLIC_ROUTES`, avec une authentification à elles (en-tête de nginx, Wi-Fi ouvert, origine). `openapi.json` et le client généré suivent (`just api`).

## Essai sur le Pi, avant le code qui en dépend

Première tâche du plan, à la main, le Pi **branché par câble** pour ne jamais le perdre. Résultats dans `docs/plans/resultats-tests-prealables.md`.

| Question | Si la réponse est non |
|---|---|
| La page s'ouvre-t-elle seule sur l'iPhone ? | L'adresse de l'étiquette suffit (F-03) |
| Le nom du babyphone s'ouvre-t-il sur ce Wi-Fi, données mobiles allumées ? | L'app conseille de couper les données mobiles ; sinon la page suffit, et F-50 est à revoir avec l'auteur |
| Une recherche demandée garde-t-elle les téléphones connectés ? | Alternance seule |
| Voit-on alors les réseaux 5 GHz ? | Seule la liste prise avant l'ouverture les montre |
| L'iPhone rejoint-il ce Wi-Fi tout seul ? | L'exception de 10 minutes ne sert à rien, mais ne gêne pas |
| Le web, lancé par systemd, pilote-t-il NetworkManager avec la règle polkit ? | Arrêt : retour vers l'auteur (approche 2) |
| Le web voit-il quels téléphones sont connectés, sans root ? | Lire les voisins réseau du noyau ; sinon retour vers l'auteur |
| Retirer l'interface à NetworkManager arrête-t-il toute émission, et la caméra reste-t-elle fluide sur le câble ? | Couper la radio, avec le droit polkit qu'il faut, et une unité qui la rallume à chaque démarrage |
| Câble sans internet et Wi-Fi connecté : les alertes passent-elles par le Wi-Fi, une fois la route du câble rendue moins prioritaire à chaud (`route-metric`) ? | Retour vers l'auteur : l'interface du câble ne doit pas être coupée, sinon le retour d'internet ne se verrait plus |
| La remise à l'heure après un rangement lance-t-elle certbot ? | La page conseille de débrancher puis rebrancher le babyphone |
| Les deux profils d'un même réseau se relaient-ils (5 GHz perdu, puis 2,4) ? | Un seul profil, sans limite de bande |

## Tests automatiques

- **Back** : la fonction de décision (chaque ligne du tableau, la nuit de coupure de courant, le téléphone qui rejoint seul, le web relancé) ; lecture des sorties de `nmcli` (noms avec `:`, apostrophe, accents, vides) ; mot de passe absent des arguments, des journaux et des erreurs ; échec qui garde l'ancien réseau, réussite qui remplace tous ses profils, câble branché pendant l'essai qui n'en est pas une ; suppression ; bouton avec et sans nid, en maintenance, notifications avant effacement ; écran affiché sans geste qui ne compte pas ; câble (chaque cas de la section, bon Wi-Fi gardé après un câble débranché, panne d'Infomaniak seule, internet qui va et vient, web relancé Wi-Fi éteint, web relancé pendant les 5 minutes, deux réseaux connus dont un seul a internet) ; routes de la page fermées hors du Wi-Fi de configuration, lecture sans `Origin` acceptée, écriture sans lui refusée ; refus `setup_network`.
- **Services** (dans la CI) : `systemd-analyze verify` sur les trois unités remplies, et un test qui refuse `network-online.target` dans l'une d'elles.
- **nginx** (dans la CI) : `10.42.0.1` sert la page et redirige les autres adresses, l'API entière n'y est pas relayée, l'en-tête réservé ne se forge pas depuis le port 443, les autres réseaux gardent la connexion fermée.
- **Front** : tri, regroupement, barres, mot de passe demandé ou non, échecs, réseau utilisé.
- **Playwright** : configurer depuis la page, ajouter et supprimer depuis l'app.

## Livrable sur le vrai matériel

0. Pi redémarré : les trois services tournent sans SSH ; un service tué revient seul ; `just deploy` les relance.
1. Pi sans réseau connu, sans câble : son Wi-Fi apparaît, le QR code le fait rejoindre, la page s'ouvre, un mot de passe faux est expliqué, le bon marche ; l'app s'ouvre ensuite par son nom.
2. Redémarrage au même endroit : il se connecte seul.
3. Une Sieste en service, box et Pi coupés ensemble, box rallumée après le Pi : il la retrouve seul et une alerte arrive. Refaire avec un iPhone qui a rejoint le Wi-Fi du babyphone.
4. Box relancée pendant une Sieste : le Wi-Fi de configuration ne s'ouvre pas, le babyphone revient.
5. Partage de connexion ajouté à l'avance depuis l'app, puis rejoint sur place ; une heure de Sieste dessus.
6. App appairée sur le Wi-Fi de configuration : elle choisit un réseau, et refuse la Sieste.
7. Réseau supprimé dans l'app : il n'est plus rejoint.
8. Câble de la box branché : le Wi-Fi du Pi s'éteint. Internet coupé à la box : la page de configuration est là au bout de 5 à 7 minutes. Internet rétabli : le Wi-Fi s'éteint. Câble débranché : un Wi-Fi connu est rejoint tout de suite. Pi éteint avec le câble, rallumé sans : il retrouve un Wi-Fi connu.
9. Bouton tenu 10 s, Pi en Wi-Fi : les appareils sont prévenus, puis le Wi-Fi de configuration s'ouvre.

## Documentation à mettre à jour

- Nouveau : `docs/features/reseau.md`, `docs/runbooks/tester-le-reseau.md`.
- `docs/fonctionnel/specs-fonctionnelles.md` : F-02, F-03, F-09, F-46, F-48 à F-51 (mentions datées).
- `docs/technique/choix-techniques-et-architecture.md` : § 10, § 12.1, § 16.2.
- `docs/features/` : `modes-et-etat.md`, `nom-et-https.md`, `appairage.md`, `app.md`, `detection-des-pleurs.md`, `notifications.md` ; les deux runbooks du Wi-Fi, et ceux qui font lancer les trois programmes à la main.
- `CLAUDE.md`, `backend/README.md`, `frontend/README.md` ; plan directeur (lots 9 et 11, § 3).
- Backlog : entrées 15 et 19 (services), 39 (5 GHz préféré, Wi-Fi éteint sur le câble) et 41 (reste l'interrupteur à la main, lot « Administration »).

## Laissé au constructeur

- Le découpage de `marmotte/network/`, les noms des schémas, le nom de l'en-tête réservé.
- La manière exacte de passer un mot de passe à `nmcli` sans l'écrire en argument.
- La manière de lire les téléphones connectés (`iw … station dump`, ou les voisins du noyau).
- Les textes, provisoires jusqu'au lot 12.

## Choix faits à la conception, à relire

Proposés dans ce document sans avoir été discutés un à un :

- les durées : 5 minutes ouvert, 60 s de recherche, 60 s pour essayer un réseau, 1 minute d'internet par le câble avant d'éteindre le Wi-Fi ;
- câble branché sans internet : après les 5 minutes, les Wi-Fi connus d'abord, et la page de configuration seulement si aucun ne donne internet ;
- câble débranché : le Wi-Fi revient tout de suite pour les réseaux connus, sans attendre les 5 minutes, qui ne valent que pour la page de configuration ;
- le test d'internet limité aux serveurs déjà contactés (complète D11) ;
- le nom `Marmotte`, le 2,4 GHz et l'adresse `10.42.0.1` du Wi-Fi de configuration ;
- deux profils par réseau, pour préférer le 5 GHz sans en dépendre ;
- un réseau enregistré gardé quand un nouveau mot de passe échoue, et jamais remplacé depuis l'app hors du Wi-Fi de configuration ;
- l'appairage seulement après avoir choisi le Wi-Fi du lieu ;
- `OnClockChange=yes` pour renouveler un certificat après un long rangement ;
- la Surveillance permise sur le Wi-Fi de configuration ;
- les Wi-Fi effacés après le départ des notifications, 20 s au plus ;
- le QR code dessiné sur le PC par `just setup-wifi`, et non sur le Pi ;
- `/run/marmotte` pris par défaut dès qu'il existe ;
- une règle qui laisse `just deploy` relancer les trois services sans mot de passe ;
- le pays `FR` écrit dans `prepare-pi.sh`.

## Reports et risques connus

- **La caméra peut encore se figer en 2,4 GHz**, quand le lieu n'a que cela.
- **Le test d'internet peut se tromper** : un réseau qui laisse passer la connexion mais bloque les notifications passe pour bon.
- **Un Android en « DNS privé »** ne trouve pas le babyphone par son nom sur le Wi-Fi de configuration : l'adresse de l'étiquette marche.
- **Un Wi-Fi connu mais sans internet**, sans câble, compte comme connecté : les alertes ne partent pas, et rien ne le dit avant le lot 10.
- **Qui lit l'étiquette** peut faire changer le babyphone de réseau, mais n'obtient ni l'image ni le nid.
- **Un bug du réseau peut rendre le Pi injoignable en Wi-Fi** : le câble marche toujours, et le bouton efface les Wi-Fi.
- **Un Pi débranché dans les 20 s qui suivent le bouton** garde ses Wi-Fi : tenir le bouton de nouveau les efface.

## Corrections après la relecture du plan (2026-12-26)

Les décisions de l'auteur restent, avec deux exceptions : le bouton n'efface pas les Wi-Fi d'un Pi où le Wi-Fi de configuration n'a jamais été créé (décision 4), et le câble compte comme bon quand il n'y a aucun serveur à tester (décision 9). Chaque point est aussi corrigé à sa place dans ce document :

- le web relance lui-même une connexion perdue, toutes les 2 minutes : NetworkManager peut bloquer un réseau qui marchait ;
- un seul test d'internet raté ne coupe plus un partage de connexion qui remplace le câble ;
- les 5 minutes du Wi-Fi de configuration se comptent depuis le départ du dernier téléphone, pas depuis l'ouverture : un téléphone qui décroche une seconde ne fait plus tout fermer ;
- sans serveur à tester, le câble est tenu pour bon ;
- deux règles de pare-feu isolent le Wi-Fi de configuration du réseau de la maison ;
- sans le Wi-Fi de configuration, le Pi ne change rien au réseau ;
- la recherche répond tout de suite, et l'app relit la liste ;
- pendant une panne d'internet par le câble, la route passe une fois derrière celle du Wi-Fi et y reste, au lieu de basculer à chaque test : chaque bascule relancerait go2rtc ;
- juste avant d'ouvrir son Wi-Fi, le Pi relit l'état : il n'ouvre pas s'il vient de rejoindre un réseau connu, sauf si le câble est branché et que ni lui ni ce réseau n'ont internet.

*Amendé le 2026-12-26 (essais sur le Pi)* : le fichier de `dnsmasq-shared.d` a trois lignes, pas une : `address=/#/10.42.0.1`, `local=/#/`, `no-resolv`. Détail et autres corrections : `docs/plans/resultats-tests-prealables.md`, « Lot 9 ».
