# Procédure : tester le live sur le Pi

Dernière vérification : 2026-12-07 · 1807bfd

## Résumé

Cette procédure met le live du lot 5 en route sur le Pi de dev et le passe au crible avec un iPhone (Safari) et un Android (Chrome) : préparation du Pi (go2rtc, micro partagé), page d'essai en HTTPS, puis chacun des points du livrable : délai sous 1 seconde, son, Jour / Nuit, caméra à la demande, pannes, ports fermés, première image. Elle sert à vérifier de bout en bout ce que décrit `docs/features/live.md`. Le HTTPS et le certificat sont ceux du lot 3 (D97) : cette procédure y renvoie au lieu de les répéter.

*Amendé le 2026-12-20 (lot 7)* : le web n'est plus servi en HTTPS par Uvicorn sur le port 8443 : nginx sert sur 443, sans port dans l'adresse, et Uvicorn n'écoute plus que sur `127.0.0.1:8000`. Les étapes 7, 8 et 14 et les adresses ci-dessous sont à jour de ce changement ; les relevés « rejoués » datent d'avant. La mise en place du nom, du certificat et de nginx : `docs/runbooks/tester-le-nom-et-le-https.md`.

Le nom de domaine réel n'est écrit nulle part dans le dépôt : remplacer `<domaine>` et `<adresse du Pi>` à chaque commande. Une commande **non rejouée ici** n'est pas présentée comme vérifiée ; les étapes 1 à 5 l'ont été sur le Pi de dev le 2026-12-04, les étapes 6 à 17 le 2026-12-07 (voir « Points d'attention »).

## Prérequis

