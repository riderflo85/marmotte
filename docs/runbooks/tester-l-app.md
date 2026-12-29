# Procédure : tester l'app sur le PC et sur les appareils

Dernière vérification : 2026-12-10 · 8c78492

> *Amendé le 2026-12-24 (lot 8)* : l'app ne s'utilise plus sans être appairée (`docs/features/appairage.md`). En partie A, créer d'abord le code de l'étiquette (`cd backend && uv run python manage.py create_label_code`) ; le premier lancement crée le nid. La partie B est celle du lot 6 ; l'appairage sur le Pi est dans `docs/runbooks/tester-l-appairage.md`.

## Résumé

Cette procédure met l'app du lot 6 (`docs/features/app.md`) à l'épreuve en deux temps. D'abord **sur le PC**, avec la simulation du babyphone (fausse caméra, détection sur un fichier) : premier lancement, mise en place, modes, live, coupures, alarme, service worker. Puis **sur le vrai matériel**, le livrable du lot 6 : `just deploy`, l'app installée sur un iPhone qui reçoit une alerte et ouvre le live, l'iPad Pro côte à côte, Chrome sur le PC, les coupures (Wi-Fi de l'appareil, câble du Pi, go2rtc arrêté), l'iPhone en 4G, les trois états du son et l'alarme avec le bouton silencieux, et le niveau du son du live. Le HTTPS et le certificat sont ceux du lot 3, la préparation du Pi et de go2rtc celles du lot 5 : cette procédure y renvoie au lieu de les répéter.

Le nom de domaine réel n'est écrit nulle part dans le dépôt : remplacer `<domaine>` et `<adresse du Pi>` à chaque commande. **Aucune commande de la partie B n'a été rejouée ici** : le livrable sur le Pi, l'iPhone et l'iPad est à faire avec l'auteur, et ses résultats iront dans `docs/plans/resultats-tests-prealables.md`, section « Lot 6 ». La partie A (PC) a été essayée en grande partie par l'auteur le 2026-12-09 dans Brave (voir « Points d'attention » pour ce qui ne l'a pas été).

*Amendé le 2026-12-20 (lot 7)* : l'app n'est plus servie par `just web` (`GET /` y répond 404) ni par Uvicorn en HTTPS sur le port 8443. Sur le PC, l'app construite s'essaie avec `npm run preview` (port 4173, qui relaie `/api` vers `just web`) ; sur le Pi, nginx la sert en HTTPS sur 443, sans port dans l'adresse. Les étapes A1, A7 et B1 à B6 sont à jour de ce changement ; les relevés datent d'avant. Le Pi se met en place par `docs/runbooks/tester-le-nom-et-le-https.md`.

## Prérequis

