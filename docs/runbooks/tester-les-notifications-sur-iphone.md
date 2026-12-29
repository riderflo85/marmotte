# Procédure : tester les notifications sur iPhone

Dernière vérification : 2026-11-30 · 82527d6

> *Amendé le 2026-12-24 (lot 8)* : sur iPhone, la page `/push-test/` est une app à part, jamais appairée : **elle n'y marche plus**. Essayer les notifications avec l'app Marmotte appairée (`docs/runbooks/tester-l-appairage.md`) et « Envoyer un test ». Sur PC, la page demande un navigateur déjà appairé avec l'app. La suite décrit l'essai tel qu'il a été fait avant.

## Résumé

Cette procédure envoie de vraies notifications Web Push du Pi de dev vers un iPhone (Apple) et vers Google Chrome sur le PC (Google). Elle sert à vérifier de bout en bout le lot 3 : un test, une alerte de la détection, une alerte avec le service des notifications arrêté ou figé, et un abonnement mort. L'iPhone demande une page en HTTPS avec un vrai certificat, d'où l'étape du certificat Let's Encrypt du nom `sentinelle.<domaine>.fr`, avancée du lot 7 (D97). Le certificat demande environ deux minutes d'attente.

Le nom de domaine réel n'est écrit nulle part dans le dépôt : remplacer `<domaine>` à chaque commande.

*Amendé le 2026-12-20 (lot 7)* : le web n'est plus servi en HTTPS par Uvicorn sur le port 8443 : nginx sert sur 443, sans port dans l'adresse, et Uvicorn n'écoute plus que sur `127.0.0.1:8000`. Les étapes 4, 6 et 7 et la variante du PC sont à jour de ce changement ; les relevés « rejoués » datent d'avant. Le certificat se renouvelle seul, et son installation par `just prepare-pi` (certbot à version fixée, nginx, minuterie) est décrite dans `docs/runbooks/tester-le-nom-et-le-https.md`, qui reprend les étapes 1 à 3 pour un Pi neuf.

## Prérequis

- [ ] Le Pi de dev répond en SSH et `uv` y est installé. Les étapes « sur le Pi » se font dans une session SSH, ouverte depuis le PC avec `ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local` (le nom et la clé par défaut de `just deploy`, qui doit déjà y fonctionner). Plusieurs étapes demandent plusieurs sessions à la fois : ouvrir un nouveau terminal sur le PC et relancer cette même commande.
- [ ] L'enregistrement A `sentinelle.<domaine>.fr` pointe vers l'adresse locale du Pi (lot 0). Sur le Pi, `hostname -I` donne son adresse locale (la première) ; depuis le PC, `dig +short sentinelle.<domaine>.fr` doit rendre la même.
- [ ] Un jeton d'API d'Infomaniak avec les droits `dns:read` et `dns:write` (README du plugin) : celui du lot 0, dans le gestionnaire de mots de passe de l'auteur, s'il les a, sinon un nouveau, créé dans la section API du manager d'Infomaniak.
- [ ] Une adresse e-mail pour Let's Encrypt (avis d'expiration).
- [ ] Un iPhone sur le même Wi-Fi que le Pi, et Google Chrome sur le PC. Le format déclaratif demande iOS 18.4 ou plus : l'iPhone affiche alors lui-même le message. Entre iOS 16.4 et 18.3, le Web Push marche aussi, mais c'est le service worker de la page qui affiche le message : le chemin déclaratif n'est pas testé. Sur iPhone, le Web Push n'existe que pour une app de l'écran d'accueil.
- [ ] `just` sur le PC, et la branche à tester dans le dossier du dépôt.

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["PC"]
        DEPLOY["just deploy"]
        CHROME["Google Chrome"]
    end
    subgraph Pi["Pi de dev"]
        CERTBOT["certbot<br/>certificat du nom"]
        NG["nginx, port 443"]
        WEB["uvicorn, 127.0.0.1:8000<br/>page de test et API"]
        SVC["marmotte.notifications"]
        DET["marmotte.detection<br/>un pleur du banc"]
        DB[("SQLite<br/>et clé VAPID")]
    end
    IPHONE["iPhone<br/>app de l'écran d'accueil"]
    INFO["Infomaniak DNS<br/>et Let's Encrypt"]
    PUSH["Apple et Google"]
    DEPLOY -- "rsync puis migrate" --> WEB
    CERTBOT -- "défi DNS-01" --> INFO
    IPHONE -- "HTTPS sur le nom" --> NG
    CHROME -- "HTTPS sur le nom" --> NG
    NG --> WEB
    WEB --> DB
    SVC --> DB
    DET --> DB
    SVC --> PUSH
    DET -. "filet" .-> PUSH
    PUSH --> IPHONE
    PUSH --> CHROME
