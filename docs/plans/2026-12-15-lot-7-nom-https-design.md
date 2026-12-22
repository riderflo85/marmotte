# Lot 7 : nom et HTTPS — design

> **Statut** : du 2026-12-15, relu (questions d'un constructeur réglées), validé par l'auteur le 2026-12-15. Plan d'exécution : `docs/plans/2026-12-15-lot-7-nom-https.md`. Issue : #9.
>
> **Amendé le 2026-12-15**, à l'écriture du plan : le live après un changement d'adresse et sur un partage d'iPhone (voir cette section), et deux réserves élargies pour que quatre premières visites simultanées passent (requêtes : de 30 à 60 ; actions : de 10 à 20).

## Intention

Que l'app s'ouvre en `https://sentinelle.<domaine>.fr`, sans numéro de port, **sur n'importe quel réseau où le babyphone est branché** : la box de la maison, celle de la famille, le partage de connexion d'un téléphone. Le parent ne règle rien. Le nom suit l'adresse du Pi quand elle change, y compris en pleine sieste, le certificat se renouvelle seul, et une panne de l'un ou de l'autre se dit avant de se subir.

Aujourd'hui, tout cela est fait à la main : Uvicorn sert le HTTPS sur le port 8443, le certificat du lot 3 n'a pas de renouvellement, et l'enregistrement DNS se change avec Postman.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - **nginx** devant Uvicorn sur le Pi : HTTPS sur le port 443, fichiers de l'app, API, flux d'état (SSE) sans tampon, relais du live ;
  - des **protections** dans nginx et dans le pare-feu du Pi contre les abus venus du réseau local ;
  - le **renouvellement automatique** du certificat ;
  - la **mise à jour automatique du nom** chez Infomaniak ;
  - le **partage de connexion** d'un téléphone comme réseau à part entière, y compris quand l'opérateur est en IPv6 seul ;
  - un **bandeau** et des **notifications** quand le certificat ou le nom sont en panne ;
  - le live qui **repart seul** après un changement d'adresse (entrée 22 du backlog) ;
  - le retrait du module `webapp` et de `MARMOTTE_FRONTEND_DIR` (entrée 27 du backlog).
- **Non-objectifs** (autres lots) :
  - appairage, clé d'appareil, limite exacte du nombre d'appareils : lot 8 ;
  - choix du Wi-Fi dans l'app, réseau de configuration, DNS local : lot 9 ; ici, le Pi rejoint un réseau par `nmcli` ;
  - services systemd du web, de la détection et des notifications, partie `/data` : lot 11 ; ici, ils se lancent à la main comme aujourd'hui ;
  - accès depuis internet : V2 (tunnel WireGuard).
- **Anti-objectifs** :
  - une protection qui **bloque un parent** : mieux vaut laisser passer un abus qu'empêcher d'ouvrir le live ;
  - une protection ou un proxy dont dépendent les **alertes** : la détection et les notifications ne passent pas par nginx ;
  - rendre le Pi joignable depuis internet, même par IPv6 ;
  - une panne muette, découverte le jour où l'app ne s'ouvre plus ;
  - le domaine réel, le jeton ou une adresse réelle dans le dépôt.

## Contraintes

- Debian 13 : **nginx 1.26.3** (paquet suivi par Debian), NetworkManager 1.52.1, nftables 1.1.3. Aucun `apt upgrade` sur le Pi (D71).
- **certbot et son extension par `uv`**, pas par Debian. L'extension de Debian 13 (0.2.3) appelle l'ancienne API d'Infomaniak et demande un jeton au droit « Domain ». À partir de 0.3.1, elle utilise l'API v2 et se contente de `dns:read` et `dns:write`, les droits du jeton actuel. Versions déjà éprouvées sur le Pi au lot 3 : certbot 5.10.0, extension 0.3.3.
- **Let's Encrypt** délivre des certificats de **64 jours** à partir du 2027-02-10, puis de 45 jours à partir du 2028-02-16 ([annonce](https://letsencrypt.org/2026/10/07/64-day-certs.html)). Aucune durée n'est écrite en dur ; certbot renouvelle quand il reste un tiers de la durée, ou plus tôt si Let's Encrypt le demande (ARI).
- **Le Pi est souvent éteint** : on le branche pour une sieste. Le renouvellement doit donc avoir sa chance à chaque démarrage, pas à une heure fixe.
- Infomaniak : `PUT /2/zones/{zone}/records/{id}` répond en 2,7 s environ, TTL minimal de 60 s.
- L'app sonne après **2 minutes** sans nouvelles du babyphone en service (D116). Un changement d'adresse doit tenir dans ce délai.

## Approches

### Serveur web

| | Pour | Contre |
|---|---|---|
| **nginx + certbot (retenu)** | Paquet Debian corrigé régulièrement ; lit la clé du certificat en root sans réglage ; limites de débit et de connexions intégrées | Configuration plus longue ; tampon à couper pour le flux SSE |
| Caddy + certbot | Configuration courte ; SSE sans réglage | Paquet Debian ancien (2.6.2), donc dépôt externe ; perd son atout, le certificat automatique ; limites de débit par un module à part |
| Caddy seul, compilé avec le module Infomaniak | Un programme de moins | Binaire à recompiler à chaque faille ; module tenu par une seule personne ; D93 à amender |

### Qui met le nom à jour

| | Pour | Contre |
|---|---|---|
| **Une tâche de `marmotte-web` (retenu)** | Même forme que la surveillance de la caméra (`CameraWatcher`) ; se teste sur le PC ; ni root ni script système ; voit l'échec et peut le notifier | Le nom ne suit plus si le web est arrêté, mais l'app est alors injoignable de toute façon |
| Déclencheur NetworkManager et minuterie (prévu par les specs) | Réagit à l'événement | Deux unités système en root, un fichier d'état entre processus, rien à simuler sur le PC |
| Module DNS dynamique de Caddy | Rien à écrire | Ignore les adresses privées lues sur la carte réseau : ne convient pas |

## Décisions de l'auteur (2026-12-15)

À consigner dans le journal privé des décisions :

- **D122** (choisie contre Caddy + certbot et contre Caddy compilé) : **nginx et certbot**. Le module `webapp` est retiré.
- **D123** (option B, choisie contre « journal seulement » et « app seulement ») : les pannes silencieuses se disent **dans l'app et par notification** : certificat à moins de 14 jours de sa fin, nom qui reste faux.
- **D124** : nginx porte des **protections contre les abus** (déni de service, robots, requêtes en rafale), avec un plafond de l'ordre de **6 appareils**.
- **D124, précisée** (choix A, contre « un plafond total dès maintenant ») : limites **par adresse** au lot 7, **6 appareils exactement** au lot 8. Un inconnu ne doit pas pouvoir bloquer un parent, et la **première connexion** d'un appareil légitime doit toujours passer.
- **D125** : le **partage de connexion** d'un téléphone doit fonctionner.
- **D126** : l'affichage d'une **heure non synchronisée** se fait au **lot 10**, avec les entrées 8 et 12 du backlog ; le lot 7 vérifie seulement que l'heure se règle.
- Design présenté et accepté dans ses grandes lignes : tâche du web à la place du déclencheur NetworkManager, port 443, réinstallation unique de l'app.

## Vue d'ensemble

```mermaid
flowchart LR
    TEL["Téléphone<br/>app installée"]
    subgraph Pi
        FW["Pare-feu<br/>nftables"]
        NG["nginx<br/>80 et 443"]
        UV["Uvicorn<br/>127.0.0.1:8000"]
        G2["go2rtc<br/>8555"]
        CB["certbot<br/>minuterie"]
    end
    INFO["Infomaniak<br/>DNS"]
    LE["Let's Encrypt"]
    TEL -- "HTTPS" --> FW --> NG
    NG -- "fichiers de l'app" --> TEL
    NG -- "/api" --> UV
    TEL -- "live WebRTC" --> FW
    FW --> G2
    UV -- "mon adresse a changé" --> INFO
    UV -. "lit le certificat servi" .-> NG
    CB -- "défi DNS" --> INFO
    CB --> LE
    CB -- "recharge si nouveau" --> NG
```

*Tout ce qui entre passe par le pare-feu ; seuls nginx et go2rtc écoutent le réseau. Le web et certbot sortent vers Infomaniak et Let's Encrypt.*

## nginx

### Ce qu'il sert

| Adresse | Réponse |
|---|---|
| `http://<nom>/…` (port 80) | Redirection vers `https://<nom>/…` |
| Autre nom, ou adresse IP, port 80 | Connexion fermée sans réponse |
| Autre nom, ou adresse IP, port 443 | Négociation TLS refusée (`ssl_reject_handshake`) |
| `/assets/*` | Fichier, gardé un an (`immutable`) ; absent : 404, jamais une page |
| Autre fichier de l'app | Fichier, `no-cache` |
| Autre chemin (`/live`, `/setup`…) | `index.html`, `no-cache` |
| `/api/state/events` | Uvicorn, sans tampon, coupé seulement après 60 s de silence (le flux parle toutes les 15 s) |
| `/api/docs`, `/api/openapi.json` | 404 : inutiles à l'app |
| `/api/*`, `/push-test/`, `/live-test/` | Uvicorn |

Ce sont les règles que `webapp` applique aujourd'hui, reprises telles quelles.

**HTTP/1.1 seulement, HTTP/2 reste éteint.** Quand l'app n'a plus de nouvelles, elle ferme son flux et en ouvre un autre. En HTTP/1.1, c'est une connexion neuve, qui relit l'annuaire et trouve la nouvelle adresse. En HTTP/2, le navigateur peut garder la même connexion, morte, vers l'ancienne adresse ; le comportement de Safari dans ce cas n'est pas connu. L'app charge peu de fichiers : HTTP/2 n'apporterait presque rien.

**Quand le web est arrêté**, nginx répond 502 ou 504 au lieu d'un refus de connexion. L'app les traite comme « Le babyphone ne répond pas », et rouvre après 3 s un flux que le serveur a fermé, sans attendre les 20 s de silence (un `EventSource` refusé ne réessaie jamais seul).

Uvicorn n'écoute plus que sur `127.0.0.1:8000`, en HTTP. Il croit l'adresse du téléphone et le schéma `https` transmis par nginx, parce qu'ils viennent de la machine elle-même.

### Où sont les fichiers

Les processus de nginx ne peuvent pas lire le dossier personnel de l'utilisateur. `just deploy` envoie donc l'app construite dans **`/srv/marmotte/frontend/`**, créé par `just prepare-pi`, lisible par tous et modifiable par l'utilisateur du déploiement.

Le nom du site vient du `.env` du Pi (`MARMOTTE_APP_URL`), lu par `prepare-pi.sh` : le modèle versionné contient `@SERVER_NAME@`, jamais le domaine.

## Protections

### Contre qui

Le Pi a une adresse privée et aucun port n'est ouvert sur la box : **un robot ou une attaque venus d'internet n'atteignent pas nginx**. Restent les appareils du même réseau : un PC infecté chez des amis, un invité curieux, un programme qui balaie le Wi-Fi. Jusqu'au lot 8, l'API n'a pas d'authentification : ces protections limitent les abus, elles ne remplacent pas l'appairage.

Ce que rien ici n'arrête : une inondation du Wi-Fi lui-même. Les alertes ne dépendent pas de nginx et continuent de partir tant que le Pi a internet.

### Mesures

| Menace | Mesure |
|---|---|
| Balayage par adresse IP, robots | Seul le bon nom obtient une réponse |
| Venue d'un autre réseau | IPv4 : adresses privées seulement. IPv6 : voir « Rester local en IPv6 » |
| Rafale de requêtes | Par adresse : 10 requêtes/s sur `/api/`, avec une réserve de 60 |
| Rafale d'actions (modes, live, abonnements) | Par adresse : 1 écriture (`POST`, `PATCH`)/s, réserve de 20 |
| Harcèlement par « Envoyer un test » | Par adresse : 2/min, réserve de 3 |
| Trop de connexions | Par adresse : 60 connexions TCP (nftables) ; en tout : 2 048 (nginx) |
| Connexions lentes qui occupent les places | En-têtes et corps reçus en 10 s au plus |
| Gros envois | Corps limité à 64 Ko |
| Méthodes inattendues | `GET`, `HEAD`, `POST`, `PATCH` seulement |
| nginx qui prend tout le processeur | 2 processus sur 4 cœurs |
| Page piégée, contenu détourné | En-têtes `Content-Security-Policy` (rien d'extérieur : l'app n'appelle jamais internet), `X-Content-Type-Options`, `frame-ancestors 'none'`, `Referrer-Policy` ; version de nginx masquée |

Une **requête** refusée répond **429** avec le corps des refus de l'API (code `too_many_requests`) : l'app affiche « Trop de demandes, réessaie dans quelques secondes ». Un **flux d'état** refusé ne peut pas le dire, car le navigateur ne donne à l'app ni le code ni le texte : elle affiche « Le babyphone ne répond pas ». D'où un plafond de flux que seul un abus peut atteindre (ci-dessous).

Les pages d'essai (`/push-test/`, `/live-test/`) ont des scripts dans la page : elles ne reçoivent pas la `Content-Security-Policy`.

**Pas de HSTS** : il interdirait de passer outre un certificat expiré. C'est le seul recours ce jour-là, dans un onglet du navigateur ; l'app installée ne le permet sans doute pas.

### Le plafond d'appareils

nginx sait compter des connexions, pas des appareils. Une app ouverte tient **un** flux d'état : c'est lui qu'on compte.

- **Par adresse : 10 flux** au plus. Pas moins : derrière un répéteur ou un second routeur, tous les appareils de la famille peuvent se présenter avec la même adresse.
- **En tout : pas de plafond au lot 7.** Il serait une arme : quelques appareils prendraient toutes les places, aucun parent n'entrerait, et leur app sonnerait après 2 minutes.
- **6 appareils exactement : au lot 8**, sur les appareils appairés (entrée 13 du backlog). Un inconnu ne peut alors pas prendre une place, et le refus peut dire quel appareil retirer.

Un téléphone qui perd le Wi-Fi laisse derrière lui un flux « fantôme » que le Pi croit encore ouvert. Sa durée de vie est ramenée de 15 minutes à 100 secondes environ (`net.ipv4.tcp_retries2 = 8`).

### La première connexion d'un appareil

C'est le moment le plus gourmand : l'app entière se charge, le service worker la garde (36 fichiers), l'appareil s'abonne et envoie un test. Il doit passer du premier coup, même pendant un abus venu d'un autre appareil :

- les **fichiers de l'app n'ont pas de limite de débit**, seulement celle des connexions ;
- **aucune limite n'est commune à tous** : ce qu'un inconnu consomme n'est jamais pris à un parent, sauf les 2 048 connexions, hors de portée d'un seul appareil ;
- plusieurs appareils installés ensemble ont chacun leur réserve, et tiennent aussi derrière une seule adresse.

**À reprendre au lot 8** : seuls les appareils **appairés** comptent dans les 6 ; un inconnu qui se présente ne prend pas de place et ne peut pas épuiser les essais de code d'un nouveau téléphone légitime.

### Rester local en IPv6

Le partage de connexion demande de publier une adresse IPv6 (section suivante), qui est une adresse d'internet. Pour qu'elle ne serve qu'au même réseau, le pare-feu donne aux réponses IPv6 des ports 80, 443 et du live une **limite d'un seul saut** (`ip6 hoplimit set 1`) : un appareil du même réseau les reçoit, le premier routeur les jette. Une connexion venue d'internet ne peut donc pas s'établir, même si l'opérateur ou la box laissent entrer.

## Le certificat

- Une **minuterie systemd** lance `certbot renew` 2 minutes après le démarrage, puis deux fois par jour, sans l'attente aléatoire de 8 minutes que certbot ajoute d'habitude (`--no-random-sleep-on-renew`). Le défi DNS n'a pas besoin que le Pi soit joignable : un certificat expiré pendant que le Pi était éteint se renouvelle au démarrage.
- certbot tourne sous l'utilisateur de Marmotte, avec les dossiers et le jeton du lot 3. nginx est rechargé **seulement si le certificat a changé**, sans couper les connexions en cours.
- Le certificat existant est repris tel quel, sans nouvelle demande.

## Le nom

Une tâche asyncio, `NameWatcher`, démarre et s'arrête avec la boucle du web, sous le même verrou (`LoopLock`).

1. Toutes les **2 s**, elle lit l'adresse que le système utiliserait pour sortir, sans rien envoyer (un socket UDP « connecté » dont on lit l'adresse locale). Linux préfère l'Ethernet au Wi-Fi : la règle des specs est respectée sans code. *Amendé le 2026-12-22 (relecture finale)* : ce n'est pas Linux de lui-même mais NetworkManager qui fait passer l'Ethernet avant, par les métriques de route (100 pour l'Ethernet, 600 pour le Wi-Fi).
2. Elle ne retient qu'une **vraie adresse de réseau local** : `10.0.0.0/8`, `172.16.0.0/12` ou `192.168.0.0/16`. Le test « adresse privée » de Python ne suffit pas : il accepte `192.0.0.2`, l'adresse technique qu'un partage de connexion IPv6 donne à certains appareils.
3. Une adresse nouvelle, lue deux fois de suite, est comparée à l'enregistrement chez Infomaniak, retrouvé **par son nom** et non par un identifiant écrit en dur. S'il diffère, elle le corrige (TTL de 60 s).
4. En cas d'échec, elle réessaie après 5 s, puis de plus en plus tard, jusqu'à 60 s.