- [ ] **Partie A (PC)** : `just`, `uv` et Node 24 (`nvm use` dans `frontend/`, qui lit `.nvmrc`) ; `ffmpeg` (prérequis de `just go2rtc`) ; un navigateur (Brave, Firefox ou Chrome ; Chrome pour les notifications sans réglage). Les ports 8000 (l'API) et 4173 (`npm run preview`) libres (sinon `curl` attend sans fin : lancer Uvicorn à la main avec `--port` et changer les adresses).
- [ ] **Partie B (matériel)** : le Pi de dev prêt comme pour `docs/runbooks/tester-le-live-sur-le-pi.md` (go2rtc installé par `just prepare-pi`, caméra et micro branchés ; la nappe de la caméra ne se branche et ne se débranche **jamais sous tension**), le HTTPS (certificat du nom `sentinelle.<domaine>.fr`, nginx configuré) et le `.env` du Pi avec `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` et `MARMOTTE_APP_URL=https://sentinelle.<domaine>.fr`, sans port (`docs/runbooks/tester-le-nom-et-le-https.md`).
- [ ] **Node 24 dans le shell du PC** pour `just deploy` : il construit l'app avant de l'envoyer (`cd frontend && nvm use`, puis revenir à la racine).
- [ ] Un **iPhone** (Safari, iOS 27 comme à l'essai du lot 3), un **iPad Pro** (Safari) et Google Chrome sur le PC, tous sur le même Wi-Fi que le Pi ; un quatrième appareil si on veut filmer.
- [ ] Un **pleur à jouer** devant le micro : une vidéo ou un son de bébé qui pleure sur un téléphone (le pleur du lot 2 était joué à environ 50 cm), ou, à défaut, le fichier `backend/bench/clips/cry-211528.flac` lu par la détection (étape 4).
- [ ] Une session SSH sur le Pi (`ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local`, le nom et la clé par défaut de `just deploy`), et de quoi en ouvrir plusieurs à la fois.

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["PC"]
        VITE["npm run dev, ou npm run build<br/>puis npm run preview : l'app"]
        SIM["just go2rtc, détection sur un fichier :<br/>le babyphone simulé"]
        DEP["just deploy"]
    end
    subgraph Pi["Pi de dev"]
        NG["nginx, ports 80 et 443<br/>l'app"]
        WEB["uvicorn, 127.0.0.1:8000<br/>API, SSE, relais"]
        GO["go2rtc, port 8555"]
        DET["marmotte.detection<br/>micro"]
        NOTIF["marmotte.notifications"]
        CAM["Caméra et micro"]
    end
    IPHONE["iPhone<br/>Safari, puis app installée"]
    IPAD["iPad Pro"]
    CHROME["Chrome sur le PC"]
    VITE --- SIM
    DEP -- "rsync : app construite et back" --> NG
    NG --> WEB
    CAM --> GO
    CAM --> DET
    WEB -- "API locale 127.0.0.1:1984" --> GO
    IPHONE -- "HTTPS : app, état, offre" --> NG
    IPAD -- "HTTPS" --> NG
    CHROME -- "HTTPS" --> NG
    GO -- "WebRTC, port 8555" --> IPHONE
    GO -- "WebRTC, port 8555" --> IPAD
    DET --> NOTIF
    NOTIF -- "Web Push" --> IPHONE
    NOTIF -- "Web Push" --> CHROME
```

*La partie A n'utilise que le PC. En partie B, le PC construit et envoie l'app ; les trois appareils l'ouvrent en HTTPS sur le Pi, reçoivent l'image et le son directement de go2rtc, et les alertes par Apple ou Google.*

## Étapes

```mermaid
flowchart TD
    A["Partie A : PC, simulation"] --> A1["A1 à A8"]
    A1 --> B1["1. just deploy, l'app en HTTPS sur le Pi"]
    B1 --> B2["2. iPhone : installer, premier lancement, notification de test"]
    B2 --> B3["3. Mise en place jusqu'à la Sieste"]
    B3 --> B4["4. Alerte sur l'iPhone verrouillé, touchée"]
    B4 --> D{"Le live s'ouvre avec l'image ?"}
    D -- non --> D1["Lire le journal des notifications, la page, go2rtc"] --> B4
    D -- oui --> B5["5. iPad Pro"]
    B5 --> B6["6. Chrome sur le PC"]
    B6 --> B7["7. Coupures : Wi-Fi, câble du Pi, go2rtc"]
    B7 --> B8["8. iPhone en 4G"]
    B8 --> B9["9. Son : trois états, alarme et bouton silencieux"]
    B9 --> B10["10. Niveau du son, volumedetect"]
    B10 --> R["Noter les résultats"]
```

*La partie A se joue d'abord, sans matériel. En partie B, l'alerte touchée (étape 4) est le livrable ; les coupures viennent après, parce que l'une d'elles débranche le câble du Pi.*

### Partie A : sur le PC, avec la simulation

**Provoquer l'état voulu.** Les sons d'essai (`bruit.wav`, `calme.wav`, `silence.wav` dans `backend/.data/essai/`), les deux téléphones factices et les cinq terminaux sont ceux de `docs/features/modes-et-etat.md`, section « Parcours du livrable ». « Relancer la détection » y veut dire : Ctrl+C, puis `uv run python -m marmotte.detection --wav <fichier> --loop --realtime`. Les commandes `simulate` se lancent dans `backend/`.

A1. **Préparer.** Dans `backend/.env` : `MARMOTTE_SIMULATION=true`, `MARMOTTE_APP_URL=http://localhost:4173` (l'adresse de `npm run preview`, où mène une notification touchée) et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example` (py_vapid refuse une adresse `http`). Puis :

   ```bash
   cd backend && uv run python manage.py migrate
   cd ../frontend && nvm use && npm ci
   ```

   Puis la « Préparation » de `docs/features/modes-et-etat.md` (section « Parcours du livrable »), **à faire une fois : rien d'autre ne crée ces fichiers ni ces téléphones**. Elle fabrique les trois sons d'essai de `backend/.data/essai/` et met deux téléphones factices dans la base (sans eux, la Sieste est refusée avec `no_recipient`, et « Activer » est impossible sous `npm run dev`, faute de service worker) :

   ```bash
   cd ../backend
   uv run python manage.py shell -v 0 -c "from marmotte.notifications.tests.factories import make_phone; make_phone('Téléphone A'); make_phone('Téléphone B')"
   mkdir -p .data/essai
   uv run python - <<'PY'
   import numpy as np
   import soundfile as sf

   rng = np.random.default_rng(0)


   def noise(level_db, seconds):
       return (10 ** (level_db / 20) * rng.standard_normal(16000 * seconds)).astype("float32")


   sf.write(".data/essai/bruit.wav", np.concatenate([noise(-60, 3), noise(-20, 15)]), 16000)
   sf.write(".data/essai/calme.wav", noise(-60, 30), 16000)
   sf.write(".data/essai/silence.wav", np.zeros(16000 * 30, dtype="float32"), 16000)
   PY
   ```

   Attendu : les migrations en `OK` (ou « No migrations to apply »), les dépendances installées, trois fichiers `.wav` dans `backend/.data/essai/`. Les fichiers `backend/.env` ne sont lus qu'au démarrage de chaque programme : les relancer après un changement.

A2. **Lancer le babyphone simulé et l'app** (quatre terminaux, chacun garde sa commande) :

   ```bash
   just go2rtc                                       # à la racine : go2rtc et la fausse caméra
   just web                                          # à la racine : l'API, le flux, la boucle du web (port 8000)
   cd backend && uv run python -m marmotte.detection --wav .data/essai/bruit.wav --loop --realtime
   cd frontend && nvm use && npm run dev             # Vite, port 5173 : il relaie /api vers le port 8000
   ```

   Attendu : en quelques secondes, l'écran d'état de l'app, sur `http://localhost:5173/`, montre « Mise en place », micro `ok`, caméra `ok` (un `curl` sur `/api/state` demande une clé : `docs/features/appairage.md`, « Appeler l'API à la main »). *Amendé le 2026-12-29 (lot 10)* : sans le service des notifications (A7), l'app avertit en plus « Envoi des notifications en panne » au bout d'environ 40 s et propose « Redémarrer le babyphone » (simulé). Remettre à zéro quand il le faut : `uv run python manage.py simulate reboot` (et `simulate camera ok`, `simulate cable online`, `simulate home-wifi on`), et pour refaire le premier lancement, « Effacer les données du site » dans les outils du navigateur.

A3. **Le parcours : premier lancement, état, mise en place, Sieste, live.** Effacer les données du site, ouvrir l'app. Attendu :
   - `/welcome` aussitôt, sans attendre le babyphone : « Continuer sans installer », l'appairage (« Créer le nid » avec le code de l'étiquette, le nom de l'appareil « PC » proposé, puis « J'ai noté le code »), « Plus tard » (« Activer » ne marche pas sous `npm run dev` : pas de service worker, voir A7). Puis l'écran d'état avec la barre de navigation et le rappel des notifications ; Retour ne revient pas sur `/welcome` ;
   - l'état : « Mise en place », « Micro : ok », « Caméra : ok », « Réseau : ok », et les liens « Voir le live » (fenêtre étroite) et « Mise en place » ;
   - « Mise en place » : le cadrage (la mire de la fausse caméra, Jour / Nuit), « Suivant » ; le test du micro, une fois la détection à l'écoute depuis 30 s (avant, « Le micro démarre, encore quelques secondes » et l'app redemande seule) : « Lancer le test », une jauge, « Encore N s », « Le micro t'a entendu » ; puis la durée `60` et « Lancer la Sieste » : l'app passe sur `/live` avec « Sieste dans 60 s » qui descend, puis « Sieste » ;
   - « État » dans la barre : `/`, sans saut vers le live. **F5 alors que la Sieste est en cours** : l'app s'ouvre sur `/live` ; « État » la laisse sur `/` ;
   - « Lancer la Surveillance » mène à `/live` (« Surveillance silencieuse ») ; « Lancer la Sieste » revient au compte à rebours réglé ; « Terminer la sieste » ouvre « Terminer la sieste ? Plus aucune alerte ne partira. » avec « Annuler » au focus (Échap ne change rien), et « Terminer » ramène sur `/`, en « Mise en place ».

