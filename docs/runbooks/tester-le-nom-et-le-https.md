# Procédure : mettre en place et essayer le nom et le HTTPS sur le Pi

Dernière vérification : 2026-12-22 · 5db453e

## Résumé

Cette procédure met en route sur le Pi de dev ce que le lot 7 construit (`docs/features/nom-et-https.md`) : nginx et le pare-feu, le premier certificat, l'envoi de l'app, le web derrière nginx, puis chacun des points du livrable : l'app ouverte sans port, le partage de connexion, le changement d'adresse en pleine Sieste, le renouvellement du certificat, la panne du nom, les limites, ce qui reste fermé, et la charge de nginx.

**La procédure a été rejouée sur le Pi les 2026-12-21 et 22** (tâche 11 du plan `docs/plans/2026-12-15-lot-7-nom-https.md`) et corrigée d'après cet essai ; résultats dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 : nom et HTTPS », « Livrable ». **Non rejouées** : les étapes 2 à 4 (jeton, certificat et `.env` déjà en place depuis la tâche 1 ; seul le port a été retiré de `MARMOTTE_APP_URL`). **Point 10** : mesuré avec le live ouvert sur un seul appareil. **Non faits** : le point 2 bis c, l'heure sur le partage (point 6), l'installation et les notifications du nouvel appareil (point 8). Les commandes modifiées depuis l'essai sont marquées « non rejouée ici ».

La tâche 1 a eu lieu le 2026-12-21, **à la main, hors de cette procédure** (sans nginx, sans certbot, sans `just prepare-pi` : un Uvicorn en HTTPS sur le port 8443 et une copie du pare-feu) : elle a rejoué sur le Pi l'API d'Infomaniak, le nom sur le partage de connexion d'un iPhone et sur la box, le live dans ces deux cas et la diffusion d'une correction du nom. Ses mesures sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 : nom et HTTPS », et ont décidé de ce qui reste dans le lot (`docs/features/nom-et-https.md`).

Le nom de domaine réel, le jeton, les adresses du réseau ne sont écrits nulle part dans le dépôt : remplacer `<domaine>`, `<adresse du Pi>`, `<jeton>` et `<adresse e-mail>` à chaque commande.

## Prérequis

