# Fonction : le nom et le HTTPS (nginx, pare-feu, certificat, nom qui suit le Pi)

Dernière vérification : 2026-12-21 · 823dac3

> **État** : écrit d'après le code de la branche `feat/9-https` (relu, testé en CI). **Rien n'a encore été mesuré sur le Pi** (il était absent) : chaque valeur qui demande le Pi est marquée « à mesurer sur le Pi (lot 7, tâche 11) » et se remplit au livrable (`docs/runbooks/tester-le-nom-et-le-https.md`).

## Résumé

L'app s'ouvre en `https://sentinelle.<domaine>.fr`, sans numéro de port, sur tout réseau où le Pi est branché : la box de la maison, celle d'un proche, le partage de connexion d'un téléphone. **nginx** (ports 80 et 443) sert l'app construite et relaie `/api` vers Uvicorn, qui n'écoute plus que sur `127.0.0.1:8000` ; nginx et le pare-feu limitent les abus, par adresse. Deux tâches de `marmotte-web`, de la même forme que la surveillance de la caméra, tiennent le nom à jour chez Infomaniak quand l'adresse du Pi change (et relancent go2rtc) et surveillent le certificat que nginx sert ; **certbot** le renouvelle par une minuterie systemd. Une panne du nom ou du certificat se dit aux parents avant de se subir.

## Contexte