A4. **Le live** (ouvrir `/live`, console des outils ouverte : aucune erreur attendue). Attendu :
   - la mire et le bip en moins de 2 s ; si le navigateur refuse le son : image muette et « Toucher pour le son », dont le toucher fait entendre le bip ;
   - « Nuit » : la mire passe en gris en moins d'une seconde (un `PATCH /api/preferences` dans l'onglet Réseau, jamais de `GET /api/state`), « Jour » la remet en couleur ;
   - le bouton du son : 🔊, 🔇, 🔕, 🔊 ; après 🔕, recharger : le live démarre muet, 🔕 visible, sans « Toucher pour le son » ;
   - `uv run python manage.py simulate camera failed` : « Caméra indisponible, son seul » en quelques secondes, le bip continue ; `simulate camera ok` : l'image **revient seule** ;
   - arrêter `just go2rtc` (Ctrl+C) : « Le live est en panne sur le babyphone, nouvel essai… » ; le relancer : image et son **reviennent seuls** en moins de 10 s environ, le bandeau disparaît (au bout de 2 min d'arrêt : « Le live ne revient pas. », sans son ; « Les alertes continuent. » ne suit ces deux messages que pendant une Sieste ; en simulation, le web ne relance pas go2rtc) ;
   - fenêtre étroite (moins de 900 px de large ou 600 de haut) : `/` sans live, `/live` le live seul ; fenêtre large : l'état et le live côte à côte, avec « Voir le live » hors service, le live seul en service (même connexion de `/` à `/live`) ; aller sur `/phones` ou `/settings` ferme la connexion ;
   - changer d'onglet ferme la connexion, y revenir en ouvre une neuve ;
   - le zoom (mode appareil des outils, Ctrl+Maj+M) : le pincement monte à 4x et pas plus, le glissement s'arrête aux bords, le double toucher revient à 1x, le titre et les boutons ne bougent pas.

A5. **Deux onglets, panne de la caméra, panne du micro.** Une Sieste lancée dans l'onglet 1, l'onglet 2 sur le live : « Terminer la sieste » dans l'onglet 1 donne, dans l'onglet 2, le bandeau « Sieste terminée » (avec « Fermer ») **sans changer d'écran**, le live continue. `simulate camera failed` : « Caméra : en panne » et « Caméra en panne / Les alertes continuent. » (cette seconde ligne pendant une Sieste seulement : en relancer une) avec « J'ai compris » (le cadre disparaît, l'indicateur reste, petit). Détection relancée sur `silence.wav` : « Micro : en panne », « Les alertes ne peuvent pas partir » et « Refaire le test » (le test s'ouvre sur place ; sur `bruit.wav` puis 30 s d'attente, « Le micro t'a entendu » et le cadre disparaît). Les deux téléphones factices sans `receives_alerts` : la grosse alerte « Aucun téléphone ne recevra les alertes ».

A6. **`just web` arrêté : le message et l'alarme.** Sieste en cours, page touchée au moins une fois (sinon l'alarme ne pourra pas sonner, et le dit), puis Ctrl+C dans le terminal de `just web` ; chronométrer. Attendu :
   - **entre 5 et 20 s** après l'arrêt : « Le babyphone ne répond pas. Es-tu sur le même Wi-Fi que lui ? Est-il branché ? », sous l'en-tête de `/`, de `/phones` et de `/settings`, **une seule fois** sur l'image de `/live` ; l'état grisé et « Dernière nouvelle il y a N s » ;
   - **à 2 min** de la dernière nouvelle : le bandeau rouge « Le babyphone ne répond plus depuis 2 min. » avec « Arrêter l'alarme », des bips et la vibration là où elle existe ; au-dessus de tout, même du live d'un téléphone en paysage (mode appareil, 844 x 390) ; « Arrêter l'alarme » la fait taire, le message reste ;
   - `just web` relancé : en moins de 20 s, le message disparaît et l'alarme se réarme ;
   - app ouverte sans le web (F5 avec `just web` arrêté) : l'app reste sur `/`, « Connexion au babyphone… », puis à 8 s « Le babyphone ne répond pas » et « L'état du babyphone n'est pas connu » ; pas d'écran noir et **pas d'alarme** (aucun contact depuis l'ouverture) ;
   - un onglet caché plus d'une minute, ramené au premier plan avec la Sieste en service : l'app s'ouvre de nouveau sur `/live` ; caché moins d'une minute, l'écran reste tel quel.

