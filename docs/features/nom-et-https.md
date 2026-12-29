# Fonction : le nom et le HTTPS (nginx, pare-feu, certificat, nom qui suit le Pi)

Dernière vérification : 2026-12-22 · 5db453e ; parties de l'appairage : 2026-12-24 · b5a7d2c ; parties du lot 10 : 2026-12-29 · 9ef174f

> **État** : écrit d'après le code de la branche `feat/9-https` (relu, testé en CI). **Les essais à la main de la tâche 1 ont eu lieu sur le Pi le 2026-12-21** : l'API d'Infomaniak, le partage de connexion d'un iPhone avec un Mac invité, la diffusion d'une correction du nom, le live sur la box et sur le partage. Ils se sont faits sur la version 0.1.0 déployée (celle du lot 6), avec un Uvicorn en HTTPS sur le port 8443 et le nom changé à la main par l'API : leurs mesures sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 : nom et HTTPS », et reprises ici.
>
> **La branche a été essayée sur le Pi les 2026-12-21 et 22** (tâche 11, déployée par `just prepare-pi` et `just deploy`) : les dix points du livrable, sauf les quelques essais signalés « non mesuré » ou « non vérifié » ci-dessous (même fichier de résultats, « Livrable »).

## Résumé

L'app s'ouvre en `https://sentinelle.<domaine>.fr`, sans numéro de port, sur tout réseau où le Pi est branché : la box de la maison, celle d'un proche, le partage de connexion d'un téléphone. **nginx** (ports 80 et 443) sert l'app construite et relaie `/api` vers Uvicorn, qui n'écoute plus que sur `127.0.0.1:8000` ; nginx et le pare-feu limitent les abus, par adresse. Deux tâches de `marmotte-web`, de la même forme que la surveillance de la caméra, tiennent le nom à jour chez Infomaniak quand l'adresse du Pi change (et relancent go2rtc quand c'est son IPv4 qui change) et surveillent le certificat que nginx sert ; **certbot** le renouvelle par une minuterie systemd. Une panne du nom ou du certificat se dit aux parents avant de se subir.

## Contexte