Avant le lot 7, tout cela se faisait à la main : Uvicorn servait le HTTPS sur le port 8443, le certificat du lot 3 n'avait pas de renouvellement, et l'enregistrement DNS se changeait avec Postman. Le lot 7 (issue #9) y met de l'automatisme, et le dit quand l'automatisme tombe. Les décisions sont D121 à D126 ; la conception complète est dans `docs/plans/2026-12-15-lot-7-nom-https-design.md`, qui argumente chaque choix (nginx contre Caddy, tâche du web contre déclencheur NetworkManager, limites par adresse).

Ce que le lot 7 ne fait pas : l'appairage, la clé d'appareil et le plafond exact de 6 appareils (lot 8), le choix du Wi-Fi dans l'app et le DNS local (lot 9), l'affichage d'une heure non synchronisée (lot 10, D126), les services systemd du web, de la détection et des notifications (lot 11 : au lot 7 ils se lancent à la main), l'accès depuis internet (V2, tunnel WireGuard).

Ce qu'il s'interdit :

- une protection qui **bloque un parent** : mieux vaut laisser passer un abus qu'empêcher d'ouvrir le live ;
- une protection ou un proxy dont dépendent les **alertes** : la détection et les notifications ne passent pas par nginx ;
- rendre le Pi joignable depuis internet, même par IPv6 ;
- une panne muette, découverte le jour où l'app ne s'ouvre plus ;
- le domaine réel, le jeton ou une adresse réelle dans le dépôt public.

## Architecture

```mermaid
flowchart TD
    subgraph Tel["Téléphone"]
        APP["App installée"]
    end
    subgraph Pi["Raspberry Pi"]
        FW["Pare-feu nftables<br/>table inet marmotte"]
        NG["nginx<br/>ports 80 et 443"]
        FILES["/srv/marmotte/frontend<br/>l'app construite"]
        subgraph WEB["marmotte-web"]
            UV["Uvicorn<br/>127.0.0.1:8000"]
            NW["NameWatcher et<br/>CertificateWatcher"]
        end
        G2["go2rtc<br/>port 8555"]
        CB["certbot<br/>minuterie systemd"]
    end
    INFO["Infomaniak DNS"]
    LE["Let's Encrypt"]
    APP -- "HTTPS" --> FW
    FW --> NG
    NG --> FILES
    NG -- "/api" --> UV
    APP -- "live WebRTC" --> FW
    FW --> G2
    NW -- "adresse changée" --> INFO
    NW -- "relance" --> G2
    NW -. "lit le certificat servi" .-> NG
    CB -- "défi DNS" --> INFO
    CB --> LE
    CB -- "recharge si nouveau" --> NG
```

*Tout ce qui entre passe par le pare-feu ; seuls nginx et go2rtc écoutent le réseau. Le web et certbot sortent vers Infomaniak et Let's Encrypt. L'image et le son ne passent pas par nginx : go2rtc les envoie directement au téléphone.*

Le code est réparti ainsi :

- `system/nginx/nginx.conf` : le fichier **complet** de nginx (il remplace `/etc/nginx/nginx.conf`), avec deux champs entre « @ » (le nom du site et le dossier de certbot) que `prepare-pi.sh` remplit.
- `system/nftables/nftables.conf` : les règles du pare-feu, dans leur propre table. `system/sysctl/60-marmotte.conf`, `system/certbot/marmotte-certbot.{service,timer}`.
- `backend/marmotte/naming/` (module sans modèle ni API) : `utils/name_watch.py` (`NameWatcher`), `utils/infomaniak.py` (le client de l'API DNS), `utils/dns64.py` (le test d'un DNS64), `utils/certificate.py` (`CertificateWatcher`).
- `backend/marmotte/common/` : `local_address.py` (l'adresse du Pi), `watch_task.py` (la tâche qui fait tourner un surveillant, celle de la caméra aussi).
- `backend/marmotte/live/utils/candidates.py` et `go2rtc.py` : l'adresse que go2rtc retire, et sa relance (`docs/features/live.md`).

## Flux / Comportement

### Les adresses servies

| Adresse | Réponse |
|---|---|
| `http://<nom>/…` (port 80) | Redirection 301 vers `https://<nom>/…` |
| Autre nom, ou adresse IP, port 80 | Connexion fermée sans réponse (`return 444`) |
| Autre nom, ou adresse IP, port 443 | Négociation TLS refusée (`ssl_reject_handshake`) : sans nom, nginx n'a pas de certificat à montrer |
| `/assets/*` | Le fichier, `Cache-Control: public, max-age=31536000, immutable` (leur nom porte une empreinte) ; absent : 404, jamais une page |
| Autre fichier de l'app (`sw.js`, manifeste, icônes) | Le fichier, `no-cache` |
| Autre chemin (`/live`, `/setup`…) | `index.html`, `no-cache` : ce sont les routes de l'app |
| `/api/state/events` | Uvicorn, sans tampon, coupé après 60 s de silence (le flux parle toutes les 15 s) |
| `/api/docs`, `/api/openapi.json` | 404 : inutiles à l'app |
| `/api/*`, `/push-test/`, `/live-test/` | Uvicorn |
| Toute méthode sauf `GET`, `HEAD`, `POST`, `PATCH` | 405 |

Un chemin qui sort du dossier de l'app (`..`, lien symbolique) ne livre jamais un fichier extérieur (`disable_symlinks on`). Uvicorn croit l'adresse du téléphone et le schéma `https` que nginx lui transmet (`X-Forwarded-For` **remplacé** par l'adresse vue, jamais complété : un client ne choisit pas son adresse), parce qu'ils viennent de la machine elle-même.

**HTTP/1.1 seulement, HTTP/2 éteint.** Quand l'app n'a plus de nouvelles, elle ferme son flux d'état et en ouvre un autre. En HTTP/1.1 c'est une connexion neuve, qui relit l'annuaire et trouve la nouvelle adresse ; en HTTP/2 le navigateur pourrait garder la même connexion, morte, vers l'ancienne adresse (le comportement de Safari dans ce cas n'est pas connu). L'app charge peu de fichiers : HTTP/2 n'apporterait presque rien. **Pas de HSTS** : il interdirait de passer outre un certificat expiré, seul recours ce jour-là, dans un onglet du navigateur (l'app installée ne le permet sans doute pas).

**Le web arrêté, nginx qui tourne** : nginx répond 502 (ou 504 si le web est trop lent) au lieu d'un refus de connexion. L'app les lit comme « Le babyphone ne répond pas » et rouvre au bout de 3 s un flux d'état que le navigateur a fermé pour de bon (`docs/features/app.md`).

Les en-têtes de sécurité (`Content-Security-Policy` sans rien d'extérieur : l'app n'appelle jamais internet ; `X-Content-Type-Options: nosniff` ; `Referrer-Policy: no-referrer` ; `frame-ancestors 'none'`) sont posés **au niveau du serveur**, jamais dans une `location` : un `add_header` d'une `location` efface tous ceux du niveau au-dessus. `/api/`, `/push-test/` et `/live-test/` n'ont ni cache ni `Content-Security-Policy` (les pages d'essai ont des scripts dans la page). La version de nginx est masquée. La même `Content-Security-Policy` est dans `frontend/vite.config.ts` (`preview.headers`) : les parcours Playwright et l'essai sur le PC tournent sous la même règle.

### Les limites, et pourquoi

Le Pi a une adresse privée et aucun port n'est ouvert sur la box : un robot ou une attaque venus d'internet n'atteignent pas nginx. Restent les appareils du même réseau : un PC infecté chez des amis, un invité curieux, un programme qui balaie le Wi-Fi. **Jusqu'au lot 8, l'API n'a pas d'authentification** : ces limites freinent les abus, elles ne remplacent pas l'appairage.

| Menace | Mesure | Où |
|---|---|---|
| Balayage par adresse IP, robots | Seul le bon nom obtient une réponse | nginx |
| Rafale de requêtes | Par adresse : 10 requêtes par seconde sur `/api/`, avec une réserve de 60 | nginx |
| Rafale d'actions (modes, live, abonnements) | Par adresse : 1 écriture (`POST`, `PATCH`) par seconde, réserve de 20 | nginx |
| Harcèlement par « Envoyer un test » | Par adresse : 2 par minute, réserve de 3 | nginx |
| Trop de flux d'état | Par adresse : 10 (une app ouverte en tient un) | nginx |
| Trop de connexions | Par adresse : 60 connexions TCP ouvertes en même temps sur 80 et 443 ; en tout : 2 processus de 1 024 connexions | nftables, nginx |
| Connexions lentes qui occupent les places | En-têtes et corps reçus en 10 s au plus | nginx |
| Gros envois | Corps limité à 64 Ko (413 au-delà) | nginx |
| Venue d'un autre réseau | IPv4 : adresses privées seulement (ports 80, 443 et 8555) ; IPv6 : voir « Le pare-feu » | nftables |
| Flux « fantôme » d'un téléphone qui a perdu le Wi-Fi | `net.ipv4.tcp_retries2 = 8` : sa durée de vie passe de 15 minutes à 100 secondes environ | sysctl |

Une requête refusée répond **429** avec le corps des refus de l'API (`{"detail": "Too many requests.", "code": "too_many_requests"}`) : l'app affiche « Trop de demandes, réessaie dans quelques secondes ». Un **flux d'état** refusé ne peut pas le dire (le navigateur ne donne à l'app ni le code ni le texte) : elle affiche « Le babyphone ne répond pas ». D'où un plafond de flux que seul un abus peut atteindre.

Pourquoi **par adresse, jamais commun à tous** : un inconnu ne doit pas pouvoir bloquer un parent. Un plafond total (par exemple 6 flux en tout) serait une arme : quelques appareils prendraient toutes les places, aucun parent n'entrerait, et leur app sonnerait après 2 minutes. Le plafond de **6 appareils exactement** vient au lot 8, sur les appareils appairés. Le plafond de 10 flux par adresse est assez haut pour que tous les appareils de la maison puissent se présenter avec la même adresse derrière un répéteur ou un second routeur.

La **première connexion d'un appareil** est le moment le plus gourmand : l'app entière se charge, le service worker la garde (36 fichiers), l'appareil s'abonne et envoie un test. Elle doit passer du premier coup, même pendant un abus venu d'un autre appareil : les fichiers de l'app n'ont pas de limite de débit (seulement celle des connexions), aucune limite n'est commune à tous, et plusieurs appareils installés ensemble ont chacun leur réserve. Deux tests de CI le gardent (quatre premières visites en même temps depuis une même adresse ; une visite qui passe pendant qu'une autre adresse est limitée).

Chaque 429 laisse **une ligne `[warn]`** dans `/var/log/nginx/error.log` (`limiting requests, excess: …` pour le débit, `limiting connections by zone …` pour les flux) : `sudo grep -E 'limiting (requests|connections)' /var/log/nginx/error.log` (nginx écrit dans ce fichier, pas dans le journal de systemd). `access_log` reste éteint (la carte SD s'use). Le prix : un appareil qui inonde le Pi écrit une ligne par requête refusée sur la carte SD ; logrotate (celui de Debian) fait tourner les journaux de nginx chaque jour.

### Le pare-feu

Le fichier `system/nftables/nftables.conf` vit dans **sa propre table**, `inet marmotte` : les règles de NetworkManager restent, et SSH n'est jamais touché (aucune règle sur le port 22, la politique est « accepter »). Il commence par `delete table inet marmotte`, puis la recrée : le recharger est sans risque.

| Règle | Effet |
|---|---|
| `iif "lo" accept` | Ce qui reste sur la machine (le web lit le certificat de nginx par `127.0.0.1`, nginx parle à Uvicorn) n'est jamais touché |
| Source hors de `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, ports TCP 80, 443, 8555 et UDP 8555 | Paquet jeté : un voisin d'un autre réseau n'obtient rien |
| Une nouvelle connexion TCP sur 80 ou 443, alors que la même adresse en a déjà plus de 60 **ouvertes en même temps** (`ct count over 60` : un nombre de connexions ouvertes, pas un débit) | Refusée par un `tcp reset` ; les ensembles `tcp4` et `tcp6` retiennent 4 096 adresses |
| Paquets IPv6 envoyés depuis les ports TCP 80, 443 et 8555, et tous ceux de l'utilisateur `go2rtc` (`output`, `ip6 hoplimit set 1`) | La limite de sauts d'un paquet tombe à 1 |

Le dernier point en pas à pas : un paquet IP porte une « limite de sauts » (`hop limit` en IPv6) que chaque routeur diminue de 1 ; à 0, il est jeté. En la posant à 1 sur ce que le Pi envoie par ces ports et sur tout ce que go2rtc envoie, seul un appareil du même réseau, sans routeur entre les deux, le reçoit. Une connexion venue d'internet ne peut donc jamais s'établir, même si l'opérateur ou la box laissent entrer. C'est nécessaire parce que le partage de connexion demande de publier l'adresse IPv6 du Pi (voir plus bas), une adresse d'internet. Pour go2rtc, la règle reconnaît **l'utilisateur en plus du port** : quand go2rtc démarre avant que le réseau ait son adresse, il n'ouvre pas son port 8555 et le live passe par des ports UDP au hasard, que seul l'utilisateur couvre ; le port 8555 reste nommé parce que `meta skuid` ne voit pas un paquet sans socket (un SYN-ACK à cookie). nft lit le nom `go2rtc` en chargeant le fichier : l'utilisateur doit exister avant le pare-feu (`prepare-pi.sh` le crée à l'étape 3, le pare-feu est à l'étape 11 ; la CI en crée un avant `nft -c`). **La règle est à vérifier sur le Pi** (si le téléphone fait le routeur entre ses invités au lieu de les relier directement, elle bloquerait l'app et le live : à mesurer sur le Pi (lot 7, tâche 11)).

### Le nom : `NameWatcher`

Une tâche `asyncio` de `marmotte-web`, qui démarre et s'arrête avec la boucle du web et **suit son verrou** (`RUN_DIR/web.lock`) : seule l'instance qui le tient travaille (voir `docs/features/live.md`, « La tâche de surveillance », même mécanique). Elle n'existe que si `MARMOTTE_DNS_ZONE` n'est pas vide et hors simulation : sur le PC, il n'y a ni nom à tenir ni relance de go2rtc.

Un tour, toutes les 2 s (`NAME_POLL_S`) :

1. **Lire les adresses du Pi** sans rien envoyer : un socket UDP « connecté » à une adresse de documentation (`192.0.2.1`, `2001:db8::1`) ne fait que choisir une route, et son adresse locale est celle que le système utiliserait pour sortir. Linux préfère l'Ethernet au Wi-Fi : la règle des specs (l'interface préférée) est respectée sans code.
2. **Ne retenir qu'une vraie adresse de réseau local** : `10.0.0.0/8`, `172.16.0.0/12` ou `192.168.0.0/16` en IPv4 (le test « adresse privée » de Python ne suffit pas : il accepte `192.0.0.2`, l'adresse technique qu'un partage de connexion IPv6 donne à certains appareils), une adresse globale `2000::/3` en IPv6.
3. **Comparer avec le réseau d'avant.** Le « réseau » est l'adresse IPv4 et les 64 premiers bits de l'IPv6 (la box fait tourner l'adresse IPv6 plusieurs fois par jour pour la confidentialité : **ce n'est pas un changement de réseau**, rien ne sort et go2rtc n'est pas relancé). Si le réseau a un DNS64 (voir plus bas), l'adresse IPv6 entière compte, puisqu'elle est publiée. Un réseau n'est **confirmé** que lu deux fois de suite (le tout premier tour compte tout de suite).
4. **Réseau confirmé et différent** : go2rtc est relancé (sauf au tout premier tour) et le nom est écrit aussitôt.
5. **Écrire le nom**, en 15 s au plus (`SYNC_TIMEOUT_S`) : tester le DNS64 ; lister les enregistrements du nom (retrouvés **par leur nom**, jamais par un identifiant écrit en dur) ; pour `A` (l'IPv4, laissé tel quel s'il n'y en a pas) et `AAAA` (l'IPv6 si le réseau a un DNS64, sinon aucun) : absent → créé, différent (adresse ou TTL) → corrigé, en double → les suivants supprimés. TTL de 60 s, le minimum d'Infomaniak.
6. **Un échec** (Infomaniak, le test du DNS64, le délai) est compté, et le prochain essai attend 5, 10, 20, 40, puis 60 s ; un réseau nouveau est essayé aussitôt. Quand les échecs durent depuis 5 minutes (`NAME_FAILED_AFTER_S`), une notification part, **une seule par incident**.

Tant que l'adresse ne change pas, **rien ne sort du Pi**. Le jeton d'Infomaniak est celui de certbot, relu dans son fichier à chaque appel (un fichier corrigé suffit, sans relancer le web) ; il n'apparaît dans aucun message, journal ni exception. L'API est appelée en `GET`, `POST`, `PUT` et `DELETE` sur `https://api.infomaniak.com/2/zones/<zone>/records`, avec les droits `dns:read` et `dns:write`. Le **nom doit être un sous-nom de la zone** (`sentinelle.<domaine>.fr` pour `<domaine>.fr`) : la zone elle-même (l'apex) est refusée au démarrage, pour que les enregistrements du domaine ne soient jamais touchés.

### Le certificat

**Le renouvellement** est celui de certbot, par une minuterie systemd (`marmotte-certbot.timer`) : 2 minutes après le démarrage (`OnBootSec`), puis toutes les 12 heures. **Le Pi est souvent éteint** (on le branche pour une sieste) : le renouvellement a donc sa chance à chaque démarrage, sans l'attente aléatoire de 8 minutes que certbot ajoute d'habitude (`--no-random-sleep-on-renew`), et le défi DNS n'a pas besoin que le Pi soit joignable d'internet, donc un certificat qui a expiré pendant que le Pi dormait se renouvelle au démarrage. L'unité tourne sous l'utilisateur de Marmotte (qui possède les dossiers et le jeton), après `network-online.target`, et se relance au bout de 15 minutes si elle échoue (`Restart=on-failure`, `RestartSec=15min`). Si le certificat a changé, le *deploy hook* de certbot dépose un fichier témoin (`~/.config/marmotte/nginx-reload`) ; une commande en root (`ExecStartPost=+`) recharge alors nginx **sans couper les connexions en cours** et efface le témoin, qui reste si nginx refuse de se recharger. Aucune durée n'est écrite en dur : Let's Encrypt délivre des certificats de 64 jours à partir du 2027-02-10, puis de 45 jours à partir du 2028-02-16 ; certbot renouvelle quand il reste un tiers de la durée, ou plus tôt si Let's Encrypt le demande. certbot 5.10.0 et `certbot-dns-infomaniak` 0.3.3 sont installés par `uv tool` (l'extension de Debian 13, en 0.2.3, appelle l'ancienne API d'Infomaniak et demande un autre droit de jeton).

**La surveillance** (`CertificateWatcher`, une tâche du web, toutes les 10 minutes) lit le certificat que **nginx sert vraiment** : une connexion TLS à `127.0.0.1:443` avec le nom (celui de `MARMOTTE_APP_URL`), 5 s au plus, sans le vérifier (un certificat expiré doit rester lisible). Un renouvellement réussi mais jamais chargé par nginx se voit donc aussi. Elle en tire les jours restants et dit si le renouvellement est **en retard** : il reste moins d'**un cinquième** de la durée du certificat. Il commence au tiers : s'il reste moins d'un cinquième, il échoue depuis plusieurs jours, ou le Pi n'a pas été branché.

| Durée du certificat | Renouvellement à partir de | « En retard » sous |
|---|---|---|
| 90 jours | 30 jours restants | 18 jours |
| 64 jours | environ 21 jours | 12,8 jours (le compte affiché est entier : 12 ou 13 jours, selon l'heure) |
| 45 jours | 15 jours | 9 jours |

| Situation | Ce que dit l'état (`certificate`) | Ce qui se passe |
|---|---|---|
| Certificat lisible, assez de jours | `expires_in_days: N`, `renewal_late: false` | Rien |
| Moins d'un cinquième de la durée | `renewal_late: true` | Avertissement dans l'app (« Le certificat du babyphone expire dans N jours. Laisse-le branché sur un réseau qui a internet. ») et notification « Certificat bientôt expiré », une par semaine au plus |
| Expiré | `expires_in_days: 0`, `renewal_late: true` | Notification « Le certificat du babyphone a expiré », une par semaine au plus. L'app, elle, affiche le même avertissement (« expire aujourd'hui ») si l'état lui parvient encore (une page déjà ouverte, un avertissement du navigateur passé outre) ; en temps normal le navigateur refuse le certificat expiré et ce cas n'est pas atteignable |
| Pas de certificat lisible (nginx arrêté, `MARMOTTE_APP_URL` en `http` comme sur le PC, nom différent de celui que nginx sert) | `expires_in_days: null` | Rien |
| Début du certificat dans le futur (le Pi démarre avec une heure fausse, avant la synchronisation) | `null` | Rien : il n'est pas question de dire une chose fausse |
| Moins de 15 minutes depuis le démarrage (`CERTIFICATE_QUIET_S`) | Les jours sont donnés, `renewal_late: false` | Rien : un Pi resté éteint des semaines renouvelle d'abord, sans inquiéter pour rien |

« Une par semaine » se retient dans la base : la file des notifications garde 7 jours de notifications, donc un redémarrage du web ne les redit pas. L'état est lu par `GET /api/state` et par le flux, champ `certificate` (`docs/features/modes-et-etat.md`) ; c'est le back qui décide, l'app affiche.

### Le partage de connexion

Un téléphone qui partage sa connexion est un réseau comme un autre pour le Pi (il le rejoint par `nmcli`), mais le cas d'un opérateur en **IPv6 seul** pose un problème. Essai du 2026-12-15, avec un Mac relié au partage de connexion d'un iPhone dont l'opérateur est en IPv6 seul :

| Constat | Conséquence |
|---|---|
| Le Mac n'a pas d'adresse IPv4 du partage, seulement `192.0.0.2` | Il ne peut joindre aucun voisin en IPv4 : l'iPhone lui-même (`172.20.10.1`) ne répond pas |
| L'annuaire de l'opérateur fabrique une adresse IPv6 pour un nom qui n'en a pas (DNS64), même s'il pointe vers une adresse privée | L'appareil envoie ses paquets à l'opérateur, qui ne connaît pas le Pi |
| Un nom qui a déjà une adresse IPv6 n'est pas modifié | Publier celle du Pi règle les deux points |
| Le Mac voit ses voisins en IPv6 | Le chemin direct existe |
| L'annuaire ne bloque pas un nom qui pointe vers une adresse privée | Pas de protection « DNS rebinding » chez cet opérateur |

La réponse : quand le réseau a un **DNS64**, `NameWatcher` publie aussi l'adresse **IPv6** du Pi (enregistrement `AAAA`). Il détecte le DNS64 par la méthode prévue pour cela (RFC 7050) : un résolveur qui donne une adresse IPv6 au nom `ipv4only.arpa`, qui n'a que des adresses IPv4, en a un. Sur un autre réseau (la box de la maison), il retire l'enregistrement `AAAA` : **l'adresse IPv6 de la box n'est jamais publiée**. L'adresse publiée est une adresse d'internet ; la règle d'un seul saut du pare-feu la réserve au même réseau (voir « Le pare-feu »).

Ce qui reste à mesurer, sur le Pi (la tâche 1 du plan : essais à la main avec l'auteur) :

| Mesure | Valeur attendue | État |
|---|---|---|
| Appareils qui ouvrent l'app avec `A` seul (le téléphone qui partage, un iPad ou un Mac invité) | Les invités échouent avec `A` seul et réussissent avec `A` et `AAAA` (hypothèse tirée de l'essai ci-dessus) | à mesurer sur le Pi (lot 7, tâche 11) |
| Même essai avec la règle d'un seul saut chargée | L'app et le live passent chez un invité | à mesurer sur le Pi (lot 7, tâche 11) |
| Le live sur le partage, et son délai | S'ouvre, sous 1 s une fois établi (F-28) | à mesurer sur le Pi (lot 7, tâche 11) |
| **Délai d'arrivée d'un parent** : l'annuaire de l'opérateur peut garder jusqu'à une heure le souvenir qu'un nom n'a pas d'adresse IPv6 (durée annoncée par les zones d'Infomaniak) ; combien attend un parent qui avait ouvert l'app en 4G juste avant ? | Inférieur à 2 minutes ; sinon, un `AAAA` toujours présent est à décider avec l'auteur (il aurait un coût à la maison) | à mesurer sur le Pi (lot 7, tâche 11) |
| Android | Un seul partage a été observé (Mac, iPhone) ; Android attend le lot 13 | non essayé |

Si l'essai montre que `A` seul s'ouvre partout, `AAAA`, le test du DNS64 et la règle d'un seul saut sortent du lot (décision avec l'auteur, tâche 1 du plan).

### go2rtc et `172.16.0.0/12`

Deux limites de go2rtc 1.9.15 touchent le partage de connexion d'un iPhone, qui donne des adresses `172.20.10.x` :

- **go2rtc retire de ses réponses toute adresse `172.16.0.0/12`**, qu'il prend pour une adresse de Docker (issue AlexxIT/go2rtc#1859 ; aucun réglage pour l'éviter, 1.10.0 comprise). Sans correction, le live ne s'y ouvrirait jamais en IPv4. Le **relais du live ajoute** donc lui-même à la réponse deux lignes `a=candidate` (UDP et TCP, port 8555) pour l'adresse IPv4 du Pi quand elle est dans `172.16.0.0/12` (`live/utils/candidates.py`) ; pour toute autre adresse, la réponse passe telle quelle.
- **go2rtc n'ouvre ses sockets UDP qu'à son démarrage**, sur les adresses d'alors : après un changement d'adresse il annonce l'ancienne (entrée 22 du backlog, lue dans le code de la 1.9.15, **jamais reproduite sur le Pi** : à mesurer sur le Pi (lot 7, tâche 11)). Donc `NameWatcher` **relance go2rtc** à chaque changement de réseau confirmé, par son API locale (`POST /api/exit?code=0`, que systemd remet en route : `/api/exit` est dans `api.allow_paths`, et l'unité attend `network-online.target`). C'est la relance qui est retenue, et non une plage de ports UDP ouverts à chaque live : go2rtc écoute bien sur une adresse reçue avant son démarrage, il oublie seulement de l'annoncer ; avec une plage de ports, il ne l'écouterait même pas.

Le pare-feu n'a ainsi qu'un port à connaître pour le live, 8555. Un live ouvert au moment du changement est coupé par la relance ; l'app le rouvre seule.

### Le temps d'un changement d'adresse

```mermaid
sequenceDiagram
    participant T as Téléphone
    participant NG as nginx
    participant W as marmotte-web
    participant G as go2rtc
    participant I as Infomaniak
    Note over W: tous les 2 s, lit l'adresse du Pi
    W->>W: nouvelle adresse lue deux fois de suite
    W->>G: POST /api/exit?code=0
    Note over G: systemd le relance
    W->>I: GET des enregistrements, puis PUT de l'adresse
    I-->>W: 200
    Note over T: le flux d'état se tait, l'app en ouvre un neuf
    T->>I: résolution du nom, cache de 60 s au plus
    I-->>T: nouvelle adresse
    T->>NG: HTTPS, connexion neuve
    NG->>W: flux d'état
    T->>G: offre du live, puis WebRTC sur le port 8555
```

*Le web corrige le nom et relance go2rtc ; le téléphone retrouve le Pi au plus tard quand son cache de 60 s expire.*

L'alarme de l'app compte 2 minutes depuis le **dernier message reçu**, qui peut dater de 15 s au moment de la coupure. Budget au pire :

| Étape | Durée au pire |
|---|---|
| Dernier message avant la coupure | 15 s |
| Adresse nouvelle vue deux fois | 4 s |
| Correction chez Infomaniak | 3 s environ |
| Ancienne adresse gardée par le téléphone | 60 s |
| Nouvel essai de l'app | 20 s |
| **Total** | **102 s**, pour une alarme à 120 s |

Il ne reste que 18 s pour l'attribution de l'adresse par la box et la diffusion chez Infomaniak, que personne n'a mesurées : à mesurer sur le Pi (lot 7, tâche 11). **« L'alarme ne sonne pas » est donc un but, pas un critère** : si la mesure dépasse 120 s, l'alarme sonne, à raison puisque le babyphone est injoignable, et s'arrête seule à son retour. Le critère est que **tout reparte sans geste du parent**. Si la diffusion d'une correction dépasse 18 s, l'alarme sonnera à chaque changement d'adresse, et ce document le dira. Pendant la relance de go2rtc, la caméra peut passer par « en panne » quelques secondes (la grâce de 15 s ne protège que le premier tour du web) : à relever sur le Pi (lot 7, tâche 11).

### La préparation du Pi

`just prepare-pi` (`system/prepare-pi.sh`, relançable : chaque étape vérifie avant d'agir et dit ce qu'elle a fait) a sept étapes de plus, après celles de go2rtc (`docs/features/live.md`), toutes sans `apt upgrade` (D71) :

| Étape | Ce qu'elle fait |
|---|---|
| 8. Paquets | `nginx` et `nftables`, par `apt-get install --no-upgrade`. nginx démarre aussitôt avec la **page par défaut de Debian** sur le port 80 (réseau local seulement, le pare-feu n'y laisse entrer que les adresses privées) jusqu'à la dernière étape |
| 9. Dossier de l'app | `/srv/marmotte/frontend`, à l'utilisateur de Marmotte (celui de `just deploy`, pas root), droits 0755 : nginx (`www-data`) ne peut pas lire un dossier personnel, et `rsync` y envoie l'app |
| 10. Noyau | `/etc/sysctl.d/60-marmotte.conf` (`tcp_retries2 = 8`), appliqué |
| 11. Pare-feu | `nft --check` sur le fichier **avant** de remplacer `/etc/nftables.conf` (l'ancien gardé une seule fois en `.bak`) ; service `nftables` activé ; **rechargé** (jamais redémarré : cela viderait les règles de NetworkManager). Le script demande d'ouvrir une seconde session SSH avant de fermer la première |
| 12. certbot | `uv tool install certbot==5.10.0 --with certbot-dns-infomaniak==0.3.3`, sous l'utilisateur |
| 13. Minuterie | Unité et minuterie installées (l'utilisateur et son dossier remplis), minuterie activée |
| 14. nginx | Lit la seule ligne `MARMOTTE_APP_URL` du `.env` du Pi (`~/marmotte/backend/.env`) ; **sautée en le disant** si la variable manque, si l'adresse a un port ou un chemin, ou si le premier certificat n'existe pas encore (renvoi vers le runbook). Sinon, la configuration est remplie dans un fichier temporaire, vérifiée par `nginx -t -c` **avant** la copie (ancienne gardée une seule fois en `.bak`, un fichier refusé laisse l'ancien en service), puis nginx est activé et rechargé ou démarré |

Tant que l'étape 14 est sautée, le script finit par « TERMINÉ, mais nginx reste à configurer » et non plus par « terminé, rien d'autre à faire ». `just deploy` envoie ensuite l'app dans `/srv/marmotte/frontend/` (`rsync -a --delete --chmod=D755,F644`) et s'arrête **avant de construire** si ce dossier n'est pas modifiable.

### Sur le PC

- Pas de nginx sur le PC : sa configuration est testée par la CI (`system/nginx/nginx.conf` lancé pour de vrai). `just web` ne sert plus aucune page de l'app.
- L'app construite, son service worker et les notifications s'essaient avec `npm run build` puis **`npm run preview`** (port 4173, qui relaie `/api` vers `just web` et sert la même `Content-Security-Policy`). Dans `backend/.env`, `MARMOTTE_APP_URL=http://localhost:4173` : c'est là que mène une notification touchée. `/push-test/` et `/live-test/` restent sur le port 8000 (Django). Vérifié le 2026-12-15 : les pages, l'API et le flux d'état passent ; les notifications par ce chemin restent à essayer.
- Sans zone DNS réglée, `NameWatcher` ne démarre pas. `manage.py simulate certificate <jours>` (et `none`) montre l'avertissement du certificat, sans recharger l'app.

## Configuration & Utilisation

Réglages lus dans l'environnement ou dans `backend/.env` (`backend/.env.example`) :

| Réglage | Défaut | Effet |
|---|---|---|
| `MARMOTTE_APP_URL` | obligatoire | Adresse de l'app : `https://sentinelle.<domaine>.fr` sur le Pi, **sans port** ; `http://localhost:4173` sur le PC. Son nom est celui que nginx sert, que le certificat porte, et que `NameWatcher` tient à jour |
| `DJANGO_ALLOWED_HOSTS` | obligatoire | Doit contenir ce nom : nginx transmet `Host` tel quel |
| `MARMOTTE_DNS_ZONE` | vide | Zone chez Infomaniak (`<domaine>.fr`). Vide : le nom n'est pas mis à jour. Remplie, le nom de `MARMOTTE_APP_URL` doit en être un sous-nom, sinon le démarrage s'arrête |
| `MARMOTTE_DNS_CREDENTIALS` | `~/.config/marmotte/infomaniak.ini` | Fichier du jeton (celui de certbot) : une ligne `dns_infomaniak_token = <jeton>`, la valeur **nue** (ni guillemets ni commentaire sur la ligne, sinon l'API répond 401) ; droits 600 |
| `MARMOTTE_FRONTEND_DIR` | — | **Retirée** au lot 7 : le web ne sert plus l'app |

Constantes (dans le code, sans variable ; valeurs de départ) :

| Constante | Valeur | Où | Effet |
|---|---|---|---|
| `NAME_POLL_S` | 2 s | `name_watch.py` | Un tour de `NameWatcher` |
| `RETRY_FIRST_S`, `RETRY_MAX_S` | 5 s, 60 s | `name_watch.py` | Attente avant un nouvel essai (5, 10, 20, 40, puis 60 s) |
| `SYNC_TIMEOUT_S` | 15 s | `name_watch.py` | Une écriture du nom, DNS64 et appels compris, avant d'être un échec |
| `NAME_FAILED_AFTER_S` | 300 s | `name_watch.py` | Échecs d'affilée avant la notification |
| `RECORD_TTL_S` | 60 s | `infomaniak.py` | TTL des enregistrements, le minimum d'Infomaniak |
| `INFOMANIAK_TIMEOUT_S` | 10 s | `infomaniak.py` | Délai à chaque phase d'un appel (pas de l'appel entier) |
| `NAME_FAILED_TTL_S` | 600 s | `notifications/utils/texts.py` | Garde de la notification du nom chez Apple ou Google |
| `CERTIFICATE_POLL_S` | 600 s | `certificate.py` | Une lecture du certificat servi |
| `CERTIFICATE_QUIET_S` | 900 s | `certificate.py` | Silence après le démarrage |
| `CERTIFICATE_TIMEOUT_S` | 5 s | `certificate.py` | Connexion et négociation TLS d'une lecture |
| `LATE_DIVISOR` | 5 | `certificate.py` | « En retard » sous un cinquième de la durée |
| `NOTICE_EVERY` | 7 jours | `certificate.py` | Écart minimal entre deux notifications du même type |
| `CLOSED_RETRY_MS` | 3 s | `frontend/src/state/stateStream.ts` | Une source d'état fermée est remplacée |

Un exemple, pour voir ce qu'a vu nginx et ce que dit le nom (remplacer `<domaine>`) :

```bash
dig +short sentinelle.<domaine>.fr A          # l'adresse du Pi, après au plus 60 s de cache
curl -sS --max-time 10 -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/api/health   # 200
curl -sS --max-time 10 -o /dev/null -w '%{http_code} %{redirect_url}\n' http://sentinelle.<domaine>.fr/   # 301 https://…
```

Mise en place d'un Pi neuf, essais et retour en arrière : `docs/runbooks/tester-le-nom-et-le-https.md`.

### Quand ça ne marche pas

| Symptôme | Cause probable | Où lire |
|---|---|---|
| L'app dit « Le babyphone ne répond pas » et `curl https://<nom>/api/health` répond 502 | Le web est arrêté, nginx tourne | Relancer le web (`uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3`) ; l'app repart seule |
| Notification « Babyphone difficile à joindre » ; `dig +short <nom>` donne l'ancienne adresse | Le nom n'a pas pu être mis à jour depuis 5 minutes | Terminal du web : `The name could not be written: DnsRefused: Infomaniak answered HTTP 401…` (jeton refusé ou mal écrit), `DnsUnavailable: …` (pas d'internet, délai, jeton introuvable dans le fichier) ; au plus une ligne par minute et par type d'erreur |
| Avertissement du certificat, ou notification « Certificat bientôt expiré » | Le renouvellement échoue depuis plusieurs jours, ou le Pi n'a pas été branché | `journalctl -u marmotte-certbot -n 50 --no-pager` ; `systemctl list-timers marmotte-certbot.timer` ; `~/.config/marmotte/letsencrypt-logs/letsencrypt.log` |
| Le renouvellement a réussi mais l'app dit toujours « en retard » | nginx n'a pas rechargé le certificat | `systemctl status marmotte-certbot` ; le fichier `~/.config/marmotte/nginx-reload` existe encore ; `sudo nginx -t` ; `sudo systemctl reload nginx` |
| Un appareil n'obtient plus rien, les autres si | Il dépasse une limite par adresse, ou n'a pas une adresse privée | `sudo grep limiting /var/log/nginx/error.log` (un refus par ligne `[warn]`) ; `curl -w '%{http_code}'` (429) ; `sudo nft list table inet marmotte` (voir « Les limites, et pourquoi ») |
| Le live ne repart pas après un changement de réseau | go2rtc n'a pas été relancé, ou ne l'a pas été à temps | `journalctl -u go2rtc -n 50 --no-pager` ; le web écrit `go2rtc could not be restarted for the new network` si la relance échoue ; sinon `sudo systemctl restart go2rtc` |
| nginx ne démarre pas ou ne se recharge pas | Configuration refusée | `sudo nginx -t` ; `journalctl -u nginx -n 30 --no-pager` ; `/var/log/nginx/error.log` (niveau `warn`) |
| Après `just prepare-pi`, « nginx reste à configurer » | `MARMOTTE_APP_URL` manque ou a un port, ou le premier certificat n'existe pas | Le message dit lequel ; runbook, étapes du premier certificat |

Les lignes de niveau INFO du web (changement de réseau, `Camera ok`…) n'apparaissent sous Uvicorn qu'avec la configuration des journaux du lot 11 ; les WARNING et ERROR s'affichent déjà.

## Points d'attention

- **L'API n'est pas protégée avant le lot 8** (entrée 13 du backlog) : les limites par adresse n'empêchent pas une personne du réseau local d'ouvrir le live, d'abonner un appareil ou de changer le mode, seulement de le faire en rafale.
- **Réinstallation de l'app** : l'adresse perd son `:8443`, donc son origine change : l'app et ses notifications sont à refaire **une fois** sur chaque appareil. Les anciens appareils restent dans « Téléphones » et comptent comme destinataires : les y désactiver.
- **Internet absent** : le nom ne peut pas être corrigé, et un téléphone l'oublie en une minute environ. Risque déjà accepté (D66) ; le DNS local du lot 9 y répondra en partie. Aucune notification ne peut alors partir pour le dire.
- **Limites par adresse en IPv6** : un appareil peut y changer d'adresse à volonté, donc les contourner. Seuls les réseaux où une adresse IPv6 est publiée (un DNS64) sont concernés.
- **Réseaux qui isolent leurs appareils** (Wi-Fi d'hôtel, certains réseaux invités) : le téléphone n'atteint pas le Pi, quel que soit le nom.
- **Autres opérateurs et Android** : un seul partage de connexion a été observé, depuis un Mac. Android attend le lot 13.
- **Une adresse IPv6 qui change sur un réseau avec DNS64** compte comme un changement de réseau (elle est publiée) : le nom est réécrit et go2rtc est relancé, ce qui coupe un live ouvert. Ce n'est pas le cas à la maison, où elle n'est pas publiée.
- **Une zone dont la liste d'enregistrements tient sur plusieurs pages** n'est pas lue : le client refuse une réponse paginée plutôt que d'en lire une partie (il recréerait l'enregistrement à chaque tour). La forme réelle des réponses d'Infomaniak (et sa pagination) est lue dans le code de l'extension de certbot, pas encore confirmée sur le Pi : à mesurer sur le Pi (lot 7, tâche 11).
- **Le premier certificat s'obtient à la main**, une fois, et le `.env` du Pi se crée à la main : `just prepare-pi` saute nginx tant que l'un ou l'autre manque.
- **L'heure du Pi** : sans horloge sauvegardée, un Pi rallumé a une heure fausse jusqu'à la synchronisation. Le certificat est alors « inconnu » et rien n'est dit ; l'affichage d'une heure non synchronisée vient au lot 10 (D126, entrées 8 et 12 du backlog). Le lot 7 vérifie seulement que l'heure se règle (`timedatectl`).
- **Un certificat expiré** coupe l'app : le seul recours est un onglet du navigateur qui passe outre l'avertissement (il n'y a pas de HSTS), ce que l'app installée ne permet sans doute pas.
- **Les tests de nginx** (`backend/marmotte/naming/tests/test_nginx.py`) sont sautés sur un Mac et partout où nginx manque, jamais dans la CI (`CI` défini). La CI a nginx 1.24, le Pi 1.26 : la configuration n'emploie que des directives que les deux connaissent. À lancer **sur le Pi**.
- **go2rtc 1.10** (entrée 24 du backlog) changera peut-être ces deux limites ; à revoir au passage.

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/naming marmotte/live marmotte/status marmotte/notifications -m "not hardware and not model and not bench"
uv run pytest marmotte/naming/tests/test_nginx.py -v     # un vrai nginx : sur le Pi, ou en CI ; sauté sur un Mac
cd ../frontend && npx vitest --run
```

Tout passe sans réseau, sans attente réelle et sans nginx (horloges et clients injectés ; Infomaniak remplacé par `httpx.MockTransport` ou un faux ; `MARMOTTE_DNS_ZONE` vide dans les tests) :

- **`NameWatcher`** : premier réseau vérifié une fois, adresse lue une seule fois ignorée, adresse nouvelle écrite après deux lectures, réseau qui arrive après le démarrage (le nom est corrigé et le changement dit), enregistrement manquant créé, en double ramené à un seul, rien ne sort tant que l'adresse reste, DNS64 présent puis absent, IPv6 qui tourne à la maison sans effet, délais croissants, notification à 5 minutes une seule fois par incident, relance de go2rtc qui échoue sans arrêter le nom.
- **Client d'Infomaniak**, sur des réponses écrites d'après le code de l'extension de certbot, pas encore comparées à celles d'Infomaniak (`naming/tests/fixtures/infomaniak/`, valeurs inventées ; à confirmer sur le Pi : à mesurer sur le Pi (lot 7, tâche 11)) : enregistrement absent, jeton refusé, réponse illisible, délai dépassé, jeton jamais dans un message.
- **Certificat** : seuils pour 90, 64 et 45 jours, silence des 15 premières minutes, certificat inconnu, début dans le futur, expiré, une notification par semaine même après un redémarrage, lecture d'un certificat expiré servi par un petit serveur TLS local.
- **nginx**, un vrai lancé avec un certificat auto-signé devant un faux Uvicorn : chaque ligne du tableau des adresses, chaque limite, le flux sans tampon, les en-têtes, 502 quand le web est arrêté, et le cas « quatre premières visites en même temps, sans un 429 ».
- **nftables** : la CI lit le fichier (`sudo nft -c -f system/nftables/nftables.conf`, vérification sans l'appliquer).
- **Front** : l'avertissement du certificat, le texte du 429, 502 et 504 lus comme « ne répond pas », le flux fermé rouvert après 3 s.

Ce qui n'a **pas** pu être vérifié sans le Pi : le noyau du Pi accepte `ct count` ; les règles chargées ne gênent ni SSH ni l'app d'un invité ; le comportement réel d'Infomaniak (pagination, délais de diffusion) ; la relance de go2rtc en pleine sieste et le temps de reprise ; le renouvellement réel et le rechargement de nginx ; la mémoire et le processeur de nginx. Tout cela est dans `docs/runbooks/tester-le-nom-et-le-https.md`, à mesurer sur le Pi (lot 7, tâche 11).

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `system/nginx/nginx.conf` | La configuration complète de nginx (adresses, limites, en-têtes, flux d'état) |
| `system/nftables/nftables.conf` | Les règles du pare-feu, table `inet marmotte` |
| `system/sysctl/60-marmotte.conf` | `net.ipv4.tcp_retries2 = 8` |
| `system/certbot/marmotte-certbot.service`, `.timer` | Le renouvellement du certificat et sa minuterie |
| `system/prepare-pi.sh` | Les étapes 8 à 14 : paquets, dossier de l'app, noyau, pare-feu, certbot, minuterie, nginx |
| `system/go2rtc/go2rtc.service`, `go2rtc.yaml` | `network-online.target` ; `/api/exit` permis |
| `backend/marmotte/naming/utils/name_watch.py` | `NameWatcher` |
| `backend/marmotte/naming/utils/infomaniak.py`, `dns64.py` | Le client de l'API DNS ; le test d'un DNS64 |
| `backend/marmotte/naming/utils/certificate.py` | `CertificateWatcher`, `judge_certificate`, la lecture du certificat servi |
| `backend/marmotte/common/local_address.py`, `watch_task.py` | L'adresse du Pi ; la tâche qui fait tourner un surveillant |
| `backend/marmotte/live/utils/candidates.py`, `go2rtc.py` | L'adresse que go2rtc retire ; `restart()` |
| `backend/marmotte/settings/project/naming.py` | `DNS_ZONE`, `DNS_CREDENTIALS`, le contrôle du sous-nom |
| `backend/marmotte/status/runtime.py` | Crée les deux surveillants ; `status/utils/loop_task.py` les lance |
| `backend/marmotte/naming/tests/` | Les tests, dont `test_nginx.py` et `nginx_site.py` (l'outil qui lance nginx) |
| `frontend/src/state/stateStream.ts`, `api/client.ts`, `api/refusals.ts`, `components/StatusScreen.tsx` | Le flux rouvert après 3 s, 502 et 504, le texte du 429, l'avertissement du certificat |
| `justfile` | `just deploy` (envoi dans `/srv/marmotte/frontend/`), `just prepare-pi` |

## Références

- Issue #9 (lot 7) ; plan : `docs/plans/2026-12-15-lot-7-nom-https.md`, conception : `docs/plans/2026-12-15-lot-7-nom-https-design.md`.
- Décisions : D93 (nom et API d'Infomaniak), D97 (HTTPS dès le lot 3), D121 à D126 (nginx et certbot, pannes dites aux parents, protections, partage de connexion, heure au lot 10) ; exigences F-43, F-44, F-51 ; entrées 13, 22, 27 et 37 du backlog.
- Voir aussi : `docs/runbooks/tester-le-nom-et-le-https.md` (la procédure), `docs/features/live.md` (go2rtc, le relais), `docs/features/app.md` (l'app, le flux d'état), `docs/features/notifications.md` (les trois notifications), `docs/features/modes-et-etat.md` (le champ `certificate` de l'état), `docs/technique/choix-techniques-et-architecture.md` (§ 6.3, 11, 16.2, 17, 21), `docs/fonctionnel/specs-fonctionnelles.md`, `backend/README.md`.