A7. **L'app construite : service worker, hors réseau, notifications.** Construire l'app et la servir ; `just web` tourne encore depuis A2 et A6 (l'API) :

   ```bash
   cd frontend && nvm use && npm run build
   npm run preview        # http://localhost:4173, relaie /api vers `just web`, sert les en-têtes de nginx
   ```

   *Amendé le 2026-12-20 (lot 7)* : l'app était servie par `just web` sur `http://localhost:8000` ; ce port ne sert plus aucune page de l'app.

   Ouvrir `http://localhost:4173` (`localhost` est un contexte sécurisé), les outils du navigateur sur Application (Brave, Chrome) ou Stockage (Firefox). Attendu :
   - **Service Workers** : `sw.js` en « activated and is running » ; **Manifest** : « Marmotte », `start_url` `/`, `display` standalone, les trois icônes sans erreur ; **Cache Storage** : le précache de Workbox, avec `index.html`, le manifeste, les icônes et `assets/*`, et **aucune** adresse `/api/…` ;
   - **hors réseau** : Ctrl+C dans `npm run preview` **et** dans `just web`, recharger `http://localhost:4173/` et `/live` : l'app s'ouvre quand même, servie par le service worker (les appels `/api/…` échouent) ; même chose avec « Hors connexion » ; `/api/health` n'est jamais servi par le cache ; relancer ensuite `npm run preview` et `just web`, dont les deux points suivants ont besoin ;
   - **notifications** (autorisées pour `localhost:4173`) : activer dans l'app (« Activer », Brave : d'abord « Utiliser les services Google pour la messagerie Push » dans `brave://settings/privacy`), puis « Envoyer un test » avec le service des notifications lancé (`cd backend && uv run python -m marmotte.notifications`) : « Test envoyé à N appareils. » et la notification s'affiche ; la toucher ouvre l'app sur `/`. Pour simuler un push depuis les outils (champ « Push » du service worker, ou `about:debugging#/runtimes/this-firefox` sous Firefox), coller `{"web_push": 8030, "notification": {"title": "Bébé pleure", "body": "Entendu à 14:32", "lang": "fr-FR", "navigate": "http://localhost:4173/live", "tag": "essai"}}` : trois cas, l'app ouverte sur `/phones` (le même onglet passe sur `/live`, aucun second onglet), l'onglet fermé (une fenêtre s'ouvre sur `/live`), une première visite sans rechargement (un seul onglet) ; un contenu `{` affiche « Marmotte » et ouvre `/` ;
   - **mise à jour** : modifier un texte dans `frontend/src`, `npm run build` (`npm run preview` tourne ; le relancer si le nouveau worker n'apparaît pas), recharger : le nouveau worker attend, la page garde l'ancienne version, et le bandeau « Nouvelle version : toucher pour recharger » apparaît ; le toucher recharge. À l'ouverture suivante (fermer l'app, la rouvrir plus d'une minute après), une version qui attend s'installe d'elle-même.

A8. **Appareils et Réglages.** Deux appareils factices dans la base de développement (le premier reçoit les alertes, le second a un abonnement invalide). Ne pas lancer le service des notifications pendant cet essai : leurs adresses sont fausses (*amendé le 2026-12-29, lot 10* : service arrêté, le web traite la file ; sans effet ici, les clés factices sont refusées avant tout envoi). La première ligne efface un « Salon » ou une « Chambre » d'un essai précédent, même à moitié créé : le script se rejoue.

   ```bash
   cd backend && uv run python manage.py shell -v 0 -c "
   from django.utils import timezone
   from marmotte.notifications.models import PushSubscription
   from marmotte.notifications.tests.factories import make_phone
   from marmotte.phones.models import Phone
   Phone.all_objects.filter(name__in=['Salon', 'Chambre']).delete()
   make_phone('Salon', endpoint='https://web.push.apple.com/salon')
   b = make_phone('Chambre', receives_alerts=False, endpoint='https://web.push.apple.com/chambre')
   PushSubscription.objects.filter(phone=b).update(invalid_at=timezone.now(), invalid_reason='410 Gone')
   "
   ```

   Ouvrir `/phones`. Attendu :
   - la liste montre « Salon » (interrupteur actif) et « Chambre » avec le badge « Ne peut pas recevoir les alertes » et « Ouvre Marmotte sur cet appareil pour activer les notifications. » ;
   - sans notifications sur ce navigateur, « Je prends les alertes » est grisé, avec sa raison et un lien vers les Réglages ;
   - une Sieste lancée (partie A3) : l'interrupteur du seul destinataire se grise, avec « Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service » ;
   - « Tous les appareils » est grisé (« Tous les appareils qui le peuvent reçoivent déjà les alertes. ») ; avec un troisième appareil valide qui ne reçoit pas les alertes, il le change ;
   - un changement fait par `manage.py` ou par un autre onglet arrive tout seul dans la liste (par le flux).

   Ouvrir `/settings`. Attendu : les réglages se lisent et s'enregistrent (taper `700` dans la pause : le champ le refuse, le bouton est grisé et l'aide donne les bornes) ; le nom de l'appareil se change ; sur Chrome, activer les notifications fait dire au panneau « Les notifications sont activées sur cet appareil. » (le rappel de l'en-tête n'est que sur « État » : y aller, il n'y est plus), et « Installer l'app » apparaît si Chrome propose l'installation (après « Continuer sans installer » au premier lancement).