```

*Le PC déploie le code ; le Pi obtient son certificat, sert la page et envoie ; les deux téléphones reçoivent par Apple et Google.*

## Étapes

```mermaid
flowchart TD
    A["Installer certbot et le plugin"] --> B["Jeton Infomaniak dans un fichier 600"]
    B --> C["certbot certonly"]
    C --> D{"Certificat reçu ?"}
    D -- non --> C1["Lire letsencrypt.log<br/>jeton, droits, nom"] --> C
    D -- oui --> E["Écrire le .env du Pi"]
    E --> F["just deploy"]
    F --> G["Lancer uvicorn et le service"]
    G --> H["Abonner l'iPhone et Chrome"]
    H --> I{"Abonnement accepté ?"}
    I -- non --> H1["Lire le message de la page"] --> H
    I -- oui --> J["Jouer les scénarios 1 à 6"]
    J --> K["Noter les résultats"]
```

*Le certificat et l'abonnement sont les deux points qui peuvent obliger à recommencer une étape.*

1. **Installer certbot et le plugin d'Infomaniak, sur le Pi** (le plugin est celui d'Infomaniak lui-même, licence Apache 2.0). Ouvrir d'abord une session SSH sur le Pi (voir les prérequis).

   ```bash
   uv tool install certbot --with certbot-dns-infomaniak
   certbot plugins
   ```

   Attendu : la liste contient `dns-infomaniak` (« Automates dns-01 challenges using Infomaniak API »). Si `certbot` est introuvable, `uv tool update-shell`, puis rouvrir la session SSH. Rejoué sur le PC (certbot 5.10.0, plugin 0.3.3), puis sur le Pi le 2026-11-30. *Amendé le 2026-12-20 (lot 7)* : `just prepare-pi` installe désormais certbot 5.10.0 et le plugin 0.3.3, à version fixée, pour l'utilisateur de Marmotte : cette étape n'est plus à faire à la main sur un Pi qui a passé le script.

2. **Ranger le jeton dans un fichier que seul l'utilisateur lit, sur le Pi.** Le plugin lit une ligne `dns_infomaniak_token` dans un fichier INI ; certbot se plaint si d'autres utilisateurs peuvent le lire.

   ```bash
   mkdir -p ~/.config/marmotte
   chmod 700 ~/.config/marmotte
   install -m 600 /dev/null ~/.config/marmotte/infomaniak.ini
   nano ~/.config/marmotte/infomaniak.ini
   ```

   Dans le fichier, une seule ligne :

   ```ini
   dns_infomaniak_token = <jeton>
   ```

   Vérifier : `stat -c '%a' ~/.config/marmotte/infomaniak.ini` affiche `600`. Le jeton ne passe ni par la ligne de commande ni par l'historique du shell ; il ne va jamais dans le dépôt.

3. **Obtenir le certificat, sur le Pi.** Les trois dossiers de certbot sont dans le dossier de l'utilisateur : pas besoin de `root`.

   ```bash
   certbot certonly \
     --authenticator dns-infomaniak \
     --dns-infomaniak-credentials ~/.config/marmotte/infomaniak.ini \
     --config-dir ~/.config/marmotte/letsencrypt \
     --work-dir ~/.config/marmotte/letsencrypt-work \
     --logs-dir ~/.config/marmotte/letsencrypt-logs \
     --server https://acme-v02.api.letsencrypt.org/directory \
     --agree-tos --no-eff-email --email <adresse e-mail> \
     -d sentinelle.<domaine>.fr
   ```

   Attendu : environ 2 minutes d'attente (le plugin laisse 120 s au DNS pour se propager, `--dns-infomaniak-propagation-seconds`), puis « Successfully received certificate » avec les deux chemins `fullchain.pem` et `privkey.pem`, sous `~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/`. Pour essayer sans rien enregistrer, ajouter `--dry-run` (serveur d'essai de Let's Encrypt). Rejouée sur le Pi le 2026-11-30, d'abord avec `--dry-run`, puis pour de bon. Si elle échoue (jeton refusé, droits du fichier, nom inconnu), la cause est dans le journal de certbot : `tail -n 40 ~/.config/marmotte/letsencrypt-logs/letsencrypt.log`.

   Contrôle : `openssl x509 -noout -subject -issuer -enddate -in ~/.config/marmotte/letsencrypt/live/sentinelle.<domaine>.fr/fullchain.pem` donne le nom, Let's Encrypt comme émetteur et une fin dans environ 90 jours (Let's Encrypt passe à 64 jours à partir du 2027-02-10, puis à 45 jours en 2028 : le renouvellement automatique du lot 7 ne suppose aucune durée).

4. **Écrire le `.env`, sur le Pi, avant `just deploy`.** `just deploy` ne copie jamais le `.env` et finit par `manage.py migrate`, qui lit les réglages : sans les variables obligatoires, il s'arrête. Le dossier n'existe pas avant le premier déploiement.

   D'abord, voir si un `.env` existe déjà : `ls -l ~/marmotte/backend/.env`. S'il existe, **ne pas le remplacer** (la commande ci-dessous l'écraserait) : l'ouvrir avec `nano ~/marmotte/backend/.env`, y ajouter ou corriger les trois dernières variables du bloc ci-dessous, puis passer à l'étape 5. Sinon, le créer :

   ```bash
   mkdir -p ~/marmotte/backend
   (umask 077; cat > ~/marmotte/backend/.env <<EOF
   DJANGO_SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(50))")
   DJANGO_ALLOWED_HOSTS=sentinelle.<domaine>.fr
   MARMOTTE_APP_URL=https://sentinelle.<domaine>.fr
   MARMOTTE_PUSH_TEST_PAGE=true
   EOF
   )
   ```

   `DJANGO_SETTINGS_MODULE` reste absent : le Pi est en production par défaut. L'adresse de l'app est l'origine de la page (*amendé le 2026-12-20, lot 7* : sans port depuis que nginx sert sur 443 ; elle portait `:8443` avant). Vérifier sans montrer la clé : `cut -d= -f1 ~/marmotte/backend/.env` donne les quatre noms.

5. **Déployer, depuis le PC, à la racine du dépôt.**

   ```bash
   just deploy
   ```

   Attendu, à la fin : `Applying phones.0001_initial... OK` et `Applying notifications.0001_initial... OK` (« No migrations to apply » à un redéploiement), puis la version `0.1.0`. Le déploiement n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet. Une variable obligatoire absente du `.env` arrête la commande avec son nom. Rejoué sur le Pi le 2026-11-30 : les deux migrations s'appliquent.

6. **Lancer le serveur et le service, sur le Pi, dans deux sessions SSH** (nginx, déjà configuré, sert le HTTPS devant le serveur).

   *Amendé le 2026-12-26 (lot 9)* : `just prepare-pi` et `just deploy` lancent maintenant les trois programmes comme **services** (démarrage avec le Pi, relance seule). Pour en lancer un à la main, arrêter d'abord son service (`systemctl stop marmotte-web`, `marmotte-detection` ou `marmotte-notifications`, sans `sudo`), et le relancer après (`systemctl start …`). Sinon, leur journal se lit avec `journalctl -u marmotte-<nom> -f`. Pour cette étape, arrêter les deux services `marmotte-web` et `marmotte-notifications`, et `marmotte-detection` avant de lancer un fichier.

   Session A, le serveur :

   ```bash
   cd ~/marmotte/backend
   uv run uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3
   ```

   *Amendé le 2026-12-20 (lot 7)* : avant, la commande portait `--host 0.0.0.0 --port 8443` et le certificat de Let's Encrypt (`--ssl-certfile`, `--ssl-keyfile`) : Uvicorn servait le HTTPS lui-même. Il écoute maintenant sur `127.0.0.1:8000` en HTTP.

   Attendu : `Uvicorn running on http://127.0.0.1:8000`. Depuis le PC, `curl --max-time 10 https://sentinelle.<domaine>.fr/api/health` répond `{"status": "ok", "version": "0.1.0"}`.

   Session B, le service des notifications (`tee -ia` ajoute le journal à la fin d'un fichier, sans effacer les essais précédents, et sans qu'un Ctrl+C coupe la copie) :

   ```bash
   cd ~/marmotte/backend
   uv run python -m marmotte.notifications 2>&1 | tee -ia ~/marmotte-notifications.log
   ```

   Attendu : `Notifications service 0.1.0 started: 4 push threads, a pause of 250 ms after each round`. La clé VAPID est créée au premier démarrage dans `~/marmotte/backend/.data/vapid_private.pem` (droits 600). Chaque envoi laisse ensuite une ligne de cette forme (valeurs d'illustration) :

   ```
   2026-11-30 10:25:15,612 INFO Push attempt notification=57db9988a98d47408279ff7c40362f37 kind=cry phone=1 urgency=high ttl=600 http_status=201 duration_ms=250 claimant=service outcome=sent attempt=1
   ```

   Les scénarios cherchent des morceaux de cette ligne (`urgency=high`, `claimant=detection`, `outcome=gone`…), qui ne sont pas côte à côte : `phone=N` s'intercale entre `kind=` et `urgency=`. Avant les scénarios, vérifier l'heure du Pi (`date`, et `timedatectl` : « System clock synchronized: yes ») : voir les points d'attention.

7. **Abonner l'iPhone, puis Chrome.**

   - iPhone : dans Safari, ouvrir `https://sentinelle.<domaine>.fr/push-test/`. La page dit que le navigateur ne peut pas recevoir de notifications ici : c'est normal dans un onglet. Toucher « Partager », « Sur l'écran d'accueil », « Ajouter », puis ouvrir l'app depuis son icône (et non plus Safari). Saisir `iPhone` dans « Nom du téléphone », toucher « Activer les notifications » et accepter l'autorisation.
   - PC : dans Google Chrome, ouvrir la même adresse, saisir `PC`, « Activer les notifications », autoriser.

   Attendu, sur chacun : « Notifications activées pour « iPhone » » (ou « PC »), et le bouton « Envoyer un test » devient actif. Contrôle sur le Pi :

   ```bash
   cd ~/marmotte/backend
   uv run python manage.py shell -c "from marmotte.phones.models import Phone; [print(p.pk, p.name, p.receives_alerts, p.push_subscription.invalid_at) for p in Phone.objects.all()]"
   ```

   Attendu : deux lignes, `1 iPhone True None` et `2 PC True None`. La page renvoie son abonnement à chaque ouverture, tant que le nom est connu.

8. **Jouer les scénarios.** Le journal du service est dans la session B. Pour lister les derniers envois en base (type, téléphone, statut, tentatives, dernier code HTTP, envoyeur, heure de mise en file, heure d'envoi, toutes deux en UTC : leur écart donne le délai de l'envoi) :

   ```bash
   cd ~/marmotte/backend
   uv run python manage.py shell -c "from marmotte.notifications.models import Delivery; [print(d.notification.kind, d.subscription.phone.name, d.status, d.attempts, d.last_http_status, d.sent_by, d.notification.created_at, d.sent_at) for d in Delivery.objects.select_related('notification', 'subscription__phone').order_by('-pk')[:10]]"
   ```

   - **Scénario 1, un test.** Sur une des deux pages, toucher « Envoyer un test ». Attendu : « Notification de test », « Envoyée à HH:MM » arrive sur l'iPhone et sur Chrome, et la page dit « Test envoyé à 2 téléphones ». Toucher la notification sur l'iPhone ouvre la page de test (cela vérifie `navigate`). Journal du service : deux lignes `Push attempt`, une par téléphone, avec `kind=test`, `urgency=normal`, `ttl=86400` et `outcome=sent`.

     *Amendé le 2026-12-10 (construction du lot 6)* : la notification de test ouvre désormais l'app (`/`) et non plus la page de test, et elle part à tous les appareils dont l'abonnement est valide, destinataires des alertes ou non (`docs/features/notifications.md`). Avec l'app construite sur le Pi, toucher la notification de l'iPhone ouvre l'app ; sans elle (`frontend/dist` absent), `/` répond 503.

   *Amendé le 2026-12-29 (lot 10)*, non rejoué ici : seule une Sieste envoie des alertes. Lancer d'abord une Sieste dans l'app (détection du micro en marche, pour que le micro soit `ok`), attendre la fin du compte à rebours, arrêter `marmotte-detection`, et garder la Sieste jusqu'à la fin du scénario 4 (les téléphones peuvent recevoir « Détection en panne » après environ 40 s : c'est attendu).

   - **Scénario 2, une alerte, service lancé.** Dans une session C, lancer la détection sur un pleur du banc (qui déclenche une alerte sur le PC ; la session C est libre dès que la détection a fini) :

     ```bash
     cd ~/marmotte/backend
     uv run python -m marmotte.detection --wav bench/clips/cry-211528.flac 2>&1 | tee -ia ~/marmotte-detection.log
     ```

     Attendu : « Bébé pleure », « Entendu à HH:MM » arrive sur les deux. Journal du service : des lignes `Push attempt` avec `kind=cry`, `urgency=high`, `ttl=600`, `claimant=service` et `outcome=sent`. La détection finit par `Queue sink closed` puis `Detection stopped` ; au premier lancement, elle télécharge d'abord le modèle YAMNet (environ 4 Mo).
   - **Scénario 3, service arrêté.** Arrêter le service par Ctrl+C dans la session B (`Notifications service stopped`) et, depuis le lot 10, le serveur dans la session A (sinon il peut envoyer à sa place : `sent_by` vaut `web`), puis relancer la même commande de détection. Attendu : l'alerte arrive environ 2 s après la décision ; dans le journal de la détection, des lignes `Push attempt` avec `claimant=detection` et `outcome=sent`, et `sent_by` vaut `detection` dans la liste des envois. Relancer ensuite le service ; le serveur reste arrêté jusqu'à la fin du scénario 4.
   - **Scénario 4, service figé.** Service relancé (session B occupée), le serveur encore arrêté (lot 10), utiliser la session C, libre : chercher le pid du service et le figer :

     ```bash
     pgrep -f '\.venv/bin/python -m marmotte\.notifications'
     kill -STOP <pid>
     ```

     Le pid est celui de `.venv/bin/python`, pas celui de `uv` (`ps -o pid,cmd -p <pid>` le montre). Relancer la même détection, toujours dans la session C. Attendu : le service figé ne réserve rien, l'alerte arrive par le filet à environ 2 s (`claimant=detection`). Puis, dans la session C, `kill -CONT <pid>` : le service reprend et ne renvoie rien, les envois étant déjà `sent`. La reprise à 10 s d'un envoi figé en cours n'est vérifiée que par les tests automatiques. Relancer le serveur (session A).
   - **Scénario 5, un abonnement mort.** Supprimer l'app de l'iPhone (icône de l'écran d'accueil), puis « Envoyer un test » depuis la page de Chrome. Attendu : noter ce qu'Apple répond. Si c'est 410 (des lignes `Push attempt` avec `http_status=410` et `outcome=gone` dans le journal), l'abonnement de l'iPhone a `invalid_at` rempli et Chrome reçoit « iPhone ne reçoit plus les alertes », « Ouvre Marmotte sur cet appareil pour activer les notifications ». Sinon, F-37 n'est pas garanti avec Apple : à noter dans les résultats. Observé le 2026-11-30 (iOS 27) : Apple a répondu 201, sans 410, à trois tests envoyés sur environ 3 min après la suppression de l'app ; l'abonnement est resté valide et Chrome n'a pas été prévenu. Pour réabonner l'iPhone ensuite : ouvrir l'adresse dans Safari, « Partager », « Sur l'écran d'accueil », ouvrir l'app depuis l'icône, saisir le nom, « Activer les notifications ». Une app réinstallée a une nouvelle adresse d'abonnement : elle crée un nouveau téléphone dans la base. L'ancien abonnement n'est invalide (`invalid_at` rempli) qu'après une réponse 410 ou 404 ; tant qu'Apple n'a pas répondu ainsi, il reste valide et reçoit encore les alertes. Seul le même abonnement (la même adresse) redevient valide après un 410.
   - **Scénario 6, la priorité.** `grep 'kind=cry' ~/marmotte-notifications.log ~/marmotte-detection.log | grep -c 'urgency=high'` et `grep 'kind=cry' ~/marmotte-notifications.log ~/marmotte-detection.log | grep -vc 'urgency=high'`. Attendu : le premier compte toutes les lignes d'alerte, le second rend 0 ; les lignes `kind=test` portent `urgency=normal`. C'est `Urgency: high` sur les alertes (F-24).