Tant que l'adresse ne change pas, rien ne sort du Pi. Au démarrage, une lecture suffit. Les appels sont asynchrones et ne bloquent jamais la boucle du web. Le jeton est lu dans le fichier de certbot : il n'existe qu'à un endroit, et n'apparaît jamais dans le journal.

## Le partage de connexion

### Le problème

Essai du 2026-12-15, avec un Mac relié au partage de connexion d'un iPhone dont l'opérateur est en IPv6 seul :

| Constat | Conséquence |
|---|---|
| Le Mac n'a pas d'adresse IPv4 du partage, seulement `192.0.0.2` | Il ne peut joindre aucun voisin en IPv4 : l'iPhone lui-même (`172.20.10.1`) ne répond pas |
| L'annuaire de l'opérateur fabrique une adresse IPv6 pour un nom qui n'en a pas (DNS64), même s'il pointe vers une adresse privée | L'appareil envoie ses paquets à l'opérateur, qui ne connaît pas le Pi |
| Un nom qui a déjà une adresse IPv6 n'est pas modifié | Publier celle du Pi règle les deux points |
| Le Mac voit ses voisins en IPv6 | Le chemin direct existe |
| L'annuaire ne bloque pas un nom qui pointe vers une adresse privée | Pas de protection « DNS rebinding » chez cet opérateur |