### Partie B : sur le Pi et les appareils, le livrable du lot 6

1. **Déployer, depuis le PC, à la racine du dépôt, puis ouvrir l'app en HTTPS.**

   ```bash
   cd frontend && nvm use && cd ..
   just deploy
   ```

   Attendu, à la fin : la construction de l'app (`npm ci`, `tsc -b`, Vite, `precache … entries`), `No migrations to apply.`, puis la version `0.1.0`. Le déploiement n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet, et envoie `frontend/dist/` dans `/srv/marmotte/frontend/` (*amendé le 2026-12-20, lot 7* : c'était `~/marmotte/frontend/dist/`, servi par le web ; c'est maintenant le dossier d'où nginx sert l'app, créé par `just prepare-pi`). Sur le Pi, avoir en marche : go2rtc (`systemctl is-active go2rtc`) et nginx (`systemctl is-active nginx`), et dans trois sessions le web (`docs/runbooks/tester-le-live-sur-le-pi.md`, étape 7), la détection sur le micro (`cd ~/marmotte/backend && uv run python -m marmotte.detection --alsa micro 2>&1 | tee -ia ~/marmotte-detection.log`) et le service des notifications. *Amendé le 2026-12-26 (lot 9)* : `just prepare-pi` et `just deploy` lancent maintenant les trois programmes comme **services** (démarrage avec le Pi, relance seule). Pour en lancer un à la main, arrêter d'abord son service (`systemctl stop marmotte-web`, `marmotte-detection` ou `marmotte-notifications`, sans `sudo`), et le relancer après (`systemctl start …`). Sinon, leur journal se lit avec `journalctl -u marmotte-<nom> -f`. Contrôler depuis le PC :

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/
   curl -s -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/live
   curl -s -o /dev/null -w '%{http_code}\n' https://sentinelle.<domaine>.fr/assets/inexistant.js
   curl -s --max-time 10 https://sentinelle.<domaine>.fr/api/health
   ```

   Attendu : `200` (la page de l'app), `200` (une route de l'app rend `index.html`), `404` (jamais une page à la place d'un script) et `{"status": "ok", "version": "0.1.0"}`. Un `404` sur `/` ou `/live`, ou la page par défaut de Debian, veut dire que nginx n'a pas la configuration de Marmotte ou que `/srv/marmotte/frontend/` est vide : relancer `just prepare-pi`, puis `just deploy` (*amendé le 2026-12-20, lot 7* : le « 503 L'app n'est pas construite » de l'ancienne vue Django n'existe plus). L'état du babyphone se relève avec la commande de l'étape 7 du runbook du live.

2. **iPhone : installer l'app, premier lancement, notification de test.**
   - Dans Safari, ouvrir `https://sentinelle.<domaine>.fr/`. Attendu : le premier lancement avec le guide d'installation (Partager, « Sur l'écran d'accueil », « Ouvrir comme app web » activé, « Ajouter »). Installer, puis **ouvrir l'app depuis son icône** (elle a son propre stockage : le premier lancement recommence).
   - Attendu dans l'app installée : l'installation est sautée ; l'appairage propose le nom « iPhone » (lot 8) ; « Activer » demande l'autorisation des notifications (« Autoriser »), puis « Les notifications sont activées sur cet appareil. » ; « Envoyer un test » : « Test envoyé à 1 appareil. » (ou plus, si d'autres sont abonnés), et **la notification « Notification de test » arrive** ; la toucher, **encore au premier lancement**, fait ouvrir l'adresse `/` par iOS lui-même, sans le service worker : **l'app se recharge** (un court instant de chargement), et le premier lancement **revient à l'étape des notifications** (« Les notifications », « Étape 2 sur 2 »), pas à la première étape ; l'appairage n'est pas redemandé, et comme les notifications sont déjà actives, l'étape montre « Les notifications sont activées sur cet appareil. », « Envoyer un test » et « Terminer ». Fin : « Terminer », puis l'état. Sur Chrome (étape 6), la même notification de test, touchée pendant le premier lancement, met seulement la fenêtre ouverte devant : la page n'est pas rechargée.
   - Sur le Pi, dans la session du service : une ligne `Push attempt` avec `kind=test`, `urgency=normal` et `outcome=sent`. Dans Réglages, « Cet appareil » montre le nom et les notifications actives ; dans Appareils, l'iPhone est « (cet appareil) » avec « Reçoit les alertes ».
   - Noter la version d'iOS et le délai entre le toucher d'« Envoyer un test » et la notification.

3. **Mise en place jusqu'à la Sieste.** Sur l'iPhone : « Mise en place ». Attendu : le cadrage (l'image du babyphone, Jour / Nuit), « Suivant » ; le test du micro, une fois la détection à l'écoute depuis 30 s (« Lancer le test », faire du bruit pendant 5 s : « Le micro t'a entendu ») ; la durée du compte à rebours (30 s), « Lancer la Sieste ». L'app passe sur `/live` avec « Sieste dans 29 s » qui descend, puis « Sieste ». Contrôle depuis le PC avec la commande de l'étape 7 du runbook du live : `countdown`, puis `sieste`. Dans Téléphones, si l'iPhone est le seul destinataire, son interrupteur est grisé avec l'explication (le dernier destinataire d'un babyphone en service ne peut pas s'arrêter).

4. **Livrable : une alerte sur l'iPhone verrouillé, touchée, ouvre le live.** La Sieste est en cours, son compte à rebours fini. Verrouiller l'iPhone, puis **provoquer une alerte** de l'une de ces deux façons :
   - *le vrai chemin, par le micro* : la détection tourne sur le micro (`--alsa micro`, session B de l'étape 1) ; jouer un pleur de bébé à environ 50 cm du micro, avec un téléphone ou un PC (au lot 2, l'alerte est venue environ 35 s après le début de l'écoute) ;
   - *par un fichier* : arrêter la détection du micro (Ctrl+C dans sa session), lancer celle du pleur du banc (la même que le scénario 2 du runbook des notifications), puis relancer la détection du micro (le micro repasse `ok` après quelques secondes, et un test du micro demande de nouveau 30 s d'écoute) :

     ```bash
     cd ~/marmotte/backend
     uv run python -m marmotte.detection --wav bench/clips/cry-211528.flac 2>&1 | tee -ia ~/marmotte-detection.log
     ```

   Attendu : sur l'écran verrouillé, « Bébé pleure », « Entendu à HH:MM » ; dans le journal du service, des lignes `Push attempt` avec `kind=cry`, `urgency=high`, `ttl=600` et `outcome=sent`. **Toucher la notification : l'app s'ouvre sur `/live`**, avec l'image du babyphone et la mention « Sieste ». **Noter si le son vient seul ou s'il faut un toucher** (« Toucher pour le son » : F-25 à amender d'après ce résultat). Refaire une fois avec l'app fermée (glissée hors de la liste des apps) et une fois avec l'app ouverte sur un autre écran (Téléphones) : dans les deux cas, le live, jamais une seconde fenêtre.

5. **iPad Pro : côte à côte, écran allumé, zoom.** Installer et lancer l'app sur l'iPad comme sur l'iPhone (le guide s'affiche aussi sur iPad ; le nom proposé est « iPad » ; « Plus tard » est permis). Régler le verrouillage automatique de l'iPad sur sa valeur la plus courte. En paysage, pendant la Sieste, attendu : l'état et le live **côte à côte**, sur `/` comme sur `/live`, le live tournant seul puisque le babyphone est en service. Laisser le live ouvert **10 minutes** sans toucher l'écran : il reste allumé (l'écran gardé allumé), et l'image ne s'est pas figée. Le zoom : le pincement monte à 4x, le glissement déplace l'image sans découvrir le fond, le double toucher revient à 1x, le titre et les boutons ne bougent pas ; le zoom revient à 1x à la rotation. En portrait, l'iPad Pro 11 pouces (834 px de large) montre la disposition du téléphone : le noter.

6. **Chrome sur le PC : la notification est affichée par le service worker, son clic ouvre `/live`.** Dans Google Chrome, ouvrir `https://sentinelle.<domaine>.fr/` (l'HTTPS est nécessaire au service worker), premier lancement : « Installer » s'il est proposé, le nom « PC », « Activer » puis autoriser. Provoquer une alerte (étape 4) : la notification apparaît, **c'est le service worker qui l'affiche** (Chrome le lance pour un push). Cliquer dessus avec l'app ouverte sur Téléphones : le même onglet passe sur `/live`, sans second onglet ; l'app fermée : une fenêtre s'ouvre sur `/live`.

7. **Coupures.** La Sieste en cours, l'iPhone sur le live (l'app touchée au moins une fois, pour que l'alarme puisse sonner). Pour chaque coupure, chronométrer et noter ; à chaque retour, vérifier que la reconnexion se fait **seule**.
   - *Le Wi-Fi de l'iPhone coupé* (mode avion, ou Wi-Fi coupé sans 4G) : « Cet appareil n'a plus de réseau. Vérifie son Wi-Fi. ». Au retour, le message disparaît et le live repart.
   - *Le câble réseau du Pi débranché* (le Pi sur Ethernet ; sinon, couper son Wi-Fi) : « Le babyphone ne répond pas. Es-tu sur le même Wi-Fi que lui ? Est-il branché ? » **en moins de 30 s** (F-43), l'état grisé avec « Dernière nouvelle il y a N s », puis **à 2 minutes** de la dernière nouvelle l'alarme : le bandeau rouge, les bips (et la vibration sur un appareil qui en a une), « Arrêter l'alarme ». Rebrancher : le message et l'alarme s'en vont en moins de 20 s, le live repart, l'alarme se réarme.
   - *go2rtc arrêté* (`sudo systemctl stop go2rtc`, sur le Pi ; *amendé le 2026-12-29, lot 10*, non rejoué ici) : « Le live est en panne sur le babyphone, nouvel essai… Les alertes continuent. » (la seconde phrase parce que la Sieste est en cours). **Ne rien relancer** : le web redémarre go2rtc environ 15 s après l'arrêt, et l'image et le son reviennent seuls. « Le live ne revient pas. » (après 2 minutes) se vérifie en A4, où le web ne relance pas go2rtc.

8. **Hors réseau : l'iPhone en 4G.** Couper le Wi-Fi de l'iPhone (4G active), fermer l'app puis l'ouvrir depuis son icône. Attendu : l'écran apparaît aussitôt (servi par le service worker), avec l'en-tête, la navigation et « Connexion au babyphone… » ; à 8 s, « Le babyphone ne répond pas » et « L'état du babyphone n'est pas connu » : **jamais d'écran noir**, et pas d'alarme (aucun contact depuis l'ouverture). Provoquer une alerte (étape 4) : **elle arrive quand même** sur la 4G (F-30) ; la toucher ouvre l'app sur `/live`, avec le message sur l'image.

9. **Le son : trois états, puis l'alarme avec le bouton silencieux.**
   - Sur le live, appuyer trois fois sur le bouton du son : 🔊, 🔇, 🔕, 🔊. Attendu : le son se coupe et revient à chaque appui (le bruit de la pièce suffit). Sur 🔕, fermer l'app (la glisser hors de la liste) puis la rouvrir sur le live : il démarre **muet**, 🔕 visible, sans « Toucher pour le son ». Un appui remet le son.
   - Mettre le **bouton silencieux de l'iPhone** (le commutateur latéral, ou le bouton Action réglé sur silence) sur silence, le son du live sur 🔕 « coupé et gardé », toucher l'app une fois, puis provoquer l'alarme (câble du Pi débranché pendant plus de 2 minutes, comme à l'étape 7 : les deux essais peuvent se faire ensemble). **Noter si elle sonne** : l'alarme doit sonner même en « coupé et gardé » ; avec le bouton silencieux, c'est `navigator.audioSession` qui doit la laisser passer. Si elle ne sonne pas, elle n'est que visuelle sur iPhone : le noter, c'est une limite documentée (`docs/features/app.md`). Refaire sans avoir touché l'app depuis son ouverture : le bandeau doit dire « Touche l'écran une fois pour que l'alarme puisse sonner ».
   - *Résultat du 2026-12-25* (`docs/plans/resultats-tests-prealables.md`, section « Lot 8 ») : iPhone sur silence sans mode Concentration, l'alarme est entendue ; avec un mode Concentration, elle ne l'a pas été (un seul essai, à confirmer). Noter le mode Concentration à chaque essai.
   - **La musique ou le podcast du parent.** Lancer de la musique (ou un podcast) dans une autre app, puis ouvrir Marmotte et la toucher : le premier toucher pose `navigator.audioSession.type = "playback"` et relance le contexte audio de l'alarme (`connection/webAudioAlarm.ts`). Attendu : **la musique continue**. Si elle se coupe dès qu'on touche l'app, le noter : un parent qui écoute quelque chose pendant la Sieste la perdrait sans raison. Piste : poser le type dans `start()` (quand l'alarme sonne) au lieu du premier toucher.

10. **Le niveau du son du live, avec `volumedetect`.** Prévu au lot 6 par `docs/plans/resultats-tests-prealables.md` : le son vient du canal gauche seul (`pan=mono|c0=c0`) et le lot 0 perdait 6 dB en faisant la moyenne avec le canal muet. Sur le Pi, la caméra permanente, lire le flux par le RTSP local pendant 10 s tandis que quelqu'un parle à environ 1 m du micro :

    ```bash
    ffmpeg -hide_banner -rtsp_transport tcp -i rtsp://127.0.0.1:8554/baby -vn -t 10 -af volumedetect -f null -
    ```

    Attendu : à la fin, des lignes `mean_volume: -NN.N dB` et `max_volume: -NN.N dB` (de `[Parsed_volumedetect_0 …]`) ; les noter avec la distance et ce qui est dit. La commande est celle de l'étape 10 du runbook du live, qui ne l'avait pas lancée, et elle n'a pas été rejouée ici. Aucune mesure du live du lot 0 n'existe : le gain de 6 dB n'est pas chiffré, la mesure sert de référence, et l'oreille juge (clair, sans grésillement).

**Noter les résultats** dans `docs/plans/resultats-tests-prealables.md`, section « Lot 6 », sans le domaine réel ni les adresses du réseau : l'iPhone (version d'iOS), le son seul ou après un toucher à l'étape 4 (puis amender F-25), l'iPad, les délais de chaque coupure et l'alarme, le bouton silencieux, `mean_volume` et `max_volume`. Ajuster si besoin les constantes de temps de `docs/features/app.md` (commit à part, accord de l'auteur) ; reporter au backlog ce qui sort du lot. Le live sur un vrai Android passe à la recette finale (lot 13) : Chrome sur le PC tient lieu du chemin de Google.