9. **Noter les résultats** dans `docs/plans/resultats-tests-prealables.md`, section « Lot 3 : notifications (essai sur l'iPhone) », sans le domaine réel : ce que chaque scénario a donné, la réponse d'Apple au scénario 5, les durées vues dans le journal. Si Apple refuse le jeton (403 `BadJwtToken`, ligne `Push service refused the VAPID token` en ERROR), ouvrir une entrée au backlog avec la piste du design : garder l'en-tête VAPID une heure par push service.

10. **Repartir d'une base vide (au besoin).** Les données du lot 3 sont jetables : sans appairage, chaque abonnement crée un téléphone. Arrêter d'abord les trois programmes (Ctrl+C dans chaque session), puis supprimer la base par ses chemins absolus (`/home/<utilisateur>` est le résultat de `echo $HOME` sur le Pi) et la recréer :

    ```bash
    rm -f /home/<utilisateur>/marmotte/backend/.data/marmotte.sqlite3 /home/<utilisateur>/marmotte/backend/.data/marmotte.sqlite3-wal /home/<utilisateur>/marmotte/backend/.data/marmotte.sqlite3-shm
    cd ~/marmotte/backend
    uv run python manage.py migrate
    ```

    Attendu : les deux migrations s'appliquent (sans elles, le service et la détection refusent de démarrer, en nommant `manage.py migrate`). La clé VAPID est gardée (`vapid_private.pem` n'est pas touchée) : les abonnements des téléphones restent acceptés par Apple et Google. Relancer uvicorn et le service, puis rouvrir la page sur chaque téléphone : elle renvoie l'abonnement, et les téléphones réapparaissent.