Avec la seule adresse IPv4, un Mac ou un iPad invité sur ce partage ne trouverait donc jamais le babyphone. Le téléphone qui partage sa connexion est un cas à part, à essayer.

### La réponse

Quand le réseau a un **DNS64**, `NameWatcher` publie aussi l'adresse **IPv6** du Pi (enregistrement `AAAA`). Il le détecte par la méthode prévue pour cela : une adresse IPv6 pour `ipv4only.arpa` (RFC 7050). Sur un autre réseau, il retire cet enregistrement. À la maison, rien ne change donc : l'adresse IPv6 de la box n'est jamais publiée.

*Amendé le 2026-12-22 (relecture finale)* : l'`AAAA` est écrit avec l'IPv6 si le réseau a un DNS64, laissé tel quel si elle n'est pas encore là (elle arrive souvent quelques secondes après l'IPv4) ; supprimé sans DNS64.

### À mesurer avant de construire

La règle d'arrêt du plan directeur s'applique : la première tâche du lot est un **essai à la main** sur un partage de connexion, avant d'écrire `NameWatcher`.

1. Le Pi rejoint le partage par `nmcli` : adresses IPv4 et IPv6 obtenues.
2. Enregistrement `A` seul : quels appareils ouvrent une page du Pi (le téléphone qui partage, un iPad ou un Mac invité) ?
3. Même essai avec `A` et `AAAA`.
4. Le live passe-t-il, et en combien de temps ?
5. **Délai d'arrivée** : l'annuaire de l'opérateur peut garder jusqu'à une heure le souvenir qu'un nom n'a pas d'adresse IPv6 (durée annoncée par les zones d'Infomaniak). Combien de temps attend un parent qui avait ouvert l'app en 4G juste avant ?