## Vérification

La procédure est réussie quand :

- [ ] la partie A passe sur le PC : parcours complet, live, coupures et alarme, service worker et notifications ;
- [ ] `just deploy` construit l'app et l'envoie, et les adresses `/`, `/live` répondent `200`, un script d'`assets/` absent `404` ;
- [ ] l'app s'installe sur l'iPhone depuis Safari, le premier lancement finit, et la notification de test arrive et ouvre l'état ;
- [ ] la mise en place mène à la Sieste, et l'app passe sur le live avec le compte à rebours ;
- [ ] **une alerte sur l'iPhone verrouillé, touchée, ouvre le live avec l'image** ; le son seul ou après un toucher est noté ;
- [ ] l'iPad montre l'état et le live côte à côte, reste allumé 10 minutes sur le live, et zoome ;
- [ ] sur Chrome, le service worker affiche la notification et son clic ouvre `/live` ;
- [ ] chaque coupure donne son message (« Cet appareil n'a plus de réseau », « Le babyphone ne répond pas » en moins de 30 s puis l'alarme à 2 min, « Le live est en panne sur le babyphone »), et chaque retour se reconnecte seul ;
- [ ] en 4G, l'app s'ouvre avec le message, sans écran noir, et une alerte arrive quand même ;
- [ ] les trois états du son marchent, « coupé et gardé » est retenu à la réouverture, et le comportement de l'alarme avec le bouton silencieux est noté ;
- [ ] `mean_volume` et `max_volume` sont notés ;
- [ ] les résultats sont dans `docs/plans/resultats-tests-prealables.md`, section « Lot 6 ».