### Variante : Google Chrome sur le PC seul, sans le Pi

Elle vérifie le chemin de Google et la page sans certificat ni Pi ; le PC a alors sa propre base et sa propre clé VAPID, sans lien avec celles du Pi. Dans `backend/.env` du PC :

```
MARMOTTE_APP_URL=http://localhost:4173
MARMOTTE_VAPID_SUBJECT=https://marmotte.example
MARMOTTE_PUSH_TEST_PAGE=true
```

`MARMOTTE_VAPID_SUBJECT` est indispensable : py_vapid refuse une adresse en `http` comme identité VAPID, et `MARMOTTE_APP_URL` est ici en `http`. Sans lui, le service refuse de démarrer (`py_vapid refuses http://localhost as the VAPID subject`, rejoué sur le PC). *Amendé le 2026-12-29 (lot 10)* : sur un Mac, ajouter aussi `MARMOTTE_SIMULATION=true`, que le service des notifications demande comme le web (non rejoué ici). Puis, dans `backend/`, `uv run python manage.py migrate`, `uv run uvicorn marmotte.asgi:application` et, dans un second terminal, `uv run python -m marmotte.notifications`. Ouvrir `http://localhost:8000/push-test/` dans Google Chrome (Brave demande une option pour le push : utiliser Chrome), saisir un nom, « Activer les notifications », « Envoyer un test ». *Amendé le 2026-12-20 (lot 7)* : `MARMOTTE_APP_URL` vaut `http://localhost:4173` (`npm run preview`, qui sert l'app construite ; le port 8000 ne sert plus l'app) : c'est là que mène une notification touchée, alors que la page de test reste sur le port 8000, servie par Django. Le clic sur une notification de la page de test, d'une autre origine que l'app, n'a pas été rejoué ; pour l'essai de bout en bout sur le PC, s'abonner depuis l'app sur `http://localhost:4173` (`docs/runbooks/tester-l-app.md`).