- [ ] Le Pi de dev répond en SSH : `ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local` (le nom et la clé par défaut de `just deploy` et de `just prepare-pi`). Plusieurs étapes demandent plusieurs sessions à la fois : ouvrir un nouveau terminal sur le PC et relancer cette commande.
- [ ] Le HTTPS est en place : certificat Let's Encrypt du nom `sentinelle.<domaine>.fr` obtenu sur le Pi, nginx configuré, et `.env` du Pi avec `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` et `MARMOTTE_APP_URL=https://sentinelle.<domaine>.fr` (sans port) : tout cela est dans `docs/runbooks/tester-le-nom-et-le-https.md` (le certificat se renouvelle seul depuis le lot 7 ; sa date se lit par `openssl x509 -noout -enddate -in ~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/fullchain.pem`).
- [ ] La caméra et le micro sont branchés sur le Pi (la nappe de la caméra ne se branche et ne se débranche **jamais sous tension**).
- [ ] Un iPhone (Safari) et un Android (Chrome) sur le même Wi-Fi que le Pi ; un troisième appareil pour filmer ; une pièce qu'on peut rendre sombre.
- [ ] `just`, `rsync` et `ssh` sur le PC, et la branche à tester dans le dossier du dépôt. `tcpdump` sur le Pi pour l'étape 14 (`sudo apt-get install --no-upgrade tcpdump` s'il manque).
- [ ] Un `sudo` qui marche sur le Pi (son mot de passe, s'il est demandé, se tape dans le terminal de `just prepare-pi`).

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["PC"]
        JUST["just deploy et just prepare-pi"]
        CHECK["Contrôles : curl, ports"]
    end
    subgraph Pi["Pi de dev"]
        PREP["prepare-pi.sh<br/>go2rtc, micro partagé"]
        GO["go2rtc<br/>service systemd"]
        NG["nginx, ports 80 et 443"]
        WEB["uvicorn, 127.0.0.1:8000<br/>relais et page d'essai"]
        DET["marmotte.detection<br/>micro"]
        SVC["marmotte.notifications"]
        CAM["Caméra et micro"]
    end
    IPHONE["iPhone<br/>Safari"]
    ANDROID["Android<br/>Chrome"]
    JUST -- "rsync, sudo" --> PREP
    PREP --> GO
    CAM --> GO
    CAM --> DET
    WEB -- "API locale 127.0.0.1:1984" --> GO
    NG --> WEB
    IPHONE -- "HTTPS : offre et état" --> NG
    ANDROID -- "HTTPS : offre et état" --> NG
    GO -- "WebRTC, port 8555" --> IPHONE
    GO -- "WebRTC, port 8555" --> ANDROID
    CHECK --> NG
```

*Le PC prépare le Pi ; les deux téléphones négocient par nginx et le web en HTTPS, puis reçoivent l'image et le son directement de go2rtc.*

## Étapes

```mermaid
flowchart TD
    A["1. just deploy"] --> B["2. Arrêter ce qui tient le micro"]
    B --> C["3. just prepare-pi, premier passage"]
    C --> D{"Redémarrage demandé ?"}
    D -- oui --> D1["sudo reboot"] --> C
    D -- non --> E["4. Second passage"]
    E --> F["5. Contrôler go2rtc"]
    F --> G["6. .env : page d'essai"]
    G --> H["7. Lancer web, détection, notifications"]
    H --> I["8. Ouvrir le live sur les deux téléphones"]
    I --> J{"Image et son ?"}
    J -- non --> J1["Lire la page, le journal de go2rtc"] --> I
    J -- oui --> K["9 à 15. Délai, son, Jour / Nuit, à la demande, pannes, ports, première image"]
    K --> L["16. Démarrage caméra débranchée"]
    L --> M["17. Noter les résultats"]
```

*Le live ne s'essaie qu'une fois go2rtc préparé et les trois programmes lancés ; l'essai caméra débranchée est le dernier, parce qu'il redémarre le Pi.*

1. **Déployer, depuis le PC, à la racine du dépôt.**

   ```bash
   just deploy
   ```

   Attendu, à la fin : `Applying preferences.0003_preferences_day_night... OK` (« No migrations to apply » à un redéploiement), puis la version `0.1.0`. Le déploiement n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet. Le dossier `system/` n'est pas envoyé par `just deploy` : c'est `just prepare-pi` qui le fait. Rejoué sur le Pi de dev le 2026-12-04. *Amendé le 2026-12-20 (lot 7)* : `just deploy` envoie aussi l'app dans `/srv/marmotte/frontend/`, et s'arrête avant de construire si ce dossier n'est pas modifiable (« lancer d'abord `just prepare-pi` ») : sur un Pi qui n'a pas encore passé le script du lot 7, faire l'étape 3 d'abord, puis `just deploy`.

2. **Arrêter ce qui tient le micro ou les ports, sur le Pi.** Avant le premier `just prepare-pi` : la détection, le web, le service des notifications et tout go2rtc lancé à la main (les essais du lot 0 en ont laissé un). Ctrl+C dans leurs sessions, puis :

   *Amendé le 2026-12-26 (lot 9)* : sur un Pi déjà préparé, les programmes sont des services : `systemctl stop marmotte-web marmotte-detection marmotte-notifications` (sans `sudo`). `just prepare-pi` les relance.

   ```bash
   pgrep -a go2rtc
   pgrep -af marmotte.detection
   sudo ss -tulpn | grep -E ':(1984|8554|8555)\b'
   ipcs -m
   ```

   Attendu : les trois premières commandes ne rendent rien. `ipcs -m` ne doit pas montrer de segment de clé `0x00001092` aux droits `600` (le `dsnoop` du lot 0, sans `ipc_gid`) : s'il en reste un après l'arrêt des programmes, **redémarrer le Pi** (`sudo reboot`), c'est le plus simple ; go2rtc ne pourrait pas l'ouvrir sous son utilisateur. L'utilisateur qui lancera la détection doit être dans le groupe `audio` (`id` le montre) : c'est le cas de l'utilisateur par défaut de Raspberry Pi OS.

3. **Premier passage du script de préparation, depuis le PC.**

   ```bash
   just prepare-pi
   ```

   (`just prepare-pi <hôte> <clé ssh>` pour d'autres valeurs : arguments dans l'ordre, sans `nom=`.) Le script s'exécute sur le Pi avec `sudo`, dans le terminal de la commande. Attendu, une ligne par étape, préfixée de son nom : la machine préparée (`marmotte-dev`), ffmpeg (« installé » ou « déjà installé »), go2rtc 1.9.15 installé dans `/usr/local/bin/go2rtc`, l'utilisateur `go2rtc` créé, `/var/lib/go2rtc/go2rtc.yaml` copié, l'ancien `/etc/asound.conf` du lot 0 gardé dans `/etc/asound.conf.bak` avec l'avertissement sur l'ancien `dsnoop`, les trois lignes de `config.txt` « déjà présente » (elles y sont depuis le lot 0 ; sinon « [all] écrite avant les lignes de Marmotte », « ajoutée » et « redémarrage nécessaire »), `go2rtc.service` installée, activée, « démarré », puis « actif » et, depuis le lot 7, les étapes de nginx, du pare-feu et de certbot (`docs/features/nom-et-https.md`) ; tant que le premier certificat n'existe pas, le script finit par « TERMINÉ, mais nginx reste à configurer » (et non plus « terminé, rien d'autre à faire »), ce qui n'empêche pas go2rtc. Un échec s'arrête avec `ERREUR :` et la cause (réseau, empreinte inattendue, listes de paquets à rafraîchir par `sudo apt-get update`). Si le script finit par « le redémarrage est nécessaire », faire `sudo reboot`, attendre que le Pi réponde, puis relancer `just prepare-pi`. Rejoué sur le Pi de dev le 2026-12-04 : tout s'installe au premier passage, sans redémarrage.

4. **Second passage, web arrêté.**

   ```bash
   just prepare-pi
   ```

   Attendu : seulement des lignes « déjà … », « déjà actif, rien à changer » et « terminé, rien d'autre à faire » (ou « nginx reste à configurer » tant que le premier certificat manque : voir le runbook du lot 7) ; aucune relance. Si le web avait tourné et changé le préchargement, go2rtc a réécrit sa configuration : une ligne « copiée depuis le dépôt » puis « relancé » est alors normale. Rejoué le 2026-12-04.

5. **Contrôler go2rtc, sur le Pi.**

   ```bash
   systemctl status go2rtc --no-pager
   id go2rtc
   sudo ss -tulpn | grep go2rtc
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:1984/api/config
   curl -s 'http://127.0.0.1:1984/api/streams?src=baby'
   ```

   Attendu : le service est `active (running)` et `enabled` ; `id go2rtc` montre les groupes `video` et `audio` ; 1984 et 8554 en TCP sur `127.0.0.1` seulement, 8555 en TCP et UDP sur toutes les interfaces (les 80 et 443 de nginx, eux, ne sont pas ceux de go2rtc) ; `/api/config` répond `404` ; `/api/streams?src=baby` montre un producteur vidéo `video, recvonly, H264` dont `bytes_recv` monte d'un appel à l'autre et un producteur son `audio, recvonly, OPUS/48000/2` (le flux est préchargé, la caméra tourne). Ne jamais ajouter `video` ni `audio` à cette adresse : go2rtc compterait un spectateur de plus.

   Le micro est bien partagé : go2rtc tournant, lancer la détection sur le micro un instant (`cd ~/marmotte/backend && uv run python -m marmotte.detection --alsa micro --print`, Ctrl+C après quelques secondes) : aucune erreur « device busy » ni de droits, et `ipcs -m` montre le segment `0x00001092` aux droits `660` (`ipcs -m -c`, sans la colonne de la clé, donne son propriétaire et son groupe : `audio`). Enfin, les trois tests du vrai matériel, **le web arrêté ou la caméra permanente** (avec la caméra à la demande, la surveillance du web retire le préchargement que le test met, et le test peut échouer) : `cd ~/marmotte/backend && uv run pytest -m hardware marmotte/live` donne `3 passed` (caméra `ov5647` listée ; `pinctrl` bascule et relâche GPIO 17 ; go2rtc reçoit de la vidéo) et laisse GPIO 17 en jour. Si la caméra ne s'ouvre pas sous l'utilisateur `go2rtc` : `journalctl -u go2rtc -n 50 --no-pager`, `ls -l /dev/video* /dev/media* /dev/dma_heap/` et `id go2rtc` (un groupe de plus peut manquer : le noter). Rejoué sur le Pi de dev le 2026-12-04.

6. **Ajouter la page d'essai au `.env` du Pi.** Ne **pas** remplacer le fichier (la commande de création du lot 3 l'écraserait) : `nano ~/marmotte/backend/.env`, y ajouter `MARMOTTE_LIVE_TEST_PAGE=true`. `MARMOTTE_GO2RTC_URL` reste absent (la valeur par défaut est la bonne) et `MARMOTTE_SIMULATION` aussi : le Pi lit son vrai matériel. Vérifier sans montrer la clé : `cut -d= -f1 ~/marmotte/backend/.env` donne les noms, dont `MARMOTTE_LIVE_TEST_PAGE`. Le `.env` n'est lu qu'au démarrage de chaque programme : à relancer s'ils tournent déjà.

7. **Lancer le web, la détection et le service des notifications, sur le Pi, dans trois sessions SSH** (nginx est déjà devant : `docs/runbooks/tester-le-nom-et-le-https.md`).

   *Amendé le 2026-12-26 (lot 9)* : `just prepare-pi` et `just deploy` lancent maintenant les trois programmes comme **services** (démarrage avec le Pi, relance seule). Pour en lancer un à la main, arrêter d'abord son service (`systemctl stop marmotte-web`, `marmotte-detection` ou `marmotte-notifications`, sans `sudo`), et le relancer après (`systemctl start …`). Sinon, leur journal se lit avec `journalctl -u marmotte-<nom> -f`. Ici, arrêter les trois avant les trois sessions, et les relancer à la fin de l'essai.

   Session A, le web (`--timeout-graceful-shutdown 3` : la page d'essai garde une connexion SSE ouverte, que l'arrêt attendrait sinon) :

   ```bash
   cd ~/marmotte/backend
   uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3
   ```

   *Amendé le 2026-12-20 (lot 7)* : sans `--host`, `--port` ni certificat : Uvicorn écoute sur `127.0.0.1:8000` en HTTP, et nginx lui transmet les requêtes. Avant le lot 7, la commande portait `--host 0.0.0.0 --port 8443` et le certificat de Let's Encrypt.

   Session B, la détection sur le micro : `cd ~/marmotte/backend && uv run python -m marmotte.detection --alsa micro 2>&1 | tee -ia ~/marmotte-detection.log`. Session C, le service des notifications : `cd ~/marmotte/backend && uv run python -m marmotte.notifications 2>&1 | tee -ia ~/marmotte-notifications.log`.

   Attendu : `Uvicorn running on http://127.0.0.1:8000` ; depuis le PC, `curl --max-time 10 https://sentinelle.<domaine>.fr/api/health` répond `{"status": "ok", "version": "0.1.0"}`. Puis, depuis le PC, l'état de la caméra (**la commande de cette procédure pour lire l'état**, à rejouer à chaque étape) :

   ```bash
   curl -s --max-time 5 -b /tmp/marmotte-cookie https://sentinelle.<domaine>.fr/api/state | python3 -c "import json, sys; d = json.load(sys.stdin); print(d['mode'], d['camera'])"
   ```

   *Amendé le 2026-12-24 (lot 8)* : sans cookie, cette commande répond 401 : appairer d'abord `curl` (`docs/features/appairage.md`, « Appeler l'API à la main ») en gardant son cookie dans `/tmp/marmotte-cookie`, le fichier que lit cette commande, et, avant l'étape 8, faire **rejoindre le nid dans le navigateur** qui ouvrira `/live-test/`.

   Attendu, quelques secondes après le lancement du web : `setup {'status': 'ok', 'failure_accepted': False, 'day_night': 'day'}` (la caméra est `ok` dès le premier tour de la surveillance si go2rtc envoie déjà des images ; sinon `unknown` pendant la grâce de 15 s au plus, puis `ok`). Les lignes INFO des programmes (`Camera ok`, `Live opened …`) n'apparaissent pas sous Uvicorn avant le lot 11 : on lit l'état par cette commande ou par la page d'essai.