Avant le lot 7, tout cela se faisait à la main : Uvicorn servait le HTTPS sur le port 8443, le certificat du lot 3 n'avait pas de renouvellement, et l'enregistrement DNS se changeait avec Postman. Le lot 7 (issue #9) y met de l'automatisme, et le dit quand l'automatisme tombe. Les décisions sont D121 à D126, puis D129 à D132 après les essais à la main (le live d'un invité en IPv6 seul, la portée de la règle d'un seul saut, le `AAAA`, le délai d'un changement d'adresse) ; la conception complète est dans `docs/plans/2026-12-15-lot-7-nom-https-design.md`, qui argumente chaque choix (nginx contre Caddy, tâche du web contre déclencheur NetworkManager, limites par adresse).

Ce que le lot 7 ne fait pas : l'appairage, la clé d'appareil et le plafond exact de 6 appareils (lot 8), le choix du Wi-Fi dans l'app et le DNS local (lot 9), l'affichage d'une heure non synchronisée (lot 10, D126 ; fait depuis), les services systemd du web, de la détection et des notifications (lot 11 : au lot 7 ils se lancent à la main), l'accès depuis internet (V2, tunnel WireGuard).

*Amendé le 2026-12-26 (lot 9)* : le choix du Wi-Fi et les services des trois programmes sont faits (`docs/features/reseau.md`). Le port 80 sert aussi, sur `10.42.0.1` seulement, la page de configuration, et le pare-feu a deux règles de plus (ci-dessous). Le choix du Wi-Fi et cette page sont essayés en partie sur le Pi (2026-12-27).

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
| Port 80 sur `10.42.0.1`, le Wi-Fi de configuration | La page (`/`), `/assets/*` et `/api/setup-wifi*`, en HTTP ; toute autre adresse : 302 vers `http://10.42.0.1/` |
| Autre nom, ou adresse IP, port 443 | Négociation TLS refusée (`ssl_reject_handshake`) : sans nom, nginx n'a pas de certificat à montrer |
| `/assets/*` | Le fichier, `Cache-Control: public, max-age=31536000, immutable` (leur nom porte une empreinte) ; absent : 404, jamais une page |
| Autre fichier de l'app (`sw.js`, manifeste, icônes) | Le fichier, `no-cache` |
| Autre chemin (`/live`, `/setup`…) | `index.html`, `no-cache` : ce sont les routes de l'app |
| `/api/state/events` | Uvicorn, sans tampon, coupé après 60 s de silence (le flux parle toutes les 15 s) |
| `/api/docs`, `/api/openapi.json` | 404 : inutiles à l'app |
| `/api/*`, `/push-test/`, `/live-test/` | Uvicorn |
| Toute méthode sauf `GET`, `HEAD`, `POST`, `PATCH` | 405 |

Un chemin qui sort du dossier de l'app (`..`, lien symbolique) ne livre jamais un fichier extérieur (`disable_symlinks on`). Uvicorn croit l'adresse du téléphone et le schéma `https` que nginx lui transmet (`X-Forwarded-For` **remplacé** par l'adresse vue, jamais complété : un client ne choisit pas son adresse), parce qu'ils viennent de la machine elle-même.

**HTTP/1.1 seulement, HTTP/2 éteint.** Quand l'app n'a plus de nouvelles, elle ferme son flux d'état et en ouvre un autre. En HTTP/1.1 c'est une connexion neuve, qui relit l'annuaire et trouve la nouvelle adresse (Safari a pourtant gardé la réponse du DNS64 quand le vrai `AAAA` est apparu, jusqu'à ce qu'on le quitte : voir « Points d'attention ») ; en HTTP/2 le navigateur pourrait garder la même connexion, morte, vers l'ancienne adresse (le comportement de Safari dans ce cas n'est pas connu). L'app charge peu de fichiers : HTTP/2 n'apporterait presque rien. **Pas de HSTS** : il interdirait de passer outre un certificat expiré, seul recours ce jour-là, dans un onglet du navigateur (l'app installée ne le permet sans doute pas).

**Le web arrêté, nginx qui tourne** : nginx répond 502 (ou 504 si le web est trop lent) au lieu d'un refus de connexion. L'app les lit comme « Le babyphone ne répond pas » et rouvre au bout de 3 s un flux d'état que le navigateur a fermé pour de bon (`docs/features/app.md`).

Les en-têtes de sécurité (`Content-Security-Policy` sans rien d'extérieur : l'app n'appelle jamais internet ; `X-Content-Type-Options: nosniff` ; `Referrer-Policy: no-referrer` ; `frame-ancestors 'none'`) sont posés **au niveau du serveur**, jamais dans une `location` : un `add_header` d'une `location` efface tous ceux du niveau au-dessus. `/api/`, `/push-test/` et `/live-test/` n'ont ni cache ni `Content-Security-Policy` (les pages d'essai ont des scripts dans la page). La version de nginx est masquée. La même `Content-Security-Policy` est dans `frontend/vite.config.ts` (`preview.headers`) : les parcours Playwright et l'essai sur le PC tournent sous la même règle.

### Les limites, et pourquoi

Le Pi a une adresse privée et aucun port n'est ouvert sur la box : un robot ou une attaque venus d'internet n'atteignent pas nginx. Restent les appareils du même réseau : un PC infecté chez des amis, un invité curieux, un programme qui balaie le Wi-Fi. Ces limites freinent les abus, elles ne remplacent pas l'appairage. *Amendé le 2026-12-24 (lot 8)* : l'API demande la clé d'appareil (`docs/features/appairage.md`).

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

Pourquoi **par adresse, jamais commun à tous** : un inconnu ne doit pas pouvoir bloquer un parent. Un plafond total (par exemple 6 flux en tout) serait une arme : quelques appareils prendraient toutes les places, aucun parent n'entrerait, et leur app sonnerait après 2 minutes. Le plafond de **6 appareils exactement** est celui des appareils appairés (lot 8). Le plafond de 10 flux par adresse est assez haut pour que tous les appareils de la maison puissent se présenter avec la même adresse derrière un répéteur ou un second routeur.

La **première connexion d'un appareil** est le moment le plus gourmand : l'app entière se charge, le service worker la garde (36 fichiers), l'appareil s'abonne et envoie un test. Elle doit passer du premier coup, même pendant un abus venu d'un autre appareil : les fichiers de l'app n'ont pas de limite de débit (seulement celle des connexions), aucune limite n'est commune à tous, et plusieurs appareils installés ensemble ont chacun leur réserve. Deux tests de CI le gardent (quatre premières visites en même temps depuis une même adresse ; une visite qui passe pendant qu'une autre adresse est limitée).

Chaque 429 laisse **une ligne `[warn]`** dans `/var/log/nginx/error.log` (`limiting requests, excess: …` pour le débit, `limiting connections by zone …` pour les flux) : `sudo grep -E 'limiting (requests|connections)' /var/log/nginx/error.log` (nginx écrit dans ce fichier, pas dans le journal de systemd). `access_log` reste éteint (la carte SD s'use). Le prix : un appareil qui inonde le Pi écrit une ligne par requête refusée sur la carte SD ; logrotate (celui de Debian) fait tourner les journaux de nginx chaque jour.

### Le pare-feu

Le fichier `system/nftables/nftables.conf` vit dans **sa propre table**, `inet marmotte` : les règles de NetworkManager restent, et SSH n'est jamais touché (aucune règle sur le port 22, la politique est « accepter »). Il commence par `delete table inet marmotte`, puis la recrée : le recharger est sans risque.

| Règle | Effet |
|---|---|
| `iif "lo" accept` | Ce qui reste sur la machine (le web lit le certificat de nginx par `127.0.0.1`, nginx parle à Uvicorn) n'est jamais touché |
| Source hors de `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, ports TCP 80, 443, 8555 et UDP 8555 | Paquet jeté : un voisin d'un autre réseau n'obtient rien |
| Une nouvelle connexion TCP sur 80 ou 443, alors que la même adresse en a déjà plus de 60 **ouvertes en même temps** (`ct count over 60` : un nombre de connexions ouvertes, pas un débit) | Refusée par un `tcp reset` ; les ensembles `tcp4` et `tcp6` retiennent 4 096 adresses |
| Ce qui n'entre pas par `wlan0` vers `10.42.0.1`, ports TCP 80 et 443 | Jeté : la page ne répond que par le Wi-Fi du Pi (lot 9) |
| Tout ce qui entre par `wlan0` et devrait être transmis plus loin (`forward`) | Jeté : un téléphone sur le Wi-Fi de configuration n'atteint pas la maison (lot 9) |
| Paquets IPv6 envoyés depuis les ports TCP 80, 443 et 8555, et tous ceux de l'utilisateur `go2rtc` (`output`, `ip6 hoplimit set 1`) | La limite de sauts d'un paquet tombe à 1 |

Le dernier point en pas à pas : un paquet IP porte une « limite de sauts » (`hop limit` en IPv6) que chaque routeur diminue de 1 ; à 0, il est jeté. En la posant à 1 sur ce que le Pi envoie par ces ports et sur tout ce que go2rtc envoie, seul un appareil du même réseau, sans routeur entre les deux, le reçoit. Une connexion venue d'internet ne peut donc jamais s'établir, même si l'opérateur ou la box laissent entrer. C'est nécessaire parce que le partage de connexion demande de publier l'adresse IPv6 du Pi (voir plus bas), une adresse d'internet. Pour go2rtc, la règle reconnaît **l'utilisateur en plus du port** : quand go2rtc démarre avant que le réseau ait son adresse, il n'ouvre pas son port 8555 et le live passe par des ports UDP au hasard, que seul l'utilisateur couvre ; le port 8555 reste nommé parce que `meta skuid` ne voit pas un paquet sans socket (un SYN-ACK à cookie). nft lit le nom `go2rtc` en chargeant le fichier : l'utilisateur doit exister avant le pare-feu (`prepare-pi.sh` le crée à l'étape 3, le pare-feu est à l'étape 11 ; la CI en crée un avant `nft -c`). **Essai du 2026-12-21** : sur le partage d'un iPhone, le Mac invité est sur le même lien que le Pi (il est son voisin NDP) et la règle ne le gêne pas : la page s'ouvre, le live aussi. Cet essai a eu lieu avec la règle d'avant, qui visait des ports (80, 443 et, pour l'essai, 8443 ; 8555 en TCP et en UDP). La règle de la branche, qui vise aussi l'utilisateur `go2rtc`, a été essayée le 2026-12-21 et 22 : `hlim 1` sur un datagramme de cet utilisateur et sur un SYN-ACK à cookie du port 8555, et le live d'un Mac invité passe sur le partage. La capture du `hlim` pendant ce live n'a pas été faite. Un partage qui ferait routeur entre ses invités bloquerait l'app et le live ; ce n'est pas le cas de celui d'un iPhone, Android n'a pas été essayé.

### Le nom : `NameWatcher`

Une tâche `asyncio` de `marmotte-web`, qui démarre et s'arrête avec la boucle du web et **suit son verrou** (`RUN_DIR/web.lock`) : seule l'instance qui le tient travaille (voir `docs/features/live.md`, « La tâche de surveillance », même mécanique). Elle n'existe que si `MARMOTTE_DNS_ZONE` n'est pas vide et hors simulation : sur le PC, il n'y a ni nom à tenir ni relance de go2rtc.

Un tour, toutes les 2 s (`NAME_POLL_S`) :

1. **Lire les adresses du Pi** sans rien envoyer : un socket UDP « connecté » à une adresse de documentation (`192.0.2.1`, `2001:db8::1`) ne fait que choisir une route, et son adresse locale est celle que le système utiliserait pour sortir. L'Ethernet passe avant le Wi-Fi par les métriques de route de NetworkManager (100 pour l'Ethernet, 600 pour le Wi-Fi) : la règle des specs (l'interface préférée) est respectée sans code.
2. **Ne retenir qu'une vraie adresse de réseau local** : `10.0.0.0/8`, `172.16.0.0/12` ou `192.168.0.0/16` en IPv4 (le test « adresse privée » de Python ne suffit pas : il accepte `192.0.0.2`, l'adresse technique qu'un partage de connexion IPv6 donne à certains appareils), une adresse globale `2000::/3` en IPv6.
3. **Comparer avec le réseau d'avant.** Le « réseau » est l'adresse IPv4 et les 64 premiers bits de l'IPv6 (la box fait tourner l'adresse IPv6 plusieurs fois par jour pour la confidentialité : **ce n'est pas un changement de réseau**, rien ne sort). Si le réseau a un DNS64 (voir plus bas), l'adresse IPv6 entière compte, puisqu'elle est publiée. Un réseau n'est **confirmé** que lu deux fois de suite (le tout premier tour compte tout de suite).
4. **Réseau confirmé et différent** : le nom est écrit aussitôt. go2rtc n'est relancé que si le réseau a une **IPv4 différente** de celle du réseau confirmé d'avant (une IPv4 qui revient après une absence compte), jamais au tout premier tour : la 1.9.15 n'ouvre son UDP qu'en IPv4 et son TCP écoute sur toutes les adresses (lu dans son code, et vérifié sur le Pi le 2026-12-22 : une IPv6 ajoutée à la main a son candidat TCP dans la réponse de go2rtc, sans relance ; le live d'un invité après un vrai changement d'IPv6 seul n'a pas été rejoué).
5. **Écrire le nom**, en 15 s au plus (`SYNC_TIMEOUT_S`) : tester le DNS64 ; lister les enregistrements du nom (retrouvés **par leur nom**, jamais par un identifiant écrit en dur) ; pour `A` (l'IPv4, laissé tel quel s'il n'y en a pas) et `AAAA` (l'IPv6 si le réseau a un DNS64, laissé tel quel si elle n'est pas encore là ; supprimé sans DNS64) : absent → créé, différent (adresse ou TTL) → corrigé, en double → les suivants supprimés. TTL de 60 s, le minimum d'Infomaniak.
6. **Un échec** (Infomaniak, le test du DNS64, le délai) est compté, et le prochain essai attend 5, 10, 20, 40, puis 60 s ; un réseau nouveau est essayé aussitôt. Quand les échecs durent depuis 5 minutes (`NAME_FAILED_AFTER_S`), chaque essai manqué **résout d'abord le nom** (le résolveur du réseau, 5 s au plus) : s'il donne déjà les adresses que le Pi publierait, ou s'il ne répond pas, rien n'est dit (après une coupure de courant, le nom est souvent resté juste) ; sinon une notification part, **une seule par incident**. Sans adresse à publier (IPv6 seule, DNS64 pas encore connu), elle part sans cette vérification.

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

La réponse : quand le réseau a un **DNS64**, `NameWatcher` publie aussi l'adresse **IPv6** du Pi (enregistrement `AAAA`). Il détecte le DNS64 par la méthode prévue pour cela (RFC 7050) : un résolveur qui donne une adresse IPv6 au nom `ipv4only.arpa`, qui n'a que des adresses IPv4, en a un. Sur un autre réseau (la box de la maison), il retire l'enregistrement `AAAA` : **l'adresse IPv6 de la box n'est jamais publiée**. L'adresse publiée est une adresse d'internet ; la règle d'un seul saut du pare-feu la réserve au même réseau (voir « Le pare-feu »). Ce `AAAA` n'est **pas permanent** : l'auteur a écarté un enregistrement publié sur tout réseau (D131, revue le soir des essais), parce qu'il ne règle pas le cas de Safari (voir « Points d'attention »), que le délai mesuré est sous les 2 minutes que le plan fixait pour ce choix, et qu'il publierait l'IPv6 de la maison dans le DNS public, avec une écriture chez Infomaniak à chaque changement de l'adresse IPv6 temporaire du Pi (le live coupé, coût compté à la décision, ne vaut plus depuis le 2026-12-22 : un changement d'IPv6 seul ne relance plus go2rtc).

Ce que la tâche 1 a mesuré (2026-12-21, partage de connexion d'un iPhone, avec un Mac invité), complété par la tâche 11 (les chiffres sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 : nom et HTTPS ») :

| Mesure | Résultat | État |
|---|---|---|
| Appareils qui ouvrent l'app avec `A` seul | **Mac** (IPv6 seul sur le partage) : non, le `A` lui est injoignable et le `AAAA` synthétisé par le DNS64 ne mène nulle part. **iPhone** : essai faussé (le web n'écoutait qu'en IPv6), non refait | Mac : mesuré. iPhone : non mesuré |
| Appareils qui ouvrent l'app avec `A` et `AAAA` | Le Mac invité et l'iPhone qui partage : oui, **une fois Safari quitté** (il gardait la réponse fabriquée par le DNS64) | mesuré |
| Même essai avec la règle d'un seul saut chargée | L'app et le live passent sur le Mac invité et sur l'iPhone qui partage | mesuré, avec la règle d'avant puis avec celle de la branche (tâche 11) |
| Le live sur le partage | S'ouvre sur les deux appareils, **en TCP sur IPv6** (voir « go2rtc et `172.16.0.0/12` »). En 5 GHz (tâche 11) : première image en moins de 1 s, session du Mac tenue 9 min 19 s, jusqu'à un geste. En 2,4 GHz, la caméra se fige (voir « Points d'attention »). Sur la box, à la tâche 1 : première image en 0,88 s quand go2rtc, démarré avant l'adresse, n'avait pas de socket 8555 (UDP sur IPv6, ports au hasard), et en 2,02 s une fois relancé, avec sa socket sur l'IPv4 de la box (UDP sur IPv4), vidéo continue dans les deux cas ; au lot 5, la première image était venue à 0,45 s sur Safari (2,12 s sur Chrome) ; le délai de F-28 (bout en bout) n'a pas été mesuré au lot 7 | mesuré |
| **Délai d'arrivée d'un parent** | Le vrai `AAAA` est vu en moins de 2 minutes (voir « Points d'attention » pour les chiffres) ; mais un appareil qui avait cherché le nom avant garde la réponse du DNS64 jusqu'à ce qu'on quitte Safari. L'essai en 4G de l'étape 6 du plan n'a pas été fait | mesuré, sauf la 4G |
| Android | Un seul partage a été observé (celui d'un iPhone) ; Android attend le lot 13 | non essayé |

**Décision de l'auteur (D132)** : `A` seul n'ouvre pas l'app chez un invité en IPv6 seul, donc `AAAA` (publié seulement avec un DNS64, D131 revue), le test du DNS64 et la règle d'un seul saut restent dans le lot.

### go2rtc et `172.16.0.0/12`

Des limites de go2rtc 1.9.15 touchent le partage de connexion d'un iPhone, qui donne des adresses `172.20.10.x` :

- **go2rtc retire de ses réponses toute adresse `172.16.0.0/12`**, qu'il prend pour une adresse de Docker (issue AlexxIT/go2rtc#1859 ; aucun réglage pour l'éviter, 1.10.0 comprise). Sans correction, le live ne s'y ouvrirait jamais en IPv4. Le **relais du live ajoute** donc lui-même à la réponse deux lignes `a=candidate` (UDP et TCP, port 8555) pour l'adresse IPv4 du Pi quand elle est dans `172.16.0.0/12` (`live/utils/candidates.py`) ; pour toute autre adresse, la réponse passe telle quelle. Le Pi d'essai du 2026-12-21 avait le relais d'avant, sans cet ajout : avec `webrtc.candidates` posé à la main dans la configuration de go2rtc, le live a pourtant encore passé en TCP sur IPv6, et la présence de l'adresse `172.20.10.x` dans la réponse de go2rtc n'a **pas été vérifiée** à cet essai. À la tâche 11, avec l'ajout du relais, une session de l'iPhone qui partage s'est établie en UDP (son reçu, image figée par la caméra, en 2,4 GHz) : on en déduit (réponse du relais non relue) que l'adresse `172.20.10.x` du Pi y était.
- **go2rtc n'ouvre ses sockets UDP qu'à son démarrage**, sur les adresses d'alors : après un changement d'adresse il annonce l'ancienne (entrée 22 du backlog, lue dans le code de la 1.9.15 ; la panne elle-même n'a pas été reproduite, mais la relance a été essayée à la tâche 11, live ouvert : le live revient sans geste). Donc `NameWatcher` **relance go2rtc** quand l'IPv4 du réseau confirmé change, par son API locale (`POST /api/exit?code=0`, que systemd remet en route : `/api/exit` est dans `api.allow_paths`, et l'unité attend `network-online.target`). C'est la relance qui est retenue, et non une plage de ports UDP ouverts à chaque live : go2rtc écoute bien sur une adresse reçue avant son démarrage, il oublie seulement de l'annoncer ; avec une plage de ports, il ne l'écouterait même pas. Ce qui a été vu le 2026-12-21 est le cas voisin du démarrage : au redémarrage du Pi, go2rtc démarre 5 s avant le bail DHCP d'`eth0` et n'a **aucun socket UDP 8555**. L'unité de la branche (`After=network-online.target`) doit régler ce cas une fois `just prepare-pi` passé ; **non vérifié** : au redémarrage de la tâche 11, go2rtc était actif mais ses sockets n'ont pas été relevés. *Mesuré le 2026-12-22* : au démarrage, go2rtc a démarré dans la même seconde que `NetworkManager-wait-online`, sans relance, et sa réponse porte l'UDP 8555 sur l'IPv4 de la box (un seul démarrage observé).
- **go2rtc n'ouvre jamais son UDP 8555 en IPv6** (défaut de go2rtc 1.9.15, le même dans le code de 1.10.0, de 1.11.0 et de la branche principale, lu et non essayé : `newUDPMux` forme l'adresse sans crochets, qu'une IPv6 ne supporte pas). Un invité en IPv6 seul, comme un Mac (un iPad serait dans le même cas, non essayé) sur le partage d'un iPhone, n'a donc que l'ICE-TCP sur le port 8555 : son live passe par TCP (vu sur le Mac ; l'iPhone qui partage a aussi été en TCP, peut-être pour une autre raison : hypothèse du fichier de résultats, section « Le live », non vérifiée). **Le TCP tient** (tâche 11, partage en 5 GHz, 9 min 19 s jusqu'à un geste) : les ports UDP d'une plage fixe, envisagés par D129 s'il ne tenait pas, ne sont pas nécessaires.
- **Sans socket UDP 8555**, le live passe en UDP sur des ports au hasard, IPv6 compris (vu sur la box, go2rtc démarré avant l'adresse) : c'est pourquoi la règle d'un seul saut vise l'utilisateur `go2rtc` (D130).

Pour le live, le pare-feu connaît donc le port 8555 et, pour les ports au hasard, l'utilisateur `go2rtc` (voir « Le pare-feu »). Un live ouvert au moment du changement est coupé par la relance ; l'app le rouvre seule.

### Le temps d'un changement d'adresse

```mermaid
sequenceDiagram
    participant T as Téléphone
    participant NG as nginx
    participant W as marmotte-web
    participant G as go2rtc
    participant I as Infomaniak
    Note over W: tous les 2 s, lit l'adresse du Pi
    W->>W: nouvelle IPv4 lue deux fois de suite
    W->>G: POST /api/exit?code=0
    Note over G: systemd le relance
    W->>I: GET des enregistrements, puis PUT de l'adresse
    I-->>W: 200
    Note over T: le flux d'état se tait, l'app en ouvre un neuf
    T->>I: résolution du nom, la correction met 1 à 2 min à arriver
    I-->>T: nouvelle adresse
    T->>NG: HTTPS, connexion neuve
    NG->>W: flux d'état
    T->>G: offre du live, puis WebRTC sur le port 8555
```

*Le web corrige le nom et relance go2rtc ; le téléphone retrouve le Pi quand la correction lui est arrivée (mesures ci-dessous).*

L'alarme de l'app compte 2 minutes depuis le **dernier message reçu**, qui peut dater de 15 s au moment de la coupure. Budget de conception, au pire :

| Étape | Durée au pire |
|---|---|
| Dernier message avant la coupure | 15 s |
| Adresse nouvelle vue deux fois | 4 s |
| Correction chez Infomaniak | 3 s environ |
| Ancienne adresse gardée par le téléphone | 60 s |
| Nouvel essai de l'app | 20 s |
| **Total** | **102 s**, pour une alarme à 120 s |

Il ne restait que 18 s pour l'attribution de l'adresse par la box et la diffusion chez Infomaniak. La tâche 1 n'a pas mesuré l'attribution de l'adresse au Pi par la box : ses mesures partent de l'appel à l'API d'Infomaniak (2026-12-21, Pi sur la box par câble, un `dig` par seconde depuis un Mac après chaque appel, d'abord sur le serveur DNS d'Infomaniak qui sert la zone, puis sur le résolveur DNS de la box ; détail dans le fichier de résultats, section « Diffusion d'une correction »). Une correction met **environ 1 min 10 à arriver chez Infomaniak et jusqu'à environ 2 minutes sur le résolveur DNS de la box**, l'appel lui-même répondant en 3 s. Les causes de ces délais ne sont pas établies. Le budget de conception est donc dépassé, et la décision de l'auteur (D132, amendée le 2026-12-22) est que l'alarme peut sonner à un changement d'adresse, sans certitude : elle sonne à raison, puisque le babyphone est injoignable, et s'arrête seule à son retour. **« L'alarme ne sonne pas » était un but, pas un critère.** Le critère est que **tout reparte sans geste du parent**.

Mesuré à la tâche 11 (Pi sur la box, adresse changée en pleine Sieste, live ouvert) : `/api/health` par le nom en échec pendant 1 min 47 s, live revenu 2 min 4 s après le changement, **sans geste et sans alarme**, caméra jamais « en panne » pendant la relance de go2rtc. Un seul essai, proche des 2 minutes : une diffusion plus lente ferait sonner l'alarme.

### La préparation du Pi

`just prepare-pi` (`system/prepare-pi.sh`, relançable : chaque étape vérifie avant d'agir et dit ce qu'elle a fait) a neuf étapes de plus (sept du lot 7, deux du lot 9), après celles de go2rtc (`docs/features/live.md`), toutes sans `apt upgrade` (D71) :

| Étape | Ce qu'elle fait |
|---|---|
| 8. Paquets | `nginx` et `nftables`, par `apt-get install --no-upgrade`. nginx démarre aussitôt avec la **page par défaut de Debian** sur le port 80 (réseau local seulement, le pare-feu n'y laisse entrer que les adresses privées) jusqu'à la dernière étape |
| 9. Dossier de l'app | `/srv/marmotte/frontend`, à l'utilisateur de Marmotte (celui de `just deploy`, pas root), droits 0755 : nginx (`www-data`) ne peut pas lire un dossier personnel, et `rsync` y envoie l'app |
| 10. Noyau | `/etc/sysctl.d/60-marmotte.conf` (`tcp_retries2 = 8`), appliqué |
| 11. Pare-feu | `nft --check` sur le fichier **avant** de remplacer `/etc/nftables.conf` (l'ancien gardé une seule fois en `.bak`) ; service `nftables` activé ; **rechargé** (jamais redémarré : cela viderait les règles de NetworkManager). Le script demande d'ouvrir une seconde session SSH avant de fermer la première |
| 12. certbot | `uv tool install certbot==5.10.0 --with certbot-dns-infomaniak==0.3.3`, sous l'utilisateur |
| 13. Minuterie | Unité et minuterie installées (l'utilisateur et son dossier remplis), minuterie activée |
| 14. Services (lot 9) | `marmotte-web`, `marmotte-detection`, `marmotte-notifications`, `/run/marmotte` et la règle polkit (depuis le lot 10, unités à chien de garde, et droits de relancer go2rtc et de redémarrer le Pi : `docs/features/surveillance.md`) |
| 15. Réseau (lot 9) | `iw`, `dnsmasq-base`, pays du Wi-Fi, radio, redirection des noms (`docs/features/reseau.md`) |
| 16. nginx | Lit la seule ligne `MARMOTTE_APP_URL` du `.env` du Pi (`~/marmotte/backend/.env`) ; **sautée en le disant** si la variable manque, si l'adresse a un port ou un chemin, ou si le premier certificat n'existe pas encore (renvoi vers le runbook). Sinon, la configuration est remplie dans un fichier temporaire, vérifiée par `nginx -t -c` **avant** la copie (ancienne gardée une seule fois en `.bak`, un fichier refusé laisse l'ancien en service), puis nginx est activé et rechargé ou démarré |

Tant que l'étape 16 est sautée, le script finit par « TERMINÉ, mais nginx reste à configurer » et non plus par « terminé, rien d'autre à faire ». `just deploy` envoie ensuite l'app dans `/srv/marmotte/frontend/` (`rsync -a --delete --chmod=D755,F644`) et s'arrête **avant de construire** si ce dossier n'est pas modifiable.

### Sur le PC

- Pas de nginx sur le PC : sa configuration est testée par la CI (`system/nginx/nginx.conf` lancé pour de vrai). `just web` ne sert plus aucune page de l'app.
- L'app construite, son service worker et les notifications s'essaient avec `npm run build` puis **`npm run preview`** (port 4173, qui relaie `/api` vers `just web` et sert la même `Content-Security-Policy`). Dans `backend/.env`, `MARMOTTE_APP_URL=http://localhost:4173` (là où mène une notification touchée) et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example`. `/push-test/` et `/live-test/` restent sur le port 8000 (Django). Vérifié le 2026-12-15 : les pages, l'API et le flux d'état passent ; les notifications par ce chemin restent à essayer.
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
dig +short sentinelle.<domaine>.fr A          # l'adresse du Pi ; une correction met 1 à 2 minutes à arriver
curl -sS --max-time 10 -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/api/health   # 200
curl -sS --max-time 10 -o /dev/null -w '%{http_code} %{redirect_url}\n' http://sentinelle.<domaine>.fr/   # 301 https://…
```

Mise en place d'un Pi neuf, essais et retour en arrière : `docs/runbooks/tester-le-nom-et-le-https.md`.

### Quand ça ne marche pas

| Symptôme | Cause probable | Où lire |
|---|---|---|
| L'app dit « Le babyphone ne répond pas » et `curl https://<nom>/api/health` répond 502 | Le web est arrêté, nginx tourne | `systemctl start marmotte-web` (à la main : `uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3`) ; l'app repart seule |
| Notification « Babyphone difficile à joindre » ; `dig +short <nom>` donne l'ancienne adresse | Le nom n'a pas pu être mis à jour depuis 5 minutes, et le résolveur ne donne pas les adresses du Pi | Terminal du web : `The name could not be written: DnsRefused: Infomaniak answered HTTP 401…` (jeton refusé ou mal écrit), `DnsUnavailable: …` (pas d'internet, délai, jeton introuvable dans le fichier) ; au plus une ligne par minute et par type d'erreur |
| Avertissement du certificat, ou notification « Certificat bientôt expiré » | Le renouvellement échoue depuis plusieurs jours, ou le Pi n'a pas été branché | `journalctl -u marmotte-certbot -n 50 --no-pager` ; `systemctl list-timers marmotte-certbot.timer` ; `~/.config/marmotte/letsencrypt-logs/letsencrypt.log` |
| `certbot renew` lancé hors d'un terminal semble bloqué | Il attend au hasard jusqu'à 8 minutes (7 min 37 s mesurés) | Attendre, ou ajouter `--no-random-sleep-on-renew` |
| Le renouvellement a réussi mais l'app dit toujours « en retard » | nginx n'a pas rechargé le certificat | `systemctl status marmotte-certbot` ; le fichier `~/.config/marmotte/nginx-reload` existe encore ; `sudo nginx -t` ; `sudo systemctl reload nginx` |
| Un appareil n'obtient plus rien, les autres si | Il dépasse une limite par adresse, ou n'a pas une adresse privée | `sudo grep limiting /var/log/nginx/error.log` (un refus par ligne `[warn]`) ; `curl -w '%{http_code}'` (429) ; `sudo nft list table inet marmotte` (voir « Les limites, et pourquoi ») |
| L'app ne s'ouvre pas après un changement de réseau (Safari « mouline », aucune requête) | La correction du nom met 1 à 2 minutes à arriver, et Safari peut garder l'ancienne réponse (vu quand le `AAAA` du DNS64 est devenu le vrai) | Attendre 2 minutes, puis quitter l'app (ou Safari) et la rouvrir ; `dig +short <nom> AAAA` et `A` montrent ce que voit le réseau |
| Le live ne repart pas après un changement de réseau | go2rtc n'a pas été relancé, ou ne l'a pas été à temps | `journalctl -u go2rtc -n 50 --no-pager` ; le web écrit `go2rtc could not be restarted for the new network` si la relance échoue ; sinon `sudo systemctl restart go2rtc` |
| nginx ne démarre pas ou ne se recharge pas | Configuration refusée | `sudo nginx -t` ; `journalctl -u nginx -n 30 --no-pager` ; `/var/log/nginx/error.log` (niveau `warn`) |
| Après `just prepare-pi`, « nginx reste à configurer » | `MARMOTTE_APP_URL` manque ou a un port, ou le premier certificat n'existe pas | Le message dit lequel ; runbook, étapes du premier certificat |

Les lignes de niveau INFO du web (changement de réseau, `Camera ok`…) n'apparaissent sous Uvicorn qu'avec la configuration des journaux du lot 11 ; les WARNING et ERROR s'affichent déjà.

## Points d'attention

- **Les limites par adresse ne remplacent pas l'appairage** : sans clé, l'API répond 401, et nginx freine les rafales. Les essais de code ont leur propre compte dans le web (`docs/features/appairage.md`).
- **Réinstallation de l'app** : l'adresse perd son `:8443`, donc son origine change : l'app et ses notifications sont à refaire **une fois** sur chaque appareil. Les anciens appareils restaient dans « Téléphones » et comptaient comme destinataires : au lot 8, la migration les supprime.
- **Internet absent** : le nom ne peut pas être corrigé, et un téléphone l'oublie en une minute environ. Risque déjà accepté (D66) ; le DNS local du lot 9 y répondra en partie. Aucune notification ne peut alors partir pour le dire.
- **Limites par adresse en IPv6** : un appareil peut y changer d'adresse à volonté, donc les contourner. Seuls les réseaux où une adresse IPv6 est publiée (un DNS64) sont concernés.
- **Ports UDP au hasard de go2rtc, non filtrés en entrée** (risque accepté, quasi nul) : ils n'existent que si go2rtc a démarré sans son adresse, ce que `network-online` rend rare (au démarrage du 2026-12-22, un seul observé, la réponse de go2rtc portait l'UDP 8555 sur l'IPv4 de la box, sans relance) ; la relance du web ne rattrape pas tout : aucune au tout premier tour. En IPv4, la box ou le téléphone font barrière (NAT) ; en IPv6, tout ce que go2rtc envoie a une limite d'un saut (règle `meta skuid "go2rtc"`, vérifiée sur le Pi à la tâche 11) et meurt au premier routeur ; go2rtc n'accepte un paquet qu'avec les identifiants ICE de la session. Les filtrer demanderait une règle à état (`ct state established`), qui toucherait au DNS, au NTP, au DHCP et au mDNS (dont l'accès au Pi par un câble direct, en `169.254.x.x`).
- **Réseaux qui isolent leurs appareils** (Wi-Fi d'hôtel, certains réseaux invités) : le téléphone n'atteint pas le Pi, quel que soit le nom.
- **Autres opérateurs et Android** : un seul partage de connexion a été observé, celui d'un iPhone, avec un Mac invité (2026-12-21). Android attend le lot 13.
- **Safari a gardé une ancienne réponse du nom** : quand le nom est passé du `AAAA` fabriqué par le DNS64 au vrai `AAAA` (vu après 78 s par le Pi et 103 s par le Mac), Safari « mouline » sans envoyer de requête, sur le Mac et sur l'iPhone qui partage, jusqu'à ce qu'on le quitte. L'adresse gardée n'a été relevée que sur le Mac, où une tentative de connexion restait en attente (`SYN_SENT`) vers l'ancien `AAAA` alors que le système donnait déjà le vrai. **Un vrai changement d'adresse sur la box** (sans DNS64) a été suivi sans geste (tâche 11). Sur un réseau avec DNS64, ce cas précis n'a pas été relevé : le même effet y reste possible, et un `AAAA` permanent n'y changerait rien (D131, revue). **Par précaution, si l'app ne s'ouvre pas au bout de 2 minutes après un changement de réseau, la quitter (ou quitter Safari) et la rouvrir.**
- **go2rtc n'est relancé que si l'IPv4 change** (« Le nom », point 4) : un changement d'IPv6 seul ne coupe pas un live ouvert, et un réseau rejoint ne donne qu'une relance.
- **Après que le Pi a raccroché le partage**, le Mac invité ne l'a pas joint en IPv6 pendant environ 1 min 30 (cause non établie ; la suppression passagère du `AAAA`, corrigée depuis, est une explication possible, non prouvée).
- **Le Wi-Fi du Pi en 2,4 GHz fige la caméra**, connecté ou en recherche de réseaux ; stable en 5 GHz et radio coupée (`docs/plans/resultats-tests-prealables.md`, « Livrable » ; entrée 39 du backlog). En attendant une correction : partage en 5 GHz, ou radio coupée quand le câble porte le Pi.
- **`certbot renew` lancé hors d'un terminal** attend d'abord au hasard, jusqu'à 8 minutes ; `--no-random-sleep-on-renew` s'en passe (la minuterie le fait déjà).
- **Après un rechargement de nginx**, les anciens processus ferment au bout de 30 s les connexions restantes (`worker_shutdown_timeout`), dont les flux d'état, que le navigateur rouvre de lui-même en quelques secondes.
- **Une zone dont la liste d'enregistrements tient sur plusieurs pages** n'est pas lue : le client refuse une réponse paginée plutôt que d'en lire une partie (il recréerait l'enregistrement à chaque tour). La forme des réponses d'Infomaniak a été comparée à celle de la vraie API à la tâche 1 (2026-12-21) : aucune pagination vue sur une zone de 15 enregistrements, `per_page` ignoré. Le refus d'une réponse paginée reste comme garde.
- **Le premier certificat s'obtient à la main**, une fois, et le `.env` du Pi se crée à la main : `just prepare-pi` saute nginx tant que l'un ou l'autre manque.
- **L'heure du Pi** : sans horloge sauvegardée, un Pi rallumé a une heure fausse jusqu'à la synchronisation. Le certificat est alors « inconnu » et rien n'est dit ; l'affichage d'une heure non synchronisée est venu au lot 10 : l'app dit « Le babyphone n'est pas encore à l'heure » et les notifications ne portent pas d'heure (D126, `docs/features/notifications.md`). Le lot 7 vérifie seulement que l'heure se règle (`timedatectl`).
- **Un certificat expiré** coupe l'app : le seul recours est un onglet du navigateur qui passe outre l'avertissement (il n'y a pas de HSTS), ce que l'app installée ne permet sans doute pas.
- **Les tests de nginx** (`backend/marmotte/naming/tests/test_nginx.py`) sont sautés sur un Mac et partout où nginx manque, jamais dans la CI (`CI` défini). La CI a nginx 1.24, le Pi 1.26 : la configuration n'emploie que des directives que les deux connaissent. À lancer **sur le Pi**.
- **go2rtc 1.10** (entrée 24 du backlog) changera peut-être ces limites ; à revoir au passage. Le défaut d'UDP IPv6 y est aussi (lu dans 1.10.0 et 1.11.0, non essayé).

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/naming marmotte/live marmotte/status marmotte/notifications -m "not hardware and not model and not bench"
uv run pytest marmotte/naming/tests/test_nginx.py -v     # un vrai nginx : sur le Pi, ou en CI ; sauté sur un Mac
cd ../frontend && npx vitest --run
```

Tout passe sans réseau, sans attente réelle et sans nginx (horloges et clients injectés ; Infomaniak remplacé par `httpx.MockTransport` ou un faux ; `MARMOTTE_DNS_ZONE` vide dans les tests) :

- **`NameWatcher`** : premier réseau vérifié une fois, adresse lue une seule fois ignorée, adresse nouvelle écrite après deux lectures, réseau qui arrive après le démarrage (le nom est corrigé et le changement dit), enregistrement manquant créé, en double ramené à un seul, rien ne sort tant que l'adresse reste, DNS64 présent puis absent, IPv6 qui tourne à la maison sans effet, délais croissants, notification à 5 minutes une seule fois par incident et seulement si la résolution du nom ne donne pas les adresses du Pi, go2rtc relancé une seule fois par nouvelle IPv4 et jamais pour l'IPv6 seule, relance qui échoue sans arrêter le nom.
- **Client d'Infomaniak**, sur de fausses réponses (`naming/tests/fixtures/infomaniak/`) alignées sur celles de la vraie API à la tâche 1 (`8e63c81` ; valeurs fictives) : enregistrement absent, jeton refusé, réponse illisible, délai dépassé, jeton jamais dans un message.
- **Certificat** : seuils pour 90, 64 et 45 jours, silence des 15 premières minutes, certificat inconnu, début dans le futur, expiré, une notification par semaine même après un redémarrage, lecture d'un certificat expiré servi par un petit serveur TLS local.
- **nginx**, un vrai lancé avec un certificat auto-signé devant un faux Uvicorn : chaque ligne du tableau des adresses, chaque limite, le flux sans tampon, les en-têtes, 502 quand le web est arrêté, et le cas « quatre premières visites en même temps, sans un 429 ».
- **nftables** : la CI lit le fichier (`sudo nft -c -f system/nftables/nftables.conf`, vérification sans l'appliquer).
- **Front** : l'avertissement du certificat, le texte du 429, 502 et 504 lus comme « ne répond pas », le flux fermé rouvert après 3 s.

Vérifié sur le Pi à la tâche 1 (2026-12-21) : une copie du fichier de règles, où `8443` s'ajoute à `443`, se charge sans erreur (`nft -c` puis `nft -f`, SSH resté ouvert) et ne gêne pas l'app d'un invité ; le comportement réel d'Infomaniak (forme des réponses, délais de diffusion). Vérifié sur le Pi à la tâche 11 (2026-12-21 et 22) : la règle de l'utilisateur `go2rtc`, la relance de go2rtc en pleine Sieste et le temps de reprise, le renouvellement forcé et le rechargement de nginx, sa mémoire et son processeur (valeurs : `docs/plans/resultats-tests-prealables.md`, « Livrable », point 10). Ce qui reste : `docs/plans/resultats-tests-prealables.md`, « Reste à tester ».

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `system/nginx/nginx.conf` | La configuration complète de nginx (adresses, limites, en-têtes, flux d'état) |
| `system/nftables/nftables.conf` | Les règles du pare-feu, table `inet marmotte` |
| `system/sysctl/60-marmotte.conf` | `net.ipv4.tcp_retries2 = 8` |
| `system/certbot/marmotte-certbot.service`, `.timer` | Le renouvellement du certificat et sa minuterie |
| `system/prepare-pi.sh` | Les étapes 8 à 16 : paquets, dossier de l'app, noyau, pare-feu, certbot, minuterie, services, réseau, nginx |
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
- Décisions : D93 (nom et API d'Infomaniak), D97 (HTTPS dès le lot 3), D121 à D126 (nginx et certbot, pannes dites aux parents, protections, partage de connexion, heure au lot 10), D129 à D132 (essais à la main : live d'un invité en IPv6 seul, portée de la règle d'un seul saut, `AAAA`, délai d'un changement d'adresse) ; exigences F-43, F-44, F-51 ; entrées 13, 22, 27 et 37 du backlog.
- Voir aussi : `docs/runbooks/tester-le-nom-et-le-https.md` (la procédure), `docs/features/live.md` (go2rtc, le relais), `docs/features/app.md` (l'app, le flux d'état), `docs/features/notifications.md` (les trois notifications), `docs/features/modes-et-etat.md` (le champ `certificate` de l'état), `docs/technique/choix-techniques-et-architecture.md` (§ 6.3, 11, 16.2, 17, 21), `docs/fonctionnel/specs-fonctionnelles.md`, `backend/README.md`.