6. **Le temps qu'Infomaniak met à diffuser une correction**, sur la box : il décide du budget de la section « Le live après un changement d'adresse ».

L'essai 3 se fait **avec la règle d'un seul saut chargée** : si le téléphone fait le routeur entre ses invités au lieu de les relier directement, cette règle bloquerait l'app et le live, et il faudrait une autre protection.

Si 2 réussit partout, `AAAA` et la règle d'un seul saut sortent du lot. Si 5 dépasse 2 minutes, la solution de repli est un enregistrement `AAAA` toujours présent, à décider avec l'auteur, car il aurait un coût à la maison.

## Les pannes dites aux parents

### Le certificat

- Le web lit toutes les 10 minutes le certificat que **nginx sert vraiment** (connexion à `127.0.0.1:443` avec le nom). Un renouvellement réussi mais jamais chargé se voit donc aussi.
- **Le renouvellement est en retard** quand il reste moins d'**un cinquième** de la durée du certificat : 13 jours sur 64, 9 sur 45. Il commence au tiers (21 et 15 jours) : il échoue alors depuis plusieurs jours, ou le Pi n'a pas été branché. C'est le seuil de « 14 jours » de D123, rendu indépendant de la durée, qui baissera en 2028. *Amendé le 2026-12-22 (relecture finale)* : sur 64 jours, le code alerte sous 12,8 jours (64 / `LATE_DIVISOR`, 5), et non sous 13.
- **Rien n'est dit pendant les 15 premières minutes** après le démarrage : un Pi resté éteint des semaines renouvelle d'abord, sans inquiéter pour rien.
- `StateOut` gagne `certificate: { expires_in_days: int | null, renewal_late: bool }` ; `null` : inconnu (sur le PC, ou nginx arrêté). C'est le back qui décide, l'app affiche.
- **En retard** : un bandeau sur l'écran d'état, « Le certificat du babyphone expire dans N jours. Laisse-le branché sur un réseau qui a internet. », et une notification, au plus une par semaine.
- **Expiré** : l'app ne peut plus joindre le babyphone, donc seule la notification le dit, avec son propre texte : « Le certificat du babyphone a expiré », « L'app ne peut plus s'y connecter ».