8. **Ouvrir le live sur les deux téléphones.** Sur l'iPhone, dans Safari (un onglet suffit), et sur l'Android, dans Chrome : `https://sentinelle.<domaine>.fr/live-test/` (*lot 8* : d'abord ouvrir `https://sentinelle.<domaine>.fr/` dans **ce même** navigateur et « Rejoindre le nid » ; l'onglet Safari prend sa propre place, à part de l'app installée). Toucher « Ouvrir le live » (le son ne démarre qu'après ce toucher). Attendu : l'image et le son du babyphone, « Live ouvert : image et son. », « Première image : X s après le toucher » (noter X), et dans « État du babyphone » : flux d'état « connecté », mode « Mise en place », caméra « En marche », image « Jour : en couleur ». Si le live ne s'ouvre pas, la page dit pourquoi (« Le live est indisponible » : go2rtc ne répond pas, `systemctl status go2rtc` ; « La connexion du live a été perdue » : le téléphone n'atteint pas le port 8555 du Pi, vérifier qu'il est sur le même Wi-Fi) ; le volet « Dernière réponse SDP » montre ce que go2rtc a répondu. Garder l'écran des téléphones allumé pendant les mesures : un téléphone verrouillé coupe sa connexion.

9. **Livrable 1, le délai : moins d'une seconde, son compris et synchronisé.** Les deux téléphones montrent le live en même temps. Devant la caméra, afficher sur l'écran du PC une horloge au centième, par exemple dans un terminal :

   ```bash
   bash -c 'while true; do printf "\r%s" "$(date +%H:%M:%S.%N | cut -c1-11)"; done'
   ```

   Filmer avec le troisième appareil, dans un même plan, l'écran du PC et l'écran d'un téléphone qui montre le live de cet écran ; en prendre le plus de photos ou d'images fixes possible. Le délai est l'écart entre l'heure réelle affichée sur le PC et l'heure vue dans le live du téléphone, sur la même image du film (relever plusieurs images, les chiffres des centièmes sont flous). Le faire pour chacun des deux téléphones. Attendu : moins de 1 s (F-28) ; au lot 0, l'essai de go2rtc seul donnait déjà moins de 1 s. Pour le son : taper dans les mains devant la caméra et le micro, en filmant les mains et l'écran du téléphone : le claquement entendu sur le téléphone et la main vue à l'écran doivent coïncider (écart non perceptible, à relever sur le film).