## Rollback / Annulation

- **Programmes de la partie A** : Ctrl+C dans chaque terminal ; rien ne reste en tâche de fond. `simulate reboot`, `simulate camera ok`, `simulate cable online` et `simulate home-wifi on` remettent la simulation à zéro ; les données du site (premier lancement, son gardé) s'effacent dans les outils du navigateur.
- **`just deploy`** peut être rejoué à volonté : il n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet, et le lot 6 n'ajoute aucune migration. Pour revenir à une version d'avant, basculer la branche puis rejouer `just deploy`. Pour une version d'avant le lot 10 : basculer la branche, `just prepare-pi`, puis `just deploy`.
- **L'app installée** : l'enlever de l'écran d'accueil (iPhone, iPad) ou la désinstaller (Chrome). Apple répond 201 aux envois vers une app retirée, jamais 410 : l'abonnement reste valide et l'appareil reste dans « Appareils », d'où on le retire (lot 8).
- **Les réglages touchés** : toucher « Jour », redécocher « Caméra à la demande », remettre la durée du compte à rebours (ce sont des réglages de la base, gardés après un redémarrage).
- **go2rtc et le câble du Pi** : `sudo systemctl start go2rtc` ; rebrancher le câble. La caméra ne se débranche **jamais** sous tension.