## Vérification

La procédure est réussie quand :

- [ ] `https://sentinelle.<domaine>.fr/api/health` répond en HTTPS depuis le PC sans avertissement de certificat ;
- [ ] les deux téléphones sont abonnés (`Phone` listés, `invalid_at` vide) ;
- [ ] les scénarios 1 à 4 donnent une notification sur l'iPhone et sur Chrome, y compris avec le service arrêté ou figé (`claimant=detection` dans le journal) ;
- [ ] le scénario 6 montre `urgency=high` sur toutes les alertes ;
- [ ] le résultat du scénario 5 (réponse d'Apple) et les durées sont notés dans `docs/plans/resultats-tests-prealables.md`.

## Rollback / Annulation

- **Programmes** : Ctrl+C dans chaque session ; rien ne reste en tâche de fond.
- **Page de test** : retirer `MARMOTTE_PUSH_TEST_PAGE=true` du `.env` du Pi (ou la passer à `false`) et relancer uvicorn : `/push-test/` répond alors 404.
- **Base** : l'étape 10 la vide ; ce n'est pas réversible, mais ces données sont jetables.
- **Téléphones** : supprimer l'icône de l'écran d'accueil de l'iPhone ; sur Chrome, retirer l'autorisation de notifications du site.
- **Certificat** : le certificat émis ne s'annule pas en pratique (nginx le sert depuis le lot 7, et certbot le renouvelle) ; il n'y a rien à faire. Pour le retirer, `certbot revoke` puis `certbot delete` avec `--cert-name sentinelle.<domaine>.fr` et les trois dossiers de l'étape 3.
- **Jeton et outil** : le jeton reste utile au lot 7. S'il ne sert plus, le supprimer dans le manager d'Infomaniak, puis `rm /home/<utilisateur>/.config/marmotte/infomaniak.ini` ; `uv tool uninstall certbot` retire certbot.
- **`just deploy`** peut être rejoué à volonté : il n'écrase ni `.env`, ni `.data/`, ni le modèle YAMNet.

## Points d'attention

- **Ce qui a été rejoué.** Sur le PC : l'installation de certbot et du plugin, la liste des plugins, les options du plugin, la création du fichier de droits 600, l'écriture du `.env` par `cat`, uvicorn en HTTPS sur un certificat d'essai, `migrate`, le démarrage et l'arrêt du service, la détection d'un pleur du banc, les deux commandes `manage.py shell` et les routes de l'API. Puis, le 2026-11-30, tout le reste sur le Pi de dev, avec l'iPhone (iOS 27) et Google Chrome : certbot (`--dry-run`, puis pour de bon), `just deploy`, uvicorn en HTTPS, le service, l'abonnement des deux téléphones et les scénarios 1 à 6. Les résultats sont dans `docs/plans/resultats-tests-prealables.md`.
- **L'origine de la page doit être exactement celle de `MARMOTTE_APP_URL`** : le nom, le schéma et le port. Un abonnement et son service worker sont liés à l'origine, et la notification n'ouvre que des adresses de cette origine ; `localhost` n'est pas `127.0.0.1`, et l'adresse IP du Pi n'est pas son nom.
- **Une alerte touchée ouvre `/live`, qui n'existe pas avant le lot 6** : une page 404 est normale ici. Seul le test (scénario 1) ouvre une vraie page.

  *Amendé le 2026-12-10 (construction du lot 6)* : `/live` existe : c'est une route de l'app, que `marmotte-web` sert une fois l'app construite (`just deploy` la construit et l'envoie ; `docs/features/app.md`). Une alerte touchée ouvre alors le live ; sans l'app construite sur le Pi, `/live` répond 503 (pas 404). Le test du scénario 1 ouvre `/`, l'app.
