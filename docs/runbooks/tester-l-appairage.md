# Procédure : mettre en place et essayer l'appairage sur le Pi

Dernière vérification : 2026-12-25 · df52d1d

## Résumé

Cette procédure câble le bouton de réinitialisation, met à jour le Pi de dev avec le lot 8 (`docs/features/appairage.md`), crée le code de l'étiquette, puis déroule le livrable : refus sans clé, création du nid, limite des essais, retrait pendant le live, bouton, retour du super admin, durée de l'appairage.

**Rejouée sur le Pi par l'auteur le 2026-12-25**, étapes 1 à 11. Restent à faire : à l'étape 7, l'entrée d'un appareil à une autre adresse pendant l'attente ; à l'étape 11, un nouvel essai du son avec un mode Concentration ; à l'étape 12, le résultat (essai commencé le 2026-12-25). Détail : `docs/plans/resultats-tests-prealables.md`, section « Lot 8 ».

> **Attention : la mise à jour efface les appareils enregistrés.** La migration supprime les téléphones et les abonnements d'avant le lot 8, et met fin à toute Sieste ou Surveillance. Chaque appareil est à appairer de nouveau. Ne pas la lancer pendant que quelqu'un compte sur les alertes.

## Prérequis

- [ ] Le Pi de dev répond en SSH et l'app s'ouvre en `https://<nom>` (lot 7, `docs/runbooks/tester-le-nom-et-le-https.md`).
- [ ] `just`, `rsync` (GNU 3.2.3 ou plus sur un Mac), Node dans le shell (`nvm use` dans `frontend/`).
- [ ] Un bouton poussoir à 4 pattes, une plaque d'essai ou de quoi souder, deux fils Dupont.
- [ ] Un iPhone, un second appareil (iPad, PC ou téléphone), un PC avec `curl`, la caméra et le micro branchés (étape 7 : un troisième accès, par exemple l'iPad dans Safari s'il a l'app installée, ou un autre téléphone).

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["PC"]
        JUST["just prepare-pi<br/>just deploy"]
        CURL["curl sans cookie"]
    end
    subgraph Pi["Pi de dev"]
        BTN["Bouton<br/>broches 13 et 14"]
        WEB["marmotte-web"]
        DET["détection et<br/>notifications"]
        LABEL["code de l'étiquette"]
    end
    subgraph Tel["Appareils"]
        IPHONE["iPhone<br/>super admin"]
        OTHER["Second appareil"]
    end
    JUST --> Pi
    CURL --> WEB
    BTN --> WEB
    LABEL --> WEB
    IPHONE --> WEB
    OTHER --> WEB
```

## Étapes

```mermaid
flowchart TD
    A["1. Câbler, Pi éteint"] --> B["2. Essayer le bouton<br/>avec pinctrl"]
    B --> C["3. prepare-pi, redémarrer, deploy"]
    C --> D["4. Relancer les services,<br/>créer le code de l'étiquette"]
    D --> E["5 à 11. Le livrable"]
```

1. **Câbler le bouton, Pi éteint** (`sudo poweroff`, puis débrancher l'alimentation).
   - Bouton à 4 pattes : relier **deux pattes en diagonale**, l'une à la **broche 13** (GPIO 27), l'autre à la **broche 14** (masse). Les fils n'ont pas de sens. Les pattes sont reliées par paires à l'intérieur : en diagonale, on est sûr d'en prendre une de chaque paire.
   - **Pas de résistance** : le Pi a un tirage interne vers le haut, que Marmotte active. Relâché, la broche est à 3,3 V ; appuyé, elle est à la masse.
   - Les broches 13 et 14 sont face à face. La broche 1 est du côté de la carte microSD ; les numéros pairs sont au bord de la carte.
   - **Jamais sur les broches 1, 2, 4 ou 17** (alimentation) : un appui pourrait faire un court-circuit. La **broche 11**, juste à côté de la 13, commande le filtre de la caméra (GPIO 17) : ne pas les confondre.
   - Les pattes sont courbées, des fils Dupont femelles tiennent mal : plaque d'essai, ou fils soudés et isolés.

2. **Essayer le bouton avant d'installer**, sur le Pi :

   ```bash
   pinctrl set 27 ip pu
   while true; do pinctrl get 27; sleep 1; done
   ```

   Attendu : `hi` relâché, `lo` appuyé (Ctrl+C pour arrêter). Cet essai n'efface rien, et le réglage disparaît au redémarrage.

   Sortie réelle du Pi, bouton relâché (2026-12-25) ; la ligne « appuyé » n'a pas été notée :

   ```text
   27: ip    pu | hi // GPIO27 = input
   ```

   | Ce qui s'affiche | Cause probable |
   |---|---|
   | toujours `lo` | deux pattes de la même paire : prendre la diagonale |
   | toujours `hi` | mauvaise broche ou mauvais contact |

   **Noter une ligne « relâché » et une ligne « appuyé »** : le code n'accepte qu'une réponse de la forme `27: ip pu | hi // …`. Une autre forme est journalisée en erreur et le bouton ne fait rien.

3. **Mettre à jour le Pi**, depuis la branche `feat/10-pairing` (à la racine du dépôt sur le PC). D'abord, sur le Pi, arrêter une Sieste en cours, puis le web, la détection, le service des notifications (depuis le lot 9 : `systemctl stop marmotte-web marmotte-detection marmotte-notifications`, sans `sudo`) et tout go2rtc lancé à la main, et **copier la base** :

   ```bash
   cp -a ~/marmotte/backend/.data ~/marmotte-data-avant-lot8
   ```

   Cette copie contient des **clés privées** : elle reste sur le Pi et se supprime à la fin de l'essai. Puis, sur le PC :

   ```bash
   just prepare-pi
   ssh -t -i ~/.ssh/id_ed25519_raspi marmotte-dev.local sudo reboot
   # attendre que le Pi réponde de nouveau (ssh ou ping), une à deux minutes
   cd frontend && nvm use && cd ..
   just deploy
   ```

   Attendu : `prepare-pi` ajoute `gpio=27=ip,pu` à `config.txt` et annonce un redémarrage nécessaire ; `just deploy` applique la migration `phones.0002_forget_unpaired_phones` et les migrations du nid, sans toucher à `.data/` sinon. Une app déjà installée sur l'iPhone : la fermer complètement et la rouvrir.

4. **Relancer les services, puis créer le code de l'étiquette**, sur le Pi (une session par programme, `docs/runbooks/tester-le-live-sur-le-pi.md`, étape 7, « Lancer le web, la détection et le service des notifications ») : le web, la détection et le service des notifications. *Amendé le 2026-12-26 (lot 9)* : `just deploy` les a déjà relancés comme services : rien à lancer à la main. Puis :

   ```bash
   cd ~/marmotte/backend
   uv run python manage.py create_label_code
   uv run pytest -m hardware marmotte/nest
   ```

   Attendu : le code s'affiche **une seule fois** (le noter) ; le test matériel passe (il lit le bouton).

5. **Sans clé, tout répond 401** (depuis le PC, sans cookie) :

   ```bash
   curl -sS --max-time 5 -w ' [%{http_code}]\n' https://sentinelle.<domaine>.fr/api/state
   curl -sS --max-time 5 -w ' [%{http_code}]\n' https://sentinelle.<domaine>.fr/api/state/events
   curl -sS --max-time 5 -w ' [%{http_code}]\n' -X POST -H 'Content-Type: application/json' -d '{"sdp":"x"}' https://sentinelle.<domaine>.fr/api/live/offer
   ```

   Attendu : trois fois `"code": "not_paired"` et `[401]`.

6. **Créer le nid sur l'iPhone** (app installée). Attendu : le premier lancement demande le code de l'étiquette, le nom du nid, le code de sécurité, le prénom et le nom de l'appareil. À l'étape des notifications, toucher **« Activer »** avant d'inviter. Puis « Ajouter un appareil » (dans Appareils) et appairer un **second appareil** (l'iPad avec l'app installée, ou le PC dans sa fenêtre ordinaire) avec le nom du nid, le code de sécurité et le code d'invitation : l'iPhone reçoit « Nouvel appareil dans le nid ». Activer les notifications sur le second, « Envoyer un test » : les deux le reçoivent. **2 places sur 6.**

7. **Cinq codes faux**, depuis un navigateur **jamais appairé** : une fenêtre privée du PC, sur `https://sentinelle.<domaine>.fr`, « Rejoindre le nid » avec le bon nom, le bon code de sécurité et un code d'invitation au hasard. Attendu : au sixième essai, « Trop d'essais. » avec le temps restant. Pendant cette attente, un appareil à **une autre adresse** entre avec une vraie invitation (« Ajouter un appareil » sur l'iPhone, « Une autre personne ») : par exemple l'iPad dans un onglet de Safari, ou un autre téléphone. S'il attend aussi, les deux passent par la même adresse (en IPv6, le même `/64` ; répéteur, second routeur) : c'est la règle, refaire avec un appareil sur une autre adresse. La fenêtre privée ne prend pas de place ; le troisième appareil en prend une : **3 sur 6**.

8. **Retirer un appareil pendant qu'il regarde le live** : ouvrir le live sur le second appareil et sur l'iPhone, puis, depuis l'iPhone, retirer le second (Appareils, « Retirer »). Attendu : son image s'arrête, « Cet appareil n'est plus appairé » s'affiche, **l'alarme ne sonne pas**, et la notification « Cet appareil a été retiré du nid » arrive. Noter le temps avant l'arrêt de l'image, et avant le retour du live de l'iPhone. **2 places sur 6** (iPhone, troisième appareil).

9. **Tenir le bouton environ 10 secondes pendant une Sieste** (la lancer depuis l'iPhone, par « Mise en place »). Attendu : la Sieste se termine (« Sieste terminée »), les appareils aux notifications actives reçoivent « Le nid a été effacé », aucun n'est plus appairé, et le code de l'étiquette permet de créer un nid de nouveau. Il n'y a pas de voyant : on vérifie dans l'app. **0 place.**

10. **Retour du super admin.** Sur l'iPhone, « Appairer cet appareil », recréer le nid (code de l'étiquette, nouveau code de sécurité), « Activer » ; réinviter le second appareil et y activer les notifications (**2 sur 6**). Puis supprimer et réinstaller l'app sur l'iPhone ; sur « Rejoindre le nid », « Je suis le super admin et je n'ai plus d'appareil » : code de l'étiquette et code de sécurité. Attendu : le nid est intact, l'ancien iPhone a disparu de la liste (il était le seul du super admin), le second appareil reçoit « Le super admin a appairé un nouvel appareil ». L'ancien iPhone est prévenu aussi (« Cet appareil a été retiré du nid » et le message du retour) : ces messages partent vers son ancien abonnement. Comme l'app a été supprimée, il ne s'affiche pas forcément ; noter ce qui arrive. Réactiver les notifications sur l'iPhone. Toujours **2 sur 6**.

    Pour voir le message de retrait, remplacer un appareil qui marche : sur l'iPhone, « Ajouter un appareil », la personne du second appareil, « Il remplace… », puis rejoindre avec le troisième accès. Attendu : le second, remplacé, reçoit « Cet appareil a été retiré du nid » (et pas « Nouvel appareil dans le nid ») et affiche « Cet appareil n'est plus appairé ».

11. **L'alarme avec la fenêtre d'invitation ouverte.** Sur l'iPhone, **désactiver tout mode Concentration**. Une Sieste lancée, ouvrir « Ajouter un appareil » sur l'iPhone, puis arrêter le web (Ctrl+C) et garder l'app à l'écran. Attendu : au bout de 2 minutes, la fenêtre se ferme, l'alarme sonne et « Arrêter l'alarme » l'arrête. Relancer le web. Résultat connu (2026-12-25) : iPhone sur silence sans Concentration, l'alarme est entendue ; avec un mode Concentration, elle ne l'a pas été (un seul essai, à confirmer). Puis refaire avec un mode Concentration activé, et noter si l'alarme s'entend.

12. **Durée de l'appairage.** Fermer l'app de l'iPhone, éteindre le téléphone, rouvrir le lendemain, puis après plus de 7 jours. Attendu : toujours appairé. Noter la date de départ ; ce point se note dans les résultats sans retenir la fusion.

## Vérification

- [ ] les trois `curl` sans cookie répondent 401 ;
- [ ] le test matériel du bouton passe ;
- [ ] les points 6 à 11 donnent le résultat attendu ;
- [ ] les résultats sont notés dans `docs/plans/resultats-tests-prealables.md`, section « Lot 8 », sans nom, code ni domaine réels, avec la sortie réelle de `pinctrl get 27` (sans autre donnée) ;
- [ ] quand l'essai est concluant, la copie `~/marmotte-data-avant-lot8` du Pi est supprimée.

## Rollback / Annulation

- **Le nid** : le bouton l'efface ; le code de l'étiquette en recrée un. Un nouveau code d'étiquette : `create_label_code --replace`.
- **Revenir à `main`** : **d'abord**, sur le Pi, services arrêtés (`systemctl stop marmotte-<nom>`) et le code du lot 8 **encore en place** :

  ```bash
  cd ~/marmotte/backend && uv run python manage.py migrate phones 0001
  ```

  puis, sur le PC, revenir sur `main` et `just deploy` (pour un `main` d'avant le lot 10 : `just prepare-pi`, puis `just deploy`). **Sans la première commande, plus aucun appareil ne peut s'abonner** (la base garde une colonne obligatoire que `main` ne connaît pas). Les appareils d'avant le lot 8 ne reviennent pas ; ceux retirés pendant l'essai réapparaissent dans la liste, sans recevoir les alertes. Les tables du nid restent, sans gêner `main`. Si le lot 8 revient ensuite, le nid est toujours là mais les appareils sont de nouveau effacés : retour du super admin (étape 10) ou bouton.
- **La copie de la base** : si la commande échoue, services arrêtés, écarter `.data/` et remettre la copie à sa place (`mv ~/marmotte/backend/.data ~/marmotte-data-lot8 && cp -a ~/marmotte-data-avant-lot8 ~/marmotte/backend/.data`), puis revenir sur `main`. Sans cette copie, la suppression des anciens appareils est **définitive**. Les deux dossiers écartés se suppriment ensuite.
- **Le câblage** : débrancher, Pi éteint. La ligne `gpio=27=ip,pu` sans bouton ne gêne rien.

## Points d'attention

- **Le web seul lit le bouton** : arrêté, le bouton ne fait rien. Pendant une maintenance, il est ignoré.
- **`curl` avec une clé** : « Appeler l'API à la main » dans `docs/features/appairage.md`.
- Lancer un seul Uvicorn : une seconde instance sert l'API sans la tâche du bouton.
- La purge des appareils retirés attend le prochain tour quotidien du service des notifications.

## Références

- Issue #10 ; `docs/plans/2026-12-23-lot-8-appairage.md`, tâche 12.
- Voir aussi : `docs/features/appairage.md`, `docs/runbooks/tester-le-nom-et-le-https.md`, `docs/runbooks/tester-le-live-sur-le-pi.md`.