### Le nom

- Après **5 minutes** d'échecs d'affilée : notification « Babyphone difficile à joindre », « Son adresse a changé et n'a pas pu être mise à jour ».
- *Amendé le 2026-12-22 (relecture finale, décision de l'auteur)* : avant de prévenir, le web résout le nom ; s'il donne déjà les adresses du Pi, ou si la résolution échoue, pas de notification (nouvelle vérification à l'essai manqué suivant).
- Sa durée de vie est de **10 minutes** : sans internet elle ne part pas, et elle n'arrive pas une fois le problème réglé.
- Une seule par incident. Rien dans l'app : elle n'est pas joignable à ce moment-là.

Ces notifications vont aux mêmes téléphones que les alertes (F-36). Les textes sont provisoires (lot 12).

## Le live après un changement d'adresse

Avec `listen: ":8555"`, go2rtc ouvre un socket UDP par adresse **à son démarrage** : après un changement, il propose l'ancienne (entrée 22 du backlog, lue dans le code de la 1.9.15). Avec `listen: ":8555/tcp"` et une plage `filters.udp_ports`, il ouvre un port UDP neuf **à chaque live**, sur les adresses du moment.

La panne est d'abord **reproduite sur le Pi**, puis la configuration changée, puis l'essai refait. Sinon, go2rtc sera relancé quand l'adresse change.

> **Amendé le 2026-12-15** (lecture du code de go2rtc 1.9.15, à confirmer par l'essai à la main) : **c'est la relance qui est retenue**, pas la plage de ports UDP.
>
> - go2rtc prend toute adresse `172.16.0.0/12` pour une adresse de Docker et la **retire de ses réponses**, sans réglage pour l'éviter (1.10.0 comprise). Or le partage de connexion d'un iPhone donne des adresses en `172.20.10.x` : en IPv4, le live ne s'y ouvrirait jamais.
> - Avec `listen: ":8555"`, gardé tel quel, go2rtc écoute bien sur cette adresse s'il a démarré après l'avoir reçue : il oublie seulement de l'annoncer. Avec une plage de ports, il ne l'écouterait même pas.
> - Donc : `NameWatcher` **relance go2rtc** à chaque changement de réseau, par son API locale (`/api/exit`, systemd le redémarre), et le **relais du live ajoute** à la réponse l'adresse que go2rtc a retirée.
> - Le pare-feu n'a qu'un port à connaître pour le live, 8555.

*Amendé le 2026-12-22 (relecture finale, décision de l'auteur)* : `NameWatcher` ne relance go2rtc que si l'IPv4 du Pi change, pas à chaque changement de réseau (go2rtc n'a d'UDP qu'en IPv4, son TCP écoute partout).

*Amendé le 2026-12-22 (essai sur le Pi, au matin)* : vérifié. Une IPv6 ajoutée à la main sur `eth0`, sans relancer go2rtc, a son candidat TCP 8555 dans la réponse de go2rtc et accepte une connexion ; le live d'un invité après un vrai changement d'IPv6 seul n'a pas été rejoué.

### Budget de temps

L'alarme compte depuis le **dernier message reçu**, qui peut dater de 15 s au moment de la coupure.

| Étape | Durée au pire |
|---|---|
| Dernier message avant la coupure | 15 s |
| Adresse nouvelle vue deux fois | 4 s |
| Correction chez Infomaniak | 3 s environ |
| Ancienne adresse gardée par le téléphone | 60 s |
| Nouvel essai de l'app | 20 s |
| **Total** | **102 s**, pour une alarme à 120 s |

Il ne reste que 18 s pour l'attribution de l'adresse par la box et la diffusion chez Infomaniak, que personne n'a mesurée. « L'alarme ne sonne pas » est donc un **but, pas un critère** : si la mesure dépasse 120 s, l'alarme sonne, à raison puisque le babyphone est injoignable, et s'arrête seule à son retour. Le critère est que tout reparte **sans geste du parent**.

## Sur le PC

- `just web` reste tel quel. L'app construite, son service worker et les notifications s'essaient avec **`npm run preview`** (port 4173), qui relaie déjà `/api`. Vérifié le 2026-12-15 : les pages, l'API et le flux d'état passent. Les notifications par ce chemin restent à essayer.
- Dans `backend/.env`, `MARMOTTE_APP_URL` devient `http://localhost:4173` : c'est là que mène une notification touchée, le port 8000 ne servant plus l'app.
- Pas de nginx sur le PC : sa configuration est testée par la CI. Le critère « un serveur pour le Pi et pour le PC » de D121 est rempli autrement, par l'outil déjà installé.
- `simulate certificate <jours>` et `simulate certificate none` montrent le bandeau.
- Sans zone DNS réglée, `NameWatcher` ne démarre pas.

## Préparation et déploiement

`just prepare-pi`, relançable comme aujourd'hui, ajoute : nginx et sa configuration (vérifiée par `nginx -t` avant d'être chargée), les règles nftables, le réglage `tcp_retries2`, `/srv/marmotte/frontend/`, certbot à version fixée, la minuterie, et la configuration de go2rtc.

Sans `MARMOTTE_APP_URL` ou sans certificat, il saute nginx en le disant. Les règles nftables ne touchent pas à SSH.

## Réglages de l'environnement

| Variable | Rôle |
|---|---|
| `MARMOTTE_APP_URL` | Sur le Pi, devient `https://sentinelle.<domaine>.fr`, sans port |
| `MARMOTTE_DNS_ZONE` | Zone chez Infomaniak (`<domaine>.fr`). Vide : le nom n'est pas mis à jour |
| `MARMOTTE_DNS_CREDENTIALS` | Fichier du jeton, celui de certbot |
| `MARMOTTE_FRONTEND_DIR` | **Retirée** |

## Tests automatiques

- **`NameWatcher`**, horloge et client injectés : changement, adresse lue une seule fois, adresse refusée, échec puis reprise, délais croissants, notification à 5 minutes, une seule par incident, DNS64 présent puis absent.
- **Client Infomaniak** sur des réponses enregistrées : enregistrement absent, jeton refusé, réponse illisible, délai dépassé ; le jeton jamais dans un message.
- **Certificat** : seuil pour 90, 64 et 45 jours, silence des 15 premières minutes, inconnu, expiré, une notification par semaine, y compris après un redémarrage.
- **nginx**, un vrai, lancé avec un certificat auto-signé devant un faux Uvicorn : chaque ligne du tableau des adresses, chaque limite, le flux sans tampon, les en-têtes. Tests sautés si nginx est absent ; la CI installe celui d'Ubuntu (1.24, plus ancien que celui du Pi : la configuration n'emploie que ce que les deux connaissent).
- **Usage normal sous les limites** : quatre premiers chargements de l'app en même temps, depuis une même adresse, avec abonnement, test et mise en place, ne reçoivent aucun 429 ; et un premier chargement passe pendant qu'une autre adresse est limitée.
- **Front** : bandeau, texte du 429, 502 et 504 lus comme « ne répond pas », flux fermé par le serveur rouvert après 3 s.

## Livrable sur le vrai matériel

Procédure dans `docs/runbooks/tester-le-nom-et-le-https.md`, résultats dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 » :

1. `just prepare-pi`, `just deploy`, app réinstallée sur l'iPhone ; alerte et live vérifiés ;
2. **box de la maison** : `https://sentinelle.<domaine>.fr` s'ouvre, sans port ;
3. **partage de connexion** : le Pi change de réseau par `nmcli`, l'app s'ouvre depuis le téléphone qui partage et depuis un invité, live compris ;
4. **changement d'adresse en pleine sieste**, live ouvert : temps avant le retour de l'état, puis de l'image, sans aucun geste ; noter si l'alarme de 2 minutes sonne ;
5. **Ethernet et Wi-Fi ensemble**, puis câble retiré : le nom suit ;
6. **renouvellement** : `certbot renew --dry-run`, puis un renouvellement forcé ; nginx sert le nouveau certificat sans couper le live ;
7. **heure** : `timedatectl` dit « synchronisée » après un démarrage, sur la box et sur le partage ;
8. **pannes** : jeton faux, la notification du nom arrive ;
9. **protections** : rafale depuis le PC pendant une Sieste, live ouvert sur l'iPhone : les 429 tombent, le live et une alerte passent ; par adresse IP, rien ne répond ; ports ouverts relevés ; en IPv6 depuis un autre réseau, rien ne répond ;
10. mémoire et processeur de nginx relevés.

## Documentation à mettre à jour

- `docs/features/nom-et-https.md` (nouvelle) et `docs/runbooks/tester-le-nom-et-le-https.md` (nouveau).
- `docs/features/app.md`, `live.md`, `notifications.md`, `modes-et-etat.md` ; les trois runbooks existants (port, lancement d'Uvicorn, `npm run preview`).
- `docs/technique/choix-techniques-et-architecture.md` (mentions datées) : § 6.3, § 11, § 16.2, § 17, § 21.
- `docs/fonctionnel/specs-fonctionnelles.md` : pannes du certificat et du nom, partage de connexion.
- `docs/plans/2026-11-19-plan-directeur-v1.md`, `CLAUDE.md`, `backend/README.md`, `frontend/README.md`, `backend/.env.example`.

## Laissé au constructeur

- Le nom et le découpage du module (`marmotte/naming/` proposé) et des fichiers de `system/`.
- La syntaxe exacte de nginx et de nftables, et la `Content-Security-Policy` précise, à vérifier sur l'app construite.
- La façon de recharger nginx après certbot, qui ne tourne pas en root.
- Les valeurs des limites, à ajuster si un usage normal les touche.
- La façon de retenir « une notification par semaine » (la file garde 7 jours de notifications).

## Choix faits à la conception, à relire

Proposés, et acceptés avec le document sans être tranchés un à un :

- HTTP/2 éteint ;
- une alarme qui peut sonner si l'adresse change et que la reprise dépasse 2 minutes ;
- l'adresse **IPv6 publiée** quand le réseau a un DNS64, réservée au même réseau par la règle d'un seul saut ;
- pas de HSTS, `/api/docs` fermé sur le Pi ;
- pas de nginx sur le PC ;
- les seuils : un cinquième de la durée pour le certificat, 5 minutes pour le nom ;
- les textes du bandeau et des notifications.

## Reports et risques connus

- **Réinstallation de l'app** : l'adresse perd son `:8443`, donc l'app et ses notifications sont à refaire une fois sur chaque appareil. Les anciens appareils restent dans « Téléphones » et comptent comme destinataires : les y désactiver.
- **API sans authentification jusqu'au lot 8** (entrée 13 du backlog) : les limites n'empêchent pas une personne du réseau local d'ouvrir le live.
- **Internet absent** : le nom ne peut pas être corrigé, et un téléphone l'oublie en une minute environ. Risque déjà accepté (D66) ; le DNS local du lot 9 y répondra en partie.
- **Limites par adresse en IPv6** : un appareil peut y changer d'adresse à volonté, donc les contourner. Seuls les réseaux où une adresse IPv6 est publiée sont concernés.
- **Réseaux qui isolent leurs appareils** (Wi-Fi d'hôtel, certains réseaux invités) : le téléphone n'atteint pas le Pi, quel que soit le nom.
- **Autres opérateurs et Android** : un seul partage de connexion a été observé, depuis un Mac. Android attend le lot 13.
- **L'adresse IPv6 du Pi** peut changer pour raison de confidentialité ; la tâche la suit comme l'autre.