10. **Livrable 2, le son : canal gauche seul.** Parler à environ 1 m du micro, puis se taire : le son du téléphone est clair, mono, sans grésillement ni écho. Comparer le niveau à celui du lot 0, où la source son `#raw=-ac 1` faisait la moyenne avec le canal muet et perdait 6 dB : la parole doit sonner nettement plus fort qu'alors (environ 6 dB de plus). Mesure facultative, depuis le Pi, en lisant le flux par le RTSP local (en caméra permanente, sans effet sur la caméra ; commande non rejouée ici) : `ffmpeg -hide_banner -rtsp_transport tcp -i rtsp://127.0.0.1:8554/baby -vn -t 10 -af volumedetect -f null -` pendant que quelqu'un parle, puis lire `mean_volume` et `max_volume`, à noter avec la distance.

11. **Livrable 3, Jour / Nuit dans une pièce sombre.** Rendre la pièce sombre, live ouvert sur les deux téléphones. Sur l'un, toucher « Nuit » dans « Réglages ». Attendu : l'image passe aussitôt en noir et blanc sur **les deux** téléphones (l'état arrive par le flux SSE) et le live ne se coupe pas (même connexion, le son continue, aucun « nouvel essai ») ; les LED infrarouges éclairent la scène ; sur le Pi, `pinctrl get 17` affiche `17: op -- pn | lo // GPIO17 = output` (la colonne de commande dit `--`, pas `dl`). Le flux brut est rose ou violet, seul l'écran le grise : normal. Toucher « Jour » : l'image revient en couleur sans coupure, `pinctrl get 17` affiche `17: ip    pn | hi // GPIO17 = input`. L'état `camera.day_night` se lit avec la commande de l'étape 7. Ne jamais commander GPIO 17 à la main avec `op dh` : 3,3 V abîmerait le filtre (1,8 V).

12. **Livrable 4, la caméra à la demande, et la nouvelle tentative du client.** Sur une page, cocher « Caméra à la demande », fermer le live sur les deux téléphones (« Fermer »), puis sur le Pi :

    ```bash
    pgrep rpicam-vid
    ```

    Attendu : au bout de quelques secondes, plus de `rpicam-vid` (la caméra est éteinte) ; relever le délai. L'état de la caméra (commande de l'étape 7) est `standby`, **pas** `failed` : une veille n'est pas une panne. Ouvrir le live sur un téléphone : relever « Première image » (le délai d'ouverture, F-31 : quelques secondes) ; `pgrep rpicam-vid` rend de nouveau un numéro ; la caméra est `ok`. Ouvrir sur le second : la caméra tourne déjà, l'image doit venir plus vite (relever aussi ce délai). Fermer sur le premier : la caméra reste allumée tant que le second regarde. Fermer sur le second : `rpicam-vid` s'éteint (noter le délai depuis le départ du dernier téléphone). **Fermer puis rouvrir aussitôt** (toucher « Fermer » puis « Rouvrir » sans attendre) : la caméra n'est peut-être pas encore libérée, go2rtc saute alors la source vidéo et la première réponse n'a pas d'image ; la page affiche « Caméra pas encore prête, nouvel essai… », ferme sa connexion, attend 1,5 s et en ouvre une neuve ; l'image revient. Le volet « Dernière réponse SDP » dit « Essai 2 » quand la nouvelle tentative a eu lieu. Attendu : l'image revient, la caméra n'est jamais `failed` ; si la caméra était déjà libre, la première tentative suffit, sans message. **Après un « Essai 2 », fermer le live dans les 20 s, puis surveiller `/api/state` (commande de l'étape 7) pendant 35 s : jamais `failed`.** La première tentative, abandonnée par la page, reste listée par go2rtc environ 30 s : `curl -s 'http://127.0.0.1:1984/api/streams?src=baby'` montre un consommateur `webrtc/json` en `http` seulement, **sans `remote_addr`**, qui disparaît de lui-même ; elle n'est pas un spectateur, donc ne doit rien changer à l'état. Répéter trois ou quatre fois, en variant le temps entre la fermeture et la réouverture, et noter chaque cas. Décocher ensuite « Caméra à la demande » : `rpicam-vid` revient en une ou deux secondes (le préchargement est remis), la caméra repasse `unknown` puis `ok`.

13. **Livrable 5, les pannes** (caméra permanente, case « Caméra à la demande » décochée).

    1. *go2rtc arrêté.* Sur le Pi : `sudo systemctl stop go2rtc`. Attendu : en quelques secondes (la dernière image a 5 s), la caméra est `failed` (commande de l'étape 7 ; la page dit « En panne »). *Amendé le 2026-12-29 (lot 10)*, non rejoué ici : ne pas le relancer. Le web le redémarre lui-même environ 15 s après l'arrêt (`journalctl -u marmotte-web` : `restarting go2rtc with systemctl` ; web lancé à la main : la même ligne dans sa session), et la caméra redevient `ok` au bout de quelques secondes ; ouvrir le live : image et son. La relance suivante attend au moins 2 min (`docs/features/surveillance.md`). Pour garder go2rtc arrêté, arrêter d'abord le web (`systemctl stop marmotte-web`, ou Ctrl+C), et le relancer après.
    2. *Piste vidéo coincée.* Sur le Pi, figer la caméra : `sudo kill -STOP $(pgrep rpicam-vid)`. Dans les 30 secondes, attendre que la caméra soit `failed` (environ 5 s), puis ouvrir le live sur un téléphone. Attendu : go2rtc garde sa source vidéo figée (le processus est suspendu, il n'est pas relancé) et répond quand même par une piste vidéo qui ne portera pas d'image ; le relais répond `video: false`. La page affiche « Caméra pas encore prête, nouvel essai… », puis, au second essai, « Live ouvert : son seul. » et « Caméra indisponible, son seul », avec le son, **audible aussi sur l'iPhone (Safari) comme sur Chrome** : la page ne branche alors que la piste son (Safari ne joue pas le son d'un flux dont la piste vidéo ne reçoit aucune image) ; la vidéo reste noire. Le volet « Dernière réponse SDP » montre la ligne vidéo en `a=sendonly` (et non `a=inactive`, qui est la réponse d'une caméra absente) alors que la page dit « réponse sans vidéo » : c'est le cas de la piste coincée. *Amendé le 2026-12-29 (lot 10)*, non rejoué ici : avec un spectateur, le web redémarre go2rtc 10 s après l'ouverture du live (2 min au moins après une relance précédente), ce qui coupe le live et remplace le `rpicam-vid` suspendu ; un « Rouvrir » donne alors image et son, sans `kill -CONT`. Si le processus est encore suspendu : `sudo kill -CONT $(pgrep rpicam-vid)`. Noter aussi ce qui arrive si on laisse la caméra figée plus de 30 s sans spectateur : le web remet alors le préchargement (`PRELOAD_RETRY_S`) ; dire si la caméra repart seule (c'est l'entrée 23 du backlog : un `rpicam-vid` figé n'est pas relancé par go2rtc).
    3. *Pi démarré caméra débranchée* : à faire **en dernier** (étape 16).

14. **Livrable 6, les ports et internet** (`ss` et la seconde capture non rejoués ici). Ports, depuis le PC (bash, 2 s d'attente) :

    ```bash
    for port in 1984 8554 8555 80 443; do
      timeout 2 bash -c "exec 3<>/dev/tcp/<adresse du Pi>/$port" 2>/dev/null && echo "$port : ouvert" || echo "$port : fermé"
    done
    ```

    Attendu : `8555 : ouvert` (et `80 : ouvert` et `443 : ouvert`, nginx, depuis le PC : le pare-feu du lot 7 ne laisse entrer que les adresses privées) ; **`1984 : fermé` et `8554 : fermé`**. Le port UDP 8555 n'a pas de test aussi simple : c'est le live qui le prouve. Internet, pendant que le live est ouvert sur les deux téléphones, sur le Pi :

    ```bash
    sudo ss -tunp | grep go2rtc
    sudo tcpdump -n -i any -c 100 'udp port 3478 or udp port 19302'
    sudo tcpdump -n -i any -c 200 'ip and not (net 10.0.0.0/8 or net 172.16.0.0/12 or net 192.168.0.0/16 or net 169.254.0.0/16 or net 224.0.0.0/4 or host 255.255.255.255)'
    ```

    Attendu : `ss` ne montre pour go2rtc, hors écoute, que `127.0.0.1` et les adresses des téléphones de la maison ; la première capture (STUN de Google et de Cloudflare, supprimés par `ice_servers: []`) ne voit aucun paquet (Ctrl+C après une minute) ; la seconde ne montre aucune adresse publique liée au live (le NTP, le DNS ou les notifications d'un autre programme peuvent apparaître : les reconnaître, ils ne viennent pas de go2rtc). Si la box donne de l'IPv6, les adresses globales des téléphones apparaissent côté IPv6 : vérifier que ce sont celles des téléphones.

15. **Livrable 7, la première image.** Caméra permanente, fermer puis rouvrir le live une dizaine de fois sur un téléphone, en laissant passer quelques secondes entre chaque : relever chaque « Première image : X s après le toucher » (go2rtc attend la prochaine image complète : jusqu'à 2 s avec `--intra 50` à 25 images par seconde). Si l'ouverture paraît lente, essayer `--intra 25` :

    ```bash
    sudo sed -i 's/--intra 50/--intra 25/' /var/lib/go2rtc/go2rtc.yaml
    sudo systemctl restart go2rtc
    ```

    puis refaire les relevés. Si `--intra 25` est retenu, le changer dans `system/go2rtc/go2rtc.yaml` du dépôt (commit à part, avec l'accord de l'auteur) : un prochain `just prepare-pi` remet la configuration du dépôt. Le débit et la fluidité sont à regarder aussi (la charge du Pi : `top`).

16. **Livrable 5 (suite), le Pi démarré caméra débranchée.** Arrêter les trois programmes (Ctrl+C), `sudo poweroff`, **attendre l'extinction complète puis couper l'alimentation**, débrancher la nappe de la caméra **hors tension**, rebrancher l'alimentation. Dès que le Pi répond en SSH (le délai de 2 min court depuis l'allumage, pas depuis le lancement du web), relancer le web, la détection et le service des notifications (étape 7), puis relever l'état toutes les dix secondes avec la commande de l'étape 7. Attendu : `starting`, `startup_remaining_s` qui descend depuis 120 (le champ est dans l'état complet : `curl … /api/state`) ; la caméra est `unknown` pendant la grâce de 15 s, puis `failed` ; la mise en place (`setup`) arrive **au bout de 2 minutes** (le démarrage n'attend pas plus), caméra toujours `failed` : c'est l'avertissement de F-60 (l'app l'affichera au lot 6). Ouvrir le live sur un téléphone : go2rtc saute la source vidéo qui ne démarre pas (D111), la réponse n'a pas de vidéo, la page tente une seconde fois, puis affiche « Live ouvert : son seul. » et « Caméra indisponible, son seul », avec le son. Ensuite : `sudo poweroff`, couper l'alimentation, **rebrancher la nappe hors tension**, rallumer.

    *Amendé le 2026-12-29 (lot 10)*, non rejoué ici : tant qu'un téléphone regarde, le web redémarre go2rtc (10 s après l'ouverture du live, puis au plus tôt 2, 10 et 30 min après), ce qui coupe le live : toucher « Rouvrir ».

17. **Noter les résultats** dans `docs/plans/resultats-tests-prealables.md`, section « Lot 5 », sans le domaine réel ni les adresses du réseau : le délai de chaque téléphone, les premières images, le niveau du son, le comportement de la nuit, les délais d'ouverture et d'extinction en caméra à la demande, ce qu'ont donné la nouvelle tentative et la piste coincée, les ports et la capture, le démarrage caméra débranchée. Ajuster si besoin `CAMERA_*`, `PRELOAD_RETRY_S`, `#killtimeout` ou `--intra` (commit à part, accord de l'auteur) ; reporter au backlog ce qui sort du lot.

## Vérification

La procédure est réussie quand :

- [ ] `just prepare-pi` passe deux fois, le second passage ne changeant rien ; `go2rtc` est actif sous son utilisateur ; la détection lit toujours le micro pendant que go2rtc tourne ; les trois tests `hardware` passent ;
- [ ] le live s'ouvre sur l'iPhone (Safari) et l'Android (Chrome) en même temps, avec l'image et le son ;
- [ ] le délai est sous 1 s sur les deux téléphones (chronomètre filmé), le son synchronisé avec l'image ;
- [ ] le son est clair, du canal gauche seul, et son niveau est noté face à celui du lot 0 ;
- [ ] « Nuit » met le filtre (`pinctrl get 17`) et passe les deux écrans en noir et blanc aussitôt, sans couper le live ; « Jour » les remet ;
- [ ] la caméra à la demande est `standby` sans spectateur, s'allume à l'ouverture (délai relevé), s'éteint au départ du dernier téléphone, et une fermeture suivie d'une réouverture aussitôt redonne l'image, sans panne ;
- [ ] `systemctl stop go2rtc` donne `failed`, puis le web le relance et la caméra redevient `ok` ; la piste coincée donne le son seul avec le message ; le Pi démarré caméra débranchée arrive en mise en place au bout de 2 minutes avec la caméra `failed`, et le live s'ouvre avec le son seul et le message ;
- [ ] depuis le PC, seul 8555 répond (1984 et 8554 fermés) ; aucun paquet STUN ni connexion de go2rtc vers internet pendant le live ;
- [ ] la première image est relevée ; `--intra 25` est essayé si l'ouverture paraît lente ;
- [ ] les résultats sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 5 ».

## Rollback / Annulation

- **Programmes du web, de la détection, des notifications** : Ctrl+C dans chaque session ; rien ne reste en tâche de fond.
- **Page d'essai** : retirer `MARMOTTE_LIVE_TEST_PAGE=true` du `.env` du Pi (ou le passer à `false`) et relancer le web : `/live-test/` répond alors 404.
- **Réglages de l'app** : redécocher « Caméra à la demande » et toucher « Jour » (ce sont des réglages de la base, gardés après un redémarrage).
- **Caméra figée** : `sudo kill -CONT $(pgrep rpicam-vid)` ou `sudo systemctl restart go2rtc`. **Caméra débranchée** : jamais sous tension.
- **`--intra`** : `sudo sed -i 's/--intra 25/--intra 50/' /var/lib/go2rtc/go2rtc.yaml` puis `sudo systemctl restart go2rtc` (ou rejouer `just prepare-pi`, qui remet la configuration du dépôt).
- **go2rtc et la préparation du Pi** (non rejouée ici) : `sudo systemctl disable --now go2rtc` arrête le live (depuis le lot 10, arrêter d'abord `marmotte-web`, qui le relancerait) ; le `asound.conf` d'avant est dans `/etc/asound.conf.bak` (`sudo cp /etc/asound.conf.bak /etc/asound.conf` le remet, mais go2rtc ne pourrait plus partager le micro avec la détection) ; le binaire, l'utilisateur `go2rtc` et son dossier `/var/lib/go2rtc` s'enlèvent à la main. Les lignes de `config.txt` y sont depuis le lot 0 et y restent. Ce n'est pas réversible sans effort et inutile : `just prepare-pi` se rejoue à volonté.
- **`just deploy`** peut être rejoué à volonté : il n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet. La migration `preferences.0003` ajoute le champ `day_night` ; elle n'a pas besoin d'être annulée.

## Points d'attention

- **Ce qui a été rejoué.** Le 2026-12-04, avec l'auteur sur le Pi de dev : `just prepare-pi` (premier passage complet sans redémarrage, second passage sans changement), le service `go2rtc`, les ports (1984 et 8554 sur `127.0.0.1`, 8555 en TCP et UDP), `/api/config` en 404, le flux préchargé avec H.264 et Opus, la détection qui lit `micro` pendant que go2rtc tourne (segment `dsnoop` aux droits 660, groupe `audio`) et les trois tests `hardware`. Sur le PC, par l'auteur dans Firefox avec la fausse caméra : l'ouverture du live, Nuit et Jour sans coupure, la réouverture en caméra à la demande (0,32 s), la nouvelle tentative du client et le son seul. Le 2026-12-07, sur le Pi avec un iPhone (Safari) et Chrome sur un MacBook à la place de l'Android : les étapes 6 à 17. Seuls manquent la mesure du son par `volumedetect`, `ss` et la seconde capture de l'étape 14. Résultats : `docs/plans/resultats-tests-prealables.md`, section « Lot 5 : live (essai sur le Pi) ».
- **Pas d'essai sur Brave** : l'app de l'iPhone tourne dans le moteur de Safari (D84) ; la ligne « Live sur Brave (iPhone) » des résultats du lot 0 est close.
- **Le délai de 2 min du démarrage court depuis l'allumage du Pi**, pas depuis le lancement du web (depuis le lot 9, le service le lance dès l'allumage ; à la main, service arrêté) : lancer les programmes vite après un redémarrage, sinon le mode passe à `setup` au premier tour.
- **Les journaux INFO du web n'apparaissent pas sous Uvicorn** avant le lot 11 : l'état de la caméra se lit par `/api/state` ou la page d'essai. Les WARNING (`Live refused: …`, `go2rtc could not be asked: …`) s'affichent. Le journal de go2rtc est celui de systemd : `journalctl -u go2rtc -f`.
- **Arrêter le web avec des pages ouvertes** : passé les 3 s de `--timeout-graceful-shutdown`, Uvicorn coupe le flux d'état (SSE) et écrit une trace `CancelledError` (« Exception in ASGI application ») : sans conséquence. Le live continue sur les téléphones, car go2rtc les sert directement : le fermer sur la page, ou `sudo systemctl stop go2rtc`.
- **Ne jamais reposter la même offre à go2rtc** : un second essai est toujours une connexion neuve du navigateur ; poster deux fois la même offre fait mourir le live vers 30 s (`docs/features/live.md`).
- **Le module `srtp` de go2rtc** est retiré de sa configuration (`app.modules`) : il aurait pris le port 8443 (qui était celui du web avant le lot 7).
- **L'adresse de la page est son origine** : le nom de domaine, sans port depuis le lot 7 (il y avait `:8443` avant), comme pour les notifications. Les téléphones doivent être sur le même Wi-Fi que le Pi : le WebRTC va directement du Pi au téléphone par l'UDP 8555.
- **Un changement d'adresse IP du Pi pendant l'essai** cassait l'UDP de go2rtc jusqu'à sa relance (entrée 22 du backlog). *Amendé le 2026-12-20 (lot 7)* : le web relance go2rtc de lui-même quand le réseau change, si la zone DNS est réglée (`docs/features/nom-et-https.md`) ; sans zone (le web sur un PC), la relance reste à la main : `sudo systemctl restart go2rtc`. *Amendé le 2026-12-22* : seulement quand l'IPv4 du Pi change.
- **L'API et le live demandent un appareil appairé** (lot 8) : pour un nouveau passage de cette procédure, appairer chaque téléphone avant les points du live.
- **Le certificat Let's Encrypt** se renouvelle seul depuis le lot 7 (minuterie systemd de certbot, `docs/features/nom-et-https.md`) ; il durait 90 jours, sans renouvellement, au lot 3.

## Références

- Issue #7 (lot 5) ; plan : `docs/plans/2026-12-02-lot-5-live.md` (tâches 9 et 10) ; conception : `docs/plans/2026-12-02-lot-5-live-design.md` (section « Livrable sur le vrai matériel »).
- Décisions : D59 à D61 (go2rtc, caméra permanente ou à la demande), D84 (iPhone, Safari), D97 (HTTPS dès le lot 3), D109 à D111 (Jour / Nuit, noir et blanc par l'app, son seul) ; exigences F-27, F-28, F-31, F-60.
- Voir aussi : `docs/features/live.md`, `docs/runbooks/tester-les-notifications-sur-iphone.md` (HTTPS, certificat, `.env`), `docs/plans/resultats-tests-prealables.md` (lot 0 : endurance de go2rtc, micro, vision nocturne ; section « Lot 5 » pour les résultats), `backend/README.md`.