## Points d'attention

- **Ce qui a été essayé.** Par l'auteur le 2026-12-09, dans Brave : le service worker (cache, hors réseau, notification simulée, mise à jour), les notifications réelles (avec le réglage de Brave), l'ouverture, la mise en place avec le test du micro, la Sieste, la Surveillance, « Terminer », le bandeau d'un changement venu d'ailleurs, la caméra et le micro en panne, `just web` arrêté, le live (Jour / Nuit, son, disposition, reprise après un arrêt de go2rtc). **Pas d'essai à la main enregistré** pour le zoom au doigt (reporté au livrable, iPhone et iPad : étape 5) ni pour Téléphones et Réglages (étape A8). **La partie B n'a pas été rejouée** : aucune commande de cette partie n'est présentée comme vérifiée. *Amendé le 2026-12-25* : partie B faite en partie le 2026-12-12, et l'alarme avec le bouton silencieux essayée le 2026-12-25 (`docs/plans/resultats-tests-prealables.md`, sections « Lot 6 » et « Lot 8 »).
- **L'adresse de l'app est son origine** : le nom de domaine, sans port depuis le lot 7 (il y avait `:8443` avant, et l'app est à réinstaller une fois sur chaque appareil à ce changement d'adresse), comme pour les notifications. Le service worker, les notifications et le Wake Lock exigent le HTTPS (`localhost` sur le PC). Le certificat Let's Encrypt se renouvelle seul depuis le lot 7 (il durait 90 jours, sans renouvellement, avant).
- **Un iPhone et un iPad installent depuis Safari** : Brave ne sait pas installer une app web sous iOS, et l'app installée a son propre stockage (le premier lancement y recommence).
- **Le son après une alerte touchée sur iPhone** : un toucher de notification ne compte sans doute pas comme un geste pour le son ; on s'attend à « Toucher pour le son ».
- **L'alarme demande un toucher** depuis l'ouverture de l'app, sinon elle est visuelle ; **app cachée ou écran verrouillé, ni message ni alarme** (F-45, V2). Garder l'écran de l'iPhone allumé pendant les mesures de coupure.
- **Brave** demande « Utiliser les services Google pour la messagerie Push » (`brave://settings/privacy`) pour le Web Push ; Edge est refusé par le back (entrée 26 du backlog).
- **`npm run dev` n'a pas de service worker** : les notifications n'y marchent pas (« Activer » répond « Le navigateur n'a pas répondu » au bout de 8 s). Pour essayer le service worker, `npm run build` puis `npm run preview` (depuis le lot 7 : `just web` ne sert plus l'app).
- **Le délai de 2 min du démarrage court depuis l'allumage du Pi**, pas depuis le lancement du web : lancer les programmes vite après un redémarrage (`docs/runbooks/tester-le-live-sur-le-pi.md`).
- **L'API demande un appareil appairé** (lot 8) : une personne du réseau local sans invitation n'ouvre ni le live ni les réglages.
- **Les journaux INFO du web n'apparaissent pas sous Uvicorn** avant le lot 11 : l'état se lit par `/api/state` ou dans l'app.
- **Ne jamais reposter la même offre à go2rtc** : l'app ouvre une connexion neuve à chaque essai ; deux sessions aux mêmes identifiants ICE font mourir le live vers 30 s (`docs/features/live.md`).

## Références

- Issue #8 (lot 6) ; plan : `docs/plans/2026-12-08-lot-6-app-socle.md` (tâche 18) ; conception : `docs/plans/2026-12-08-lot-6-app-socle-design.md` (section « Livrable sur le vrai matériel »).
- Décisions : D84 (iPhone, Safari), D97 (HTTPS dès le lot 3), D112 à D121 ; exigences F-04, F-07, F-25, F-29, F-30, F-33, F-43, F-56 à F-60.
- Voir aussi : `docs/features/app.md`, `docs/features/live.md`, `docs/features/notifications.md`, `docs/features/modes-et-etat.md` (parcours en simulation), `docs/runbooks/tester-le-live-sur-le-pi.md`, `docs/runbooks/tester-les-notifications-sur-iphone.md` (HTTPS, certificat, `.env`), `docs/plans/resultats-tests-prealables.md`.