- [ ] Le Pi de dev répond en SSH : `ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local` (le nom et la clé par défaut de `just deploy` et de `just prepare-pi`). Plusieurs étapes demandent plusieurs sessions à la fois : ouvrir un nouveau terminal sur le PC et relancer cette commande.
- [ ] Un nom `sentinelle.<domaine>.fr` dans une zone DNS d'Infomaniak que l'auteur contrôle, avec un enregistrement `A` vers une adresse privée du Pi (ou aucun : le web le crée).
- [ ] Un jeton d'API d'Infomaniak avec les droits `dns:read` et `dns:write` : le même sert à certbot (le certificat) et au web (le nom). Il se crée dans le compte d'Infomaniak (celui du lot 0 ou du lot 3, s'il les a), jamais dans le dépôt.
- [ ] Une adresse e-mail pour Let's Encrypt (les avis d'expiration y vont).
- [ ] `just`, `rsync`, `ssh`, `curl`, `dig`, `nc` et `nmap` sur le PC ; `tcpdump` sur le Pi pour le point 2 bis (`sudo apt-get install --no-upgrade tcpdump` s'il manque). **Sur un Mac : GNU rsync 3.2.3 ou plus** (`brew install rsync`, et son dossier avant `/usr/bin` dans le `PATH`) : le `rsync` du Mac refuse `--mkpath` et `--chmod`. Node dans le shell (`nvm use` dans `frontend/`) : `just deploy` construit l'app.
- [ ] Un iPhone et un autre téléphone ou un iPad, sur le Wi-Fi de la maison ; l'iPhone assez chargé pour servir de partage de connexion ; un PC sur le même réseau ; une carte SIM avec de la 4G pour le point 9.
- [ ] Un `sudo` qui marche sur le Pi (son mot de passe, s'il est demandé, se tape dans le terminal de `just prepare-pi`).
- [ ] La caméra et le micro branchés (la nappe de la caméra ne se branche et ne se débranche **jamais sous tension**), et le live déjà essayé (`docs/runbooks/tester-le-live-sur-le-pi.md`).

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["PC"]
        JUST["just prepare-pi<br/>just deploy"]
        CHECK["Contrôles : curl, dig, nmap"]
    end
    subgraph Pi["Pi de dev"]
        PREP["prepare-pi.sh<br/>nginx, pare-feu, certbot"]
        CB["certbot<br/>premier certificat, minuterie"]
        NG["nginx, ports 80 et 443"]
        FILES["/srv/marmotte/frontend"]
        WEB["uvicorn, 127.0.0.1:8000<br/>NameWatcher, CertificateWatcher"]
        G2["go2rtc, port 8555"]
    end
    subgraph Net["Internet"]
        INFO["Infomaniak DNS"]
        LE["Let's Encrypt"]
    end
    PHONES["Téléphones<br/>Wi-Fi, partage, 4G"]
    JUST -- "rsync, sudo" --> PREP
    JUST -- "rsync de l'app" --> FILES
    PREP --> NG
    PREP --> CB
    CB -- "défi DNS" --> INFO
    CB --> LE
    CB -- "recharge" --> NG
    NG --> FILES
    NG --> WEB
    WEB -- "met le nom à jour" --> INFO
    WEB -- "relance" --> G2
    PHONES -- "HTTPS" --> NG
    PHONES -- "live WebRTC" --> G2
    CHECK --> NG
```

*Le PC prépare le Pi et lui envoie l'app ; certbot obtient le certificat par le DNS d'Infomaniak ; le web tient le nom à jour et relance go2rtc ; les téléphones passent par nginx, sauf l'image et le son, qui viennent de go2rtc.*

## Étapes

```mermaid
flowchart TD
    A["1. prepare-pi, premier passage"] --> B["2. Jeton d'Infomaniak"]
    B --> C["3. Premier certificat"]
    C --> D["4. .env du Pi"]
    D --> E["5. just deploy"]
    E --> F["6. prepare-pi, second passage : nginx"]
    F --> G["7. Lancer le web et le reste"]
    G --> H["8. Ouvrir l'app sans port"]
    H --> I["9. Les dix points du livrable"]
    I --> J["10. Noter les résultats"]
```

*Les sept premières étapes mettent le Pi en état ; les suivantes sont l'essai lui-même.*

1. **Préparer le Pi, premier passage.** Depuis le PC, dans le dossier du dépôt (`just prepare-pi` prend les mêmes arguments que `just deploy`, dans l'ordre : l'hôte, puis la clé SSH, sans `nom=`) :

   ```bash
   just prepare-pi
   ```

   Attendu : les étapes des lots précédents (ffmpeg, go2rtc, micro partagé), puis celles du lot 7 : nginx et nftables installés, `/srv/marmotte/frontend` créé, `net.ipv4.tcp_retries2` posé, le pare-feu chargé, certbot installé, la minuterie `marmotte-certbot.timer` activée. L'étape du pare-feu écrit un avertissement : **avant de fermer la session SSH, en ouvrir une seconde** (ces règles ne touchent pas au port 22, mais c'est le seul moyen de ne pas se retrouver dehors si une erreur s'est glissée). Le script finit par « TERMINÉ, mais nginx reste à configurer : … » (pas de `.env`, ou pas de certificat) : c'est normal à ce stade. Un redémarrage demandé (« TERMINÉ, mais le redémarrage est nécessaire ») se fait : `sudo reboot`, puis refaire l'étape. Sur le Pi, tant que nginx n'est pas configuré, **la page par défaut de Debian répond sur le port 80** (réseau local seulement, le pare-feu n'y laisse entrer que les adresses privées).

   Contrôle : `sudo nft list table inet marmotte` montre les ensembles `tcp4`, `tcp6` et la chaîne `input` ; `systemctl list-timers marmotte-certbot.timer` montre la prochaine échéance ; `sysctl net.ipv4.tcp_retries2` affiche `8`.

2. **Poser le jeton d'Infomaniak, sur le Pi.** *Un Pi de dev qui a servi au lot 3 a peut-être déjà le fichier et le certificat* (`ls -l ~/.config/marmotte/infomaniak.ini ~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/`) : s'ils existent, **sauter les étapes 2 et 3** après avoir vérifié que le fichier a les droits `600`, une valeur nue et un jeton aux droits `dns:read` et `dns:write`, et que le certificat est lisible (`openssl x509 -noout -enddate -in …/fullchain.pem`, contrôle de l'étape 3). Sinon, le fichier est lu par certbot (le certificat) **et** par le web (le nom) :

   ```bash
   mkdir -p ~/.config/marmotte
   (umask 077; nano ~/.config/marmotte/infomaniak.ini)
   ```

   Dans le fichier, une seule ligne, la valeur **nue** (ni guillemets, ni espace de fin, ni commentaire sur la ligne : l'API répond 401 sinon) :

   ```ini
   dns_infomaniak_token = <jeton>
   ```

   Vérifier : `stat -c '%a' ~/.config/marmotte/infomaniak.ini` affiche `600`. Le jeton ne passe ni par la ligne de commande ni par l'historique du shell ; il ne va jamais dans le dépôt.

3. **Obtenir le premier certificat, sur le Pi, une fois.** Les trois dossiers de certbot sont dans le dossier de l'utilisateur : pas besoin de `root`. D'abord à blanc (`--dry-run`, serveur d'essai de Let's Encrypt, rien d'enregistré), puis pour de bon :

   ```bash
   ~/.local/bin/certbot certonly --dry-run \
     --authenticator dns-infomaniak \
     --dns-infomaniak-credentials ~/.config/marmotte/infomaniak.ini \
     --config-dir ~/.config/marmotte/letsencrypt \
     --work-dir ~/.config/marmotte/letsencrypt-work \
     --logs-dir ~/.config/marmotte/letsencrypt-logs \
     --agree-tos --no-eff-email --email <adresse e-mail> \
     -d sentinelle.<domaine>.fr
   ```

   Si un certificat de ce nom existe déjà, certbot s'arrête sur une question (« You have an existing certificate… » : 1 pour le garder, 2 pour le renouveler et le remplacer) : **répondre 1** et passer au contrôle ci-dessous. Sous `--dry-run`, répondre 2 ne fait que simuler ; mais sur la commande réelle (sans `--dry-run`), 2 remplace un certificat valable et compte pour la limite de Let's Encrypt (5 certificats identiques par semaine) : ne répondre 2 que si le certificat doit vraiment être renouvelé. Attendu : environ 2 minutes d'attente (le plugin laisse 120 s au DNS pour se propager), puis « The dry run was successful ». Relancer **sans** `--dry-run` : « Successfully received certificate », avec `fullchain.pem` et `privkey.pem` sous `~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/`. Si la commande échoue (jeton refusé, droits du fichier, nom inconnu), la cause est dans `tail -n 40 ~/.config/marmotte/letsencrypt-logs/letsencrypt.log`. Un « 401 » presque toujours : le jeton a des guillemets ou un commentaire (étape 2).

   Contrôle : `openssl x509 -noout -subject -issuer -enddate -in ~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/fullchain.pem` donne le nom, Let's Encrypt comme émetteur, et une fin dans environ 90 jours (Let's Encrypt passe à 64 jours à partir du 2027-02-10, puis à 45 en 2028 : rien dans Marmotte ne suppose une durée).

4. **Écrire le `.env` du Pi, avant `just deploy`.** Même procédure que `docs/runbooks/tester-les-notifications-sur-iphone.md` (étape 4) : voir d'abord s'il existe (`ls -l ~/marmotte/backend/.env`), ne pas le remplacer s'il existe. Les variables du lot 7, **sans port** :

   ```bash
   DJANGO_ALLOWED_HOSTS=sentinelle.<domaine>.fr
   MARMOTTE_APP_URL=https://sentinelle.<domaine>.fr
   MARMOTTE_DNS_ZONE=<domaine>.fr
   ```

   `MARMOTTE_DNS_CREDENTIALS` garde sa valeur par défaut (`~/.config/marmotte/infomaniak.ini`). Le nom de `MARMOTTE_APP_URL` doit être un **sous-nom** de la zone : le web refuse de démarrer sinon. Un `.env` écrit avant le lot 7 contient `MARMOTTE_APP_URL=https://sentinelle.<domaine>.fr:8443` : **retirer `:8443`**, sinon `just prepare-pi` saute nginx.

5. **Envoyer le back et l'app.** Depuis le PC :

   ```bash
   cd frontend && nvm use && cd ..
   just deploy
   ```

   Attendu : l'app construite sur le PC (`npm ci`, `npm run build`), puis envoyée avec le back ; l'app arrive dans `/srv/marmotte/frontend/`, pas dans le dossier du back ; la migration s'applique. Si la recette s'arrête avec « /srv/marmotte/frontend n'est pas modifiable sur marmotte-dev.local : lancer d'abord `just prepare-pi`. » (le nom de l'hôte est celui que `just deploy` a reçu ; l'erreur de `ssh`, s'il y en a une, s'affiche au-dessus), c'est l'étape 1 qui manque. Contrôle : `ssh … 'ls /srv/marmotte/frontend | head'` montre `index.html`, `assets`, `sw.js`.

6. **Préparer le Pi, second passage : nginx.** Depuis le PC : `just prepare-pi`. Attendu : « étape sautée » n'apparaît plus ; `/etc/nginx/nginx.conf installée pour sentinelle.<domaine>.fr (vérifiée par nginx -t avant la copie)`, l'ancienne gardée dans `/etc/nginx/nginx.conf.bak` ; nginx activé, démarré ou rechargé ; la dernière ligne est « terminé, rien d'autre à faire ». Un troisième passage ne change rien (« déjà identique », « déjà actif »).

   Contrôle, sur le Pi : `sudo nginx -t` (« syntax is ok ») ; `ss -Hltn 'sport = :443'` montre un écouteur ; depuis le PC, `curl -sS --max-time 10 -o /dev/null -w '%{http_code} %{redirect_url}\n' http://sentinelle.<domaine>.fr/` répond `301 https://sentinelle.<domaine>.fr/`.

7. **Lancer le web, la détection et le service des notifications, sur le Pi, détachés de la session SSH.** Aux points 2 à 4, la session SSH tombe : des services lancés dedans **meurent avec elle**. *Forme non rejouée ici* (à l'essai : `setsid nohup ~/.local/bin/uv run … >> log 2>&1 < /dev/null &` depuis `~/marmotte/backend`). Le chemin complet de `uv` est nécessaire (absent du `PATH` d'un shell non interactif), et pas de `cd … && … &` devant : le sous-shell créé tiendrait la session SSH ouverte.

   *Amendé le 2026-12-26 (lot 9)* : `just prepare-pi` et `just deploy` lancent maintenant les trois programmes comme **services** (démarrage avec le Pi, relance seule). Pour en lancer un à la main, arrêter d'abord son service (`systemctl stop marmotte-web`, `marmotte-detection` ou `marmotte-notifications`, sans `sudo`), et le relancer après (`systemctl start …`). Sinon, leur journal se lit avec `journalctl -u marmotte-<nom> -f`. **Cette étape ne sert plus** : les services survivent à la coupure de la session SSH et au redémarrage. Vérifier seulement `systemctl is-active marmotte-web marmotte-detection marmotte-notifications`. Les commandes ci-dessous et `pkill` ne valent que services arrêtés (un service tué par `pkill` repart seul) ; `~/marmotte-web.log` se lit alors avec `journalctl -u marmotte-web`.

   ```bash
   setsid nohup sh -c 'cd ~/marmotte/backend && exec ~/.local/bin/uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3' >> ~/marmotte-web.log 2>&1 < /dev/null &
   setsid nohup sh -c 'cd ~/marmotte/backend && exec ~/.local/bin/uv run python -m marmotte.detection --alsa micro' >> ~/marmotte-detection.log 2>&1 < /dev/null &
   setsid nohup sh -c 'cd ~/marmotte/backend && exec ~/.local/bin/uv run python -m marmotte.notifications' >> ~/marmotte-notifications.log 2>&1 < /dev/null &
   ```

   `--timeout-graceful-shutdown 3` : le flux d'état ne se ferme jamais seul, l'arrêt l'attendrait sinon. Suivre : `tail -f ~/marmotte-web.log`. Arrêter (*non rejoué ici*) : `pkill -f 'marmotte.asgi'`, `pkill -f 'marmotte.detection'`, `pkill -f 'marmotte.notifications'`, ou `kill -TERM -- -<pid>` (le groupe créé par `setsid`).

   Attendu, dans `~/marmotte-web.log` : `Uvicorn running on http://127.0.0.1:8000` (**pas** `0.0.0.0` : seul nginx parle au web) ; aucune erreur de démarrage (une `ImproperlyConfigured` dit que le nom n'est pas un sous-nom de la zone). Depuis le PC : `curl -sS --max-time 10 https://sentinelle.<domaine>.fr/api/health` répond `{"status": "ok", "version": …}`. Les journaux INFO du web ne s'affichent pas sous Uvicorn avant le lot 11 : les lignes `The network of the Pi is now …` n'apparaîtront pas, les WARNING si (`The name could not be written: …`).

   Le nom a-t-il été écrit ? Depuis le PC : `dig +short sentinelle.<domaine>.fr A` donne l'adresse du Pi (une à deux minutes après le démarrage du web : c'est le délai de diffusion mesuré à la tâche 1, voir `docs/features/nom-et-https.md`, « Le temps d'un changement d'adresse »).

8. **Ouvrir l'app sans port.** Sur l'iPhone, dans Safari : `https://sentinelle.<domaine>.fr` (sans `:8443`). **Réinstaller l'app** : l'adresse a changé d'origine, l'ancienne app installée (avec `:8443`) et ses notifications ne marchent plus ; la retirer de l'écran d'accueil, puis « Ajouter à l'écran d'accueil », l'ouvrir, activer les notifications. *Amendé le 2026-12-24 (lot 8)* : avant les notifications, **rejoindre le nid** (« Ajouter un appareil » sur un appareil du nid, puis « Rejoindre le nid ») ; cela prend une place. Dans « Téléphones », **désactiver les anciens appareils** (ils comptent encore comme destinataires). Attendu : l'app s'ouvre, l'état est « connecté », le live s'ouvre.

   Contrôle sur le PC : `curl -sS --max-time 10 -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/` répond `200` ; `curl -sS --max-time 10 -I https://sentinelle.<domaine>.fr/ | grep -i 'content-security-policy\|server\|strict-transport'` montre la politique de sécurité, un `server: nginx` sans numéro de version et **aucun** `Strict-Transport-Security`.

9. **Les dix points du livrable** (l'auteur coche ; noter chaque résultat, en gardant l'heure au chronomètre quand une durée est demandée). Dans une session SSH de plus, `journalctl -u go2rtc -f` pour suivre go2rtc.

   **Si le Pi n'a aucun Wi-Fi de la maison** (Ethernet et partage seulement, le cas de l'essai) : le filet de retour est de **rebrancher le câble**, à côté du Pi ; le point 3 se fait par l'Ethernet et le point 4 avec le partage à la place du Wi-Fi de la maison (détail à chaque point).

   **Avant un live sur le Wi-Fi (points 2 et 4)** : en 2,4 GHz la caméra se fige (entrée 39 du backlog). Le faire en 5 GHz (partage d'iPhone : couper « Maximiser la compatibilité », puis relancer le partage). *Amendé le 2026-12-26 (lot 9)* : quand le câble a internet, le babyphone éteint lui-même son Wi-Fi, une fois `marmotte-setup` créé (vu sur le Pi le 2026-12-27) ; sans ce profil, et **seulement quand le câble porte le Pi et la session SSH** : `sudo nmcli radio wifi off` (à rallumer avec `on`). **Jamais pour les points 2 et 4** : la session SSH passe par ce Wi-Fi, et un Pi sans écran serait coupé.

   **Filet avant chaque changement de réseau (points 2, 3 et 4).** Ces points changent le réseau du Pi **par la session SSH qui passe par ce réseau** : si elle tombe et qu'il ne revient pas, il n'y a plus de moyen d'y accéder sans écran. Relever le nom de la connexion de la maison : la colonne `NAME` de `nmcli connection show`, et c'est le profil **par lequel passe la session SSH**, ici le profil du Wi-Fi de la maison (le câble est débranché pour les points 2 et 3 ; au point 4 aussi, le Wi-Fi est ce qui reste). Puis, **avant** chaque changement :

   ```bash
   sudo systemd-run --on-active=20min nmcli connection up "<connexion de la maison>"
   ```

   Une minuterie systemd à usage unique, indépendante de la session SSH, remonte la connexion de la maison dans 20 minutes : le Pi revient seul si l'accès est perdu. La commande affiche le nom de la minuterie (`run-r….timer`) ; l'arrêter (`sudo systemctl stop run-r….timer`, `systemctl list-timers` la retrouve) **seulement quand le Pi est revenu à la maison et que la session SSH y répond**, car `nmcli connection up` sur un profil déjà actif le réactive : une minuterie oubliée couperait le réseau quelques secondes au milieu d'un point suivant. À réarmer avant le changement suivant. Pour une mesure qui doit durer plus de 20 minutes, armer le filet avec un délai plus long (`--on-active=40min`) : à 20 minutes, la minuterie ramènerait le Pi à la maison au milieu de la mesure.

   - [ ] **1. La box.** L'app s'ouvre sans port depuis l'iPhone et depuis un second appareil ; une alerte (faire pleurer un enregistrement devant le micro, ou la détection avec `--wav`) arrive en notification ; le live s'ouvre. Attendu : tout passe, la notification se touche et ouvre `/live` sur `https://sentinelle.<domaine>.fr`.
   - [ ] **2. Le partage de connexion.** La tâche 1 a déjà mesuré `A` seul (avec le Mac invité ; l'essai de l'iPhone est faussé et non refait), puis `A` et `AAAA`, puis avec le pare-feu chargé (`docs/plans/resultats-tests-prealables.md`, section « Lot 7 ») ; ici, le Pi sur le partage de connexion de l'iPhone, avec la branche déployée et une caméra stable. **Dans cet ordre** : **débrancher le câble Ethernet** (avec le câble, le nom suit l'adresse de l'Ethernet, que Linux préfère, et le partage n'est pas essayé), rouvrir la session SSH par l'adresse du Wi-Fi si elle passait par celle de l'Ethernet (relever cette adresse **avant** de débrancher : `ip -4 addr show wlan0`, ou passer par `marmotte-dev.local`), **armer le filet** (ci-dessus), puis seulement `sudo nmcli --ask device wifi connect "<nom du partage>"` (le mot de passe se tape à l'invite : il n'entre ni dans l'historique du shell ni dans `ps`). Le Pi quitte le Wi-Fi de la maison et **la session SSH tombe** : **garder un écran et un clavier branchés au Pi, ou le PC sur le même partage** (SSH sur ce partage n'est pas garanti : le Mac n'y avait que `192.0.0.2` en IPv6 seul). Contrôler : `nmcli -t -f NAME,DEVICE connection show --active` ; `ip -4 addr show wlan0` (une adresse `172.20.10.x` : go2rtc la retire, le relais la remet) ; `ip -6 addr show scope global`. Attendu : le nom suit l'adresse du Pi en une à deux minutes (`dig +short sentinelle.<domaine>.fr A`, et `AAAA` si le réseau a un DNS64, vide sinon) ; un appareil dont Safari a gardé l'ancienne réponse (constat de la tâche 1 quand le `AAAA` du DNS64 est devenu le vrai ; probable ici aussi) n'ouvre l'app qu'une fois quitté ; l'app et le live s'ouvrent **depuis l'iPhone qui partage** et **depuis un invité** (un iPad, un second téléphone). Noter les délais. Les valeurs attendues et leurs raisons : `docs/features/nom-et-https.md`, « Le partage de connexion ». **Revenir à la maison à la fin** : `sudo nmcli connection up "<connexion de la maison>"` (depuis l'écran et le clavier, ou depuis le PC sur le partage), vérifier que la session SSH répond de nouveau sur l'adresse de la maison (`ip -4 addr show wlan0`), et **alors seulement** arrêter la minuterie du filet.
   - [ ] **2 bis. La limite d'un seul saut.** Sur le Pi, la chaîne `output` de `sudo nft list table inet marmotte` montre la règle de l'utilisateur `go2rtc`, en plus de celle des ports 80, 443 et 8555. Trois contrôles, dans cet ordre ; le premier ne dépend pas de l'état de go2rtc.

     **a. L'utilisateur `go2rtc`.** Un datagramme UDP IPv6 envoyé par cet utilisateur, depuis un port au hasard, vers une adresse de documentation qui n'atteint personne. L'envoi demande une route IPv6 par défaut (le Pi a une IPv6 globale) ; `sudo -u` n'a pas besoin d'un shell, donc le `nologin` de `go2rtc` ne gêne pas. Dans un premier terminal, la capture :

     ```bash
     sudo tcpdump -vv -Q out -ni any 'ip6 and udp dst port 9' -c 1
     ```

     Dans un second, l'envoi :

     ```bash
     sudo -u go2rtc python3 -c "import socket; socket.socket(socket.AF_INET6, socket.SOCK_DGRAM).sendto(b'x', ('2001:db8::1', 9))"
     ```

     Attendu : le paquet capturé porte `hlim 1`. Témoin : relancer la capture, puis la même commande sans `-u go2rtc` (`sudo python3 -c …`) : une autre valeur que 1 (64 à l'essai ; une annonce de routeur peut changer la limite par défaut), la règle ne vise que go2rtc. Si l'envoi de go2rtc porte `hlim 64`, la règle de l'utilisateur ne l'attrape pas : le noter, et vérifier dans `sudo nft list table inet marmotte` que l'utilisateur a bien été résolu au chargement.

     **b. Le SYN-ACK du port 8555, sans live ouvert.** Le noyau l'envoie d'ordinaire depuis la socket qui écoute, mais, quand ses files sont pleines, il répond par un SYN-ACK « à cookie » **sans aucune socket**, que `meta skuid` ne voit pas (la règle du port 8555 est là pour lui). Avec `tcp_syncookies=2`, chaque nouvelle connexion TCP, celle du live comprise, passe par des cookies ; la valeur d'origine se remet juste après l'essai. On force ce cas :

     ```bash
     cat /proc/sys/net/ipv4/tcp_syncookies         # valeur d'origine, à noter (1 d'ordinaire) ; `sysctl` sans sudo est introuvable
     sudo sysctl net.ipv4.tcp_syncookies=2          # cookies toujours envoyés, IPv6 compris
     sudo tcpdump -vv -ni any 'ip6 and tcp port 8555'   # les deux sens
     ```

     Pendant que `tcpdump` écoute, depuis un appareil du **même réseau** que le Pi (le PC, par exemple) : `nc -6 -z -w 3 <IPv6 du Pi> 8555`. Attendu : le SYN-ACK du Pi (`Flags [S.]` ou `[S.E]`) porte `hlim 1` (le SYN entrant, lui, garde 64). Capturer dans les deux sens : à l'essai, `-Q out` n'a pas vu le SYN-ACK. Un `tcpdump` redirigé vers un fichier n'écrit qu'à la fin (`-c` atteint ou délai). Arrêter `tcpdump` (Ctrl-C), puis **remettre la valeur d'origine** : `sudo sysctl net.ipv4.tcp_syncookies=<valeur d'origine>` (le réglage ne survit de toute façon pas à un redémarrage).

     **c. Le live d'un invité en IPv6 seul, sur le partage d'un iPhone.** Il passe par TCP, sur le port 8555. Live ouvert : `sudo tcpdump -vv -ni any -Q out 'ip6 and tcp src port 8555' -c 20`. Attendu : `hlim 1`.
   - [ ] **3. L'adresse change en pleine Sieste, live ouvert.** **Le câble Ethernet reste débranché et la session SSH passe par le Wi-Fi** : avec le câble, l'adresse qui change serait celle du Wi-Fi, que le nom ne suit pas, et l'essai ne prouverait rien. **Sans Wi-Fi de la maison**, à l'inverse : câble branché, radio coupée, et le profil Ethernet à la place de celui du Wi-Fi ci-dessous (autre adresse réservée dans la box, puis `sudo systemd-run sh -c 'nmcli connection down "<profil Ethernet>"; nmcli connection up "<profil Ethernet>"'`). Lancer une Sieste, ouvrir le live sur l'iPhone. Depuis le PC, relever l'état à intervalles réguliers :

     ```bash
     while true; do printf '%s ' "$(date +%T)"; curl -sS --max-time 3 -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/api/health || echo échec; sleep 2; done
     ```

     Changer l'adresse du Pi : armer le filet, réserver une **autre** adresse pour lui dans la box (bail DHCP), puis sur le Pi lancer la paire **détachée de la session SSH**, qui passe par cette connexion et pourrait tomber avec elle avant la seconde commande : `sudo systemd-run sh -c 'nmcli connection down "<connexion de la maison>"; nmcli connection up "<connexion de la maison>"'` (la même connexion que celle du filet). **La session SSH tombe un instant** : la rouvrir sur la nouvelle adresse (ou par `marmotte-dev.local`). Ou passer d'un réseau à l'autre (point 2). Attendu **sans aucun geste** : le web écrit le nouveau nom, go2rtc est relancé (`journalctl -u go2rtc` montre l'arrêt et le redémarrage), l'app retrouve l'état, puis l'image du live. Relever : le délai de retour de l'état, puis celui de l'image ; si **l'alarme sonne** (elle sonne après 2 minutes sans nouvelles ; le budget de conception est de 102 s au pire, mais l'alarme peut sonner, la diffusion du nom étant proche des 2 minutes ; à la tâche 11, pas d'alarme) ; si la caméra passe par « en panne » pendant la relance de go2rtc (possible quelques secondes : la grâce de 15 s ne couvre que le premier tour du web). Si l'image ne revient pas, `sudo systemctl restart go2rtc` à la main et le noter. Mesuré à la tâche 11 (entrée 22 du backlog) : live revenu en 2 min 4 s, caméra jamais « en panne ».
   - [ ] **4. Ethernet et Wi-Fi ensemble, puis câble retiré.** (Sans Wi-Fi de la maison : le partage de connexion à sa place, en 5 GHz.) Le Pi branché en Ethernet **et** sur le Wi-Fi de la maison : `ip -4 route show default` montre deux routes ; `dig +short sentinelle.<domaine>.fr A` donne l'adresse de l'Ethernet (Linux préfère le câble). Armer le filet (ci-dessus), puis retirer le câble : **la session SSH ouverte par l'adresse de l'Ethernet tombe** (la rouvrir par l'adresse du Wi-Fi ou par `marmotte-dev.local`). Attendu : le nom donne l'adresse du Wi-Fi en une à deux minutes, le live se rouvre. Remettre le câble : le nom revient à l'Ethernet.
   - [ ] **5. Le renouvellement.** À blanc, sur le Pi : `~/.local/bin/certbot renew --dry-run --config-dir ~/.config/marmotte/letsencrypt --work-dir ~/.config/marmotte/letsencrypt-work --logs-dir ~/.config/marmotte/letsencrypt-logs` (« Congratulations, all simulated renewals succeeded »). Hors d'un terminal, `certbot renew` attend d'abord un délai au hasard (7 min 37 s mesurés, jusqu'à 8 min) ; dans un terminal, non. Puis un renouvellement **forcé**, live ouvert (Let's Encrypt limite les certificats identiques à 5 par semaine : une seule fois). Relever le numéro de série avant (`echo | openssl s_client -connect sentinelle.<domaine>.fr:443 -servername sentinelle.<domaine>.fr 2>/dev/null | openssl x509 -noout -serial -enddate`), puis :

     ```bash
     ~/.local/bin/certbot renew --force-renewal --config-dir ~/.config/marmotte/letsencrypt --work-dir ~/.config/marmotte/letsencrypt-work --logs-dir ~/.config/marmotte/letsencrypt-logs --deploy-hook "touch ~/.config/marmotte/nginx-reload"
     sudo systemctl start marmotte-certbot.service
     ```

     La seconde commande ne renouvelle rien (rien n'est dû) mais sa dernière ligne, `ExecStartPost`, voit le fichier témoin, recharge nginx et l'efface : c'est le chemin que la minuterie suivra. Relire le numéro de série : **il a changé**, le live ouvert **continue** (un rechargement garde les connexions en cours), `ls ~/.config/marmotte/nginx-reload` ne trouve plus le fichier. Puis `systemctl list-timers marmotte-certbot.timer` : la prochaine échéance est dans 12 heures au plus. Après une heure, l'état (`curl -sS -b /tmp/marmotte-cookie-pi https://sentinelle.<domaine>.fr/api/state`, champ `certificate` ; le cookie s'obtient comme à la ligne « L'API demande un appareil appairé » des Points d'attention) donne `expires_in_days` à environ 90 et `renewal_late: false`.
   - [ ] **6. L'heure.** Redémarrer le Pi (`sudo reboot`) : depuis le lot 9, les trois services repartent seuls ; attendre qu'ils soient actifs **avant de lire le résultat** (le certificat et l'état viennent du web). Puis `timedatectl` : « System clock synchronized: yes » et « NTP service: active », sur la box **et** sur le partage de connexion. Noter le délai entre l'allumage et « yes » (à la tâche 11, sur la box : 37 s, l'horloge d'abord en retard d'environ 13 s). Pendant les 15 premières minutes après le démarrage, le web lit le certificat mais ne dit rien (`renewal_late` reste faux) ; un Pi à l'heure fausse donne `expires_in_days: null`.
   - [ ] **7. Le jeton faux.** Garder le bon fichier : `cp -p ~/.config/marmotte/infomaniak.ini ~/infomaniak.ini.bon` ; y mettre un jeton inventé (même forme, valeur nue) ; changer l'adresse du Pi (point 3). Attendu : `~/marmotte-web.log` contient `The name could not be written: DnsRefused: Infomaniak answered HTTP 401…`, au plus une ligne par minute ; **la notification « Babyphone difficile à joindre » arrive après 5 minutes** (au premier essai manqué au-delà, soit jusqu'à une minute de plus), une seule, à condition que le Pi joigne le résolveur du réseau (le web y vérifie que le nom est faux avant de prévenir) ; `dig +short sentinelle.<domaine>.fr A` donne encore l'ancienne adresse. Remettre le bon fichier (`cp -p ~/infomaniak.ini.bon ~/.config/marmotte/infomaniak.ini`, puis le supprimer : `rm ~/infomaniak.ini.bon`) : le web corrige le nom **en une minute au plus**, sans être relancé (le `dig` ne le voit que 1 à 2 minutes plus tard). Ne pas lancer certbot pendant cet essai (il lit le même fichier).
   - [ ] **8. Une rafale, pendant une Sieste, live ouvert sur l'iPhone.** Depuis le PC (une autre adresse que celle de l'iPhone **et que celle du nouvel appareil** ; lancée depuis le Pi lui-même, la rafale le charge, 12 à 15 à l'essai). Pour l'alerte, jouer le pleur fort et près du micro, et noter l'heure de son début (entrée 40 du backlog) :

     ```bash
     seq 300 | xargs -P 20 -I{} curl -sS -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/api/health | sort | uniq -c
     # 12 flux d'état d'un coup, pour dépasser le plafond de 10
     for i in $(seq 12); do curl -sS -N --max-time 15 -b /tmp/marmotte-cookie-pi -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/api/state/events & done; wait
     ```

     Attendu : des `429` au milieu des `200` (la première commande) ; sur les 12 flux, 10 ouverts (`200`, coupés par `--max-time`) et 2 `429` ; **le live de l'iPhone et l'alerte restent intacts** ; pendant la rafale, **un nouvel appareil installe l'app du premier coup** (un navigateur privé sur un second téléphone : ouvrir l'adresse, installer, activer les notifications), sans erreur « Trop de demandes ». Chaque 429 laisse **une ligne `[warn]`** dans le journal d'erreurs de nginx (`access_log` est éteint) : `sudo grep -E 'limiting (requests|connections)' /var/log/nginx/error.log` (nginx écrit dans ce fichier, pas dans le journal de systemd) ; attendu : des lignes `limiting requests, excess: …` après la première commande, `limiting connections by zone …` après les 12 flux. Le compte du client, comme ci-dessus, reste la référence.
   - [ ] **9. Par adresse IP, depuis l'extérieur, et les ports.** Depuis le PC : `curl -sS -k --max-time 8 -o /dev/null -w '%{http_code}\n' https://<adresse du Pi>/` : **la négociation TLS est refusée** (erreur curl 35 attendue, pas de page : noter celle qui s'affiche) ; `curl -sS --max-time 8 -o /dev/null -w '%{http_code}\n' http://<adresse du Pi>/` : **connexion fermée sans réponse** (erreur 52). Depuis la **4G** (le PC sur le partage de l'iPhone, Wi-Fi de la maison éteint), vers l'adresse IPv6 publique du Pi (`ip -6 addr show scope global` sur le Pi ; **ne la noter nulle part dans le dépôt**) : `curl -6 -sS -k --max-time 8 https://[<adresse IPv6 du Pi>]/` : **aucune réponse** (délai dépassé). Un intermédiaire (box ou opérateur) peut accepter la connexion TCP sur 80 et 443 sans rien renvoyer : pour le distinguer du Pi, essayer une adresse inexistante du même `/64`, qui doit faire pareil. Relever les ports ouverts, depuis le PC : `nmap -Pn -p 22,80,443,1984,8000,8554,8555 <adresse du Pi>`, et sur le Pi : `ss -Hltnu`. Attendu : seuls 22, 80, 443 et 8555 répondent ; 1984, 8000 et 8554 ne répondent pas du PC (ils n'écoutent que sur `127.0.0.1`). Un invité d'un autre réseau (4G, IPv4) n'obtient rien non plus : les règles jettent tout ce qui ne vient pas d'une adresse privée.
   - [ ] **10. La charge de nginx, live ouvert sur deux appareils.** Sur le Pi : `ps -o pid,rss,pcpu,cmd -C nginx` et `top -b -n 1 -u www-data | head -15`, puis la mémoire disponible (`free -m`) et la température (`vcgencmd measure_temp`). Attendu : nginx pèse quelques dizaines de Mo au plus et un pourcentage négligeable du processeur (le live ne passe pas par lui ; à la tâche 11 (un seul appareil) : maître 10,6 Mo, ouvriers 7 à 9 Mo, 0 %).

10. **Noter les résultats** dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 », sans le domaine réel, les adresses du réseau, ni le jeton : les délais, les mesures du partage de connexion, le comportement de l'alarme et de la caméra à la relance de go2rtc, la charge de nginx, les ports. Ajuster les valeurs de `docs/features/nom-et-https.md` que les mesures changent, et reporter au backlog ce qui sort du lot.

## Vérification

La procédure est réussie quand :

- [ ] `just prepare-pi` passe trois fois, le dernier passage ne changeant rien ; `sudo nginx -t` est bon ; `sudo nft list table inet marmotte` montre la table ;
- [ ] un certificat de Let's Encrypt est servi pour le nom, lu par `openssl s_client`, et le renouvellement à blanc réussit ;
- [ ] l'app s'ouvre en `https://sentinelle.<domaine>.fr`, sans port, sur la box et sur le partage de connexion, depuis l'iPhone qui partage et depuis un invité ;
- [ ] le live et les notifications marchent par ce chemin ;
- [ ] ce que le Pi envoie en IPv6 depuis le port 8555 et depuis l'utilisateur `go2rtc` porte `hlim 1` (point 2 bis) ;
- [ ] un changement d'adresse en pleine Sieste est suivi **sans geste** (nom, go2rtc, état, image), les délais relevés ;
- [ ] un jeton faux donne la notification du nom après 5 minutes, et le jeton remis fait corriger le nom par le web en une minute (visible au `dig` 1 à 2 minutes plus tard) ;
- [ ] une rafale donne des 429 sans toucher au live ni à l'alerte, et un nouvel appareil s'installe du premier coup ;
- [ ] par adresse IP et depuis internet, rien ne répond ; seuls 22, 80, 443 et 8555 sont ouverts ;
- [ ] les résultats sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 7 ».

## Rollback / Annulation

- **Le web, la détection, les notifications** : `systemctl stop marmotte-<nom>` (lot 9) ; lancés à la main, les arrêter comme à l'étape 7.
- **Le pare-feu** : `sudo nft delete table inet marmotte` retire d'un coup toutes les règles de Marmotte (et rien d'autre) ; au redémarrage, elles reviennent avec `/etc/nftables.conf`. L'ancien fichier est dans `/etc/nftables.conf.bak` (gardé une seule fois, au premier passage) : `sudo cp /etc/nftables.conf.bak /etc/nftables.conf` et `sudo systemctl reload nftables`, ou `sudo systemctl disable --now nftables` pour ne plus rien charger. Si une session SSH ne répond plus après le chargement : l'autre, ouverte exprès, sert à `sudo nft delete table inet marmotte`.
- **nginx** : l'ancienne configuration est dans `/etc/nginx/nginx.conf.bak` (gardée une seule fois) : `sudo cp /etc/nginx/nginx.conf.bak /etc/nginx/nginx.conf && sudo nginx -t && sudo systemctl reload nginx`. Pour l'arrêter : `sudo systemctl disable --now nginx` (l'app n'est plus servie du tout : le web ne la sert plus depuis le lot 7).
- **Le noyau** : `sudo rm /etc/sysctl.d/60-marmotte.conf`, puis `sudo sysctl net.ipv4.tcp_retries2=15` (la valeur par défaut de Linux), ou au prochain démarrage.
- **Le renouvellement automatique** : `sudo systemctl disable --now marmotte-certbot.timer`. Le certificat reste en place, jusqu'à sa fin.
- **Le nom** : vider `MARMOTTE_DNS_ZONE` dans le `.env` du Pi et relancer le web : plus aucune écriture chez Infomaniak (l'enregistrement reste tel quel, à corriger à la main dans le compte).
- **Le jeton** : un jeton qui a servi pendant l'essai se révoque dans le compte d'Infomaniak.
- **Le certificat d'essai** (`--dry-run`) n'enregistre rien. Un vrai certificat s'efface avec `~/.local/bin/certbot delete --cert-name sentinelle.<domaine>.fr` (avec les trois dossiers), **mais seulement après avoir remis l'ancienne configuration de nginx** (`.bak`, ci-dessus) **et l'avoir rechargée** : tant que nginx pointe vers le certificat, sa suppression fait échouer le prochain rechargement et le prochain démarrage de nginx.
- **`just deploy` et `just prepare-pi`** se rejouent à volonté (depuis le lot 10, quand les deux ont changé : `deploy` d'abord) : le premier n'écrase ni `.env`, ni `.data/`, ni le modèle ; le second remet la configuration du dépôt.
- **Ce que ce retour en arrière ne défait pas** : les paquets `nginx` et `nftables` (`sudo apt-get remove`, à la main), le dossier `/srv/marmotte/frontend` et l'app qu'il contient, les fichiers de l'unité et de la minuterie de certbot (`/etc/systemd/system/marmotte-certbot.service` et `.timer`, que `disable --now` laisse en place), certbot lui-même (`uv tool uninstall certbot`), le jeton et le dossier `~/.config/marmotte/`, les `.bak`, l'enregistrement DNS du nom chez Infomaniak, et le profil du partage de connexion que `nmcli --ask device wifi connect` a enregistré (son mot de passe n'est lisible que par `root`) : le retirer après les essais par `sudo nmcli connection delete "<nom du partage>"`, **une fois le Pi revenu sur le réseau de la maison** : le supprimer tant qu'on est connecté par lui coupe la connexion.

## Points d'attention

- **Les corrections issues de l'essai des 2026-12-21 et 22 n'ont pas été rejouées telles qu'écrites** : une erreur ou un résultat différent se corrige ici, avec une mention datée.
- **Le Wi-Fi du Pi en 2,4 GHz fige la caméra** (étape 9, avant les points 2 et 4).
- **Safari a gardé une ancienne réponse du nom** (tâche 1) : quand le nom est passé du `AAAA` fabriqué par le DNS64 au vrai `AAAA`, Safari « mouline » sans envoyer de requête, sur le Mac et sur l'iPhone qui partage, jusqu'à ce qu'on le quitte. Un vrai changement d'adresse sur la box a été suivi sans geste ; sur un réseau avec DNS64, le même effet reste possible. Ce n'est donc pas un échec de l'essai : attendre 2 minutes, puis quitter l'app (ou Safari) et la rouvrir ; noter le délai.
- **Une seconde session SSH avant de fermer la première**, après le chargement du pare-feu (étape 1) : si la première tombe, c'est la sortie.
- **Le jeton nu** : une ligne `dns_infomaniak_token = <jeton>` sans guillemets ni commentaire. Une valeur entre guillemets, ou suivie d'un commentaire sur la même ligne, est lue telle quelle par certbot et par le web, et l'API d'Infomaniak répond 401.
- **Tant que le certificat manque**, c'est la page par défaut de Debian qui répond sur le port 80 (réseau local seulement), et rien sur le 443. `just prepare-pi` finit alors par « TERMINÉ, mais nginx reste à configurer » ; ce n'est pas une erreur.
- **`MARMOTTE_APP_URL` sans port.** Un `.env` qui garde `:8443` fait sauter l'étape de nginx, et ferait le certificat et l'app pour un nom que personne n'ouvre.
- **Les 429 de nginx s'écrivent dans `/var/log/nginx/error.log`** (une ligne `[warn]` par refus ; `access_log` reste éteint pour la carte SD) : une inondation écrit autant de lignes sur la carte SD que de requêtes refusées ; logrotate (celui de Debian) fait tourner les journaux de nginx chaque jour.
- **Le renouvellement forcé** compte pour la limite de Let's Encrypt (5 certificats identiques par semaine) : une fois suffit.
- **L'app est à réinstaller une fois** sur chaque appareil (l'origine change : `:8443` disparaît), et les anciens appareils restent dans la liste comme destinataires tant qu'on ne les retire pas. *Amendé le 2026-12-24 (lot 8)* : l'écran s'appelle « Appareils », on y retire un appareil, et la mise à jour du lot 8 supprime les anciens.
- **Un test en cours ne se fait pas pendant un renouvellement** : certbot et le web lisent le même fichier de jeton.
- **La session SSH tombe** au changement d'adresse du Pi (point 3) : la rouvrir sur la nouvelle adresse ou par le nom du Pi (`marmotte-dev.local`) ; garder une session au calme sur un autre appareil.
- **L'API demande un appareil appairé** (*amendé le 2026-12-24, lot 8*) : `/api/health` reste publique, mais `/api/state` et `/api/state/events` répondent 401 tout de suite sans clé, et la limite de 10 flux ne serait jamais atteinte. Avant ces points, faire rejoindre le nid au PC (il prend une place), avec un code demandé par « Ajouter un appareil » sur un appareil du nid :

  ```bash
  curl --max-time 65 -c /tmp/marmotte-cookie-pi -H 'Sec-Fetch-Site: same-origin' -H 'Content-Type: application/json' \
    -d '{"nest_name":"<nom du nid>","security_code":"<code de sécurité>","invitation_code":"<code>","device_name":"PC curl"}' \
    https://sentinelle.<domaine>.fr/api/pairing/join
  ```

  Puis retirer « PC curl » et supprimer le fichier à la fin.

## Références

- Issue #9 (lot 7) ; plan : `docs/plans/2026-12-15-lot-7-nom-https.md` (tâches 1, 9 et 11) ; conception : `docs/plans/2026-12-15-lot-7-nom-https-design.md`.
- Décisions : D93, D97, D121 à D126 ; exigences F-27, F-28, F-43, F-44, F-51 ; entrées 13, 22, 27 et 37 du backlog.
- Voir aussi : `docs/features/nom-et-https.md` (le fonctionnement, les limites, les pannes), `docs/runbooks/tester-le-live-sur-le-pi.md`, `docs/runbooks/tester-les-notifications-sur-iphone.md` (certificat, `.env`), `docs/runbooks/tester-l-app.md`, `docs/plans/resultats-tests-prealables.md`.