- **Sur iPhone, un onglet de Safari ne peut pas s'abonner** : il faut l'app de l'écran d'accueil, et l'abonnement se demande dans un geste de l'utilisateur.
- **Apple ne répond pas 410** pour une app supprimée (scénario 5 : il répond 201), donc F-37 n'est pas garanti avec Apple ; il accepte en revanche le jeton VAPID (pas de 403 `BadJwtToken` au scénario 2). Aucun Android réel ici : Google passe par Chrome sur le PC.
- **Le certificat durait 90 jours, sans renouvellement automatique avant le lot 7** (une minuterie systemd le renouvelle depuis : `docs/features/nom-et-https.md`). Let's Encrypt limite les émissions répétées du même nom : ne pas relancer `certbot certonly` en boucle, essayer avec `--dry-run`.
- **Les sessions SSH portent les programmes** : si une session se ferme, son programme s'arrête.
- **L'heure du Pi au démarrage** : un Pi rallumé après une longue extinction a une heure en retard jusqu'à la synchronisation (NTP). Apple ne refuse le jeton VAPID (403) que si ce retard dépasse 12 h ; en dessous, le jeton est accepté. Le 403 est retenté. Quand l'heure saute au-delà de l'échéance de l'alerte, une livraison dont les tentatives n'avaient pas atteint l'échéance n'expire pas : elle est retentée aussitôt, et l'alerte arrive donc en retard, pas perdue. Le retard réel est le temps jusqu'à la synchronisation de l'horloge (les heures ne sont que l'écart de l'horloge). Une livraison expire seulement quand sa prochaine tentative est à l'échéance ou après ; le journal le dit alors (`Delivery expired`, avec la notification et le téléphone). Si le service et la détection s'arrêtent tous deux avant que les tentatives n'atteignent l'échéance (service arrêté et détection redémarrée, ou coupure de courant), la livraison n'expire pas non plus : l'alerte part une fois quand le service revient, peut-être en retard. Pour le test, vérifier quand même que le Pi est à l'heure avant les scénarios.

## Références

- Issue #5 (lot 3) ; plan : `docs/plans/2026-11-26-lot-3-notifications.md` (tâche 12) ; conception : `docs/plans/2026-11-26-lot-3-notifications-design.md` (section « Test sur l'iPhone »).
- Décision D97 (iPhone testé dès le lot 3, certificat avancé du lot 7).
- Plugin certbot d'Infomaniak : <https://github.com/infomaniak/certbot-dns-infomaniak> (README, option `--dns-infomaniak-credentials`, ligne `dns_infomaniak_token`, droits `dns:read` et `dns:write`) et <https://pypi.org/project/certbot-dns-infomaniak/>.
- Voir aussi : `docs/features/notifications.md`, `docs/plans/resultats-tests-prealables.md` (tâche 3 pour le nom et l'API d'Infomaniak), `backend/README.md`.
