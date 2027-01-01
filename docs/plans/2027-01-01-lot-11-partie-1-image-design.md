# Lot 11, partie 1 : l'image et le retour arrière — design

> **Statut** : validé par l'auteur le 2027-01-01. Issue : #13. Exigences préparées : F-16, F-52 à F-54 (tenues en partie 2), F-01 (partie 3). Décisions de départ : D46, D71, D72 ; P51, P52, P54, P55, P64, P68, P70. Plan d'exécution : `docs/plans/2027-01-01-lot-11-partie-1-image.md`.

## Intention

**Poser le babyphone dans la chambre et pouvoir le mettre à jour sans risquer de le perdre.** Une mise à jour ratée doit rendre le babyphone d'avant, nid et réglages compris.

Le lot 11 est découpé en trois parties, une conception et une pull request chacune :

1. **l'image, les données à part et le retour arrière** (ce document) ;
2. la mise à jour depuis l'app : annonce, lancement, vérification automatique, validation ou annulation ;
3. l'outil qui prépare la carte SD et imprime l'étiquette.

La partie 1 vient d'abord parce qu'elle porte le risque : si Mender ne tenait pas son retour arrière sur le Pi 4, il faudrait le savoir avant d'écrire les écrans.

## Objectifs, non-objectifs, anti-objectifs

- **Objectifs** :
  - la CI fabrique, à partir du même script que le Pi de dev, une **image à flasher** et un **fichier de mise à jour signé** ;
  - tout ce qui est propre à un babyphone vit sur la **partition des données**, qu'une mise à jour ne touche pas ;
  - une mise à jour qui ne démarre pas, ou que personne ne valide, **rend l'ancienne version, nid intact** ;
  - nos services tournent sous un utilisateur dédié, avec les seuls droits nécessaires ;
  - l'image publiée ne contient **aucun secret, aucun mot de passe, aucune clé d'accès** ;
  - une image est reconstruite chaque mois en brouillon, et publiée par l'auteur après essai.
- **Non-objectifs** :
  - le bouton, l'annonce, la vérification et la validation automatiques : partie 2 (ici, `mender-update` se lance à la main, en SSH) ;
  - l'outil de préparation, l'étiquette et le premier certificat automatique : partie 3 ;
  - tout le système en lecture seule (entrée 67 du backlog) ; le banc d'essai qui publie seul (entrée 68) ;
  - une image pour un autre modèle que le Pi 4.
- **Anti-objectifs** :
  - une mise à jour qui efface le nid, les Wi-Fi ou le certificat ;
  - une image et un Pi de dev qui divergent ;
  - une image qui s'ouvre à un inconnu avec un mot de passe connu de tous ;
  - une donnée écrite par oubli dans la partie système, perdue à la mise à jour suivante.

## Contraintes

- **Mender revient en arrière au redémarrage, pas avant.** Lu dans son code (client 5.2.0) : l'installation écrit la copie inactive, la désigne pour le prochain démarrage et s'arrête, sans redémarrer. Sans `mender-update commit`, le redémarrage suivant rend l'ancienne copie. Mender ne vérifie pas que Marmotte fonctionne. **À prouver sur le Pi** : sa documentation ne le dit pas pour le mode autonome.
- **La partition de démarrage n'a qu'un exemplaire.** `config.txt`, `cmdline.txt`, les overlays (micro, capteur), le micrologiciel et U-Boot ne sont ni mis à jour ni rendus par un retour arrière. **Le noyau, lui, change avec chaque image** : U-Boot le prend dans la copie du système, mais lui donne la description du matériel (`.dtb` et overlays) de la partition de démarrage, celle du jour du flashage (lu dans la commande de démarrage du binaire fourni par Mender).
- Mender garde dans `/data` la trace d'une mise à jour en cours. Après un retour arrière automatique, il refuse toute nouvelle installation tant que cette trace n'est pas close.
- La taille des deux copies du système est fixée au flashage : une image plus grosse que sa partition demande de reflasher.
- Un fichier joint à une version GitHub fait moins de 2 Go.
- Le dépôt est public : la clé privée de signature n'est que dans les secrets de GitHub Actions et chez l'auteur.
- La partition des données est en ext4, qu'un Mac ne sait pas écrire ; la partition de démarrage est en FAT, lisible partout.
- Le Pi n'a pas d'horloge sauvegardée : rien ici ne se décide d'après l'heure.

## Approches

### Construire l'image et choisir la copie au démarrage

| | Pour | Contre |
|---|---|---|
| **1. mender-convert (retenu par l'auteur)** | Choix de D71 ; l'image démarre avec la caméra (lot 0) ; le script de préparation reste commun avec le Pi de dev | La partition de démarrage reste hors de l'A/B |
| 2. Rugix | Sans U-Boot ; met en avant la lecture seule et la gestion des données ; exemple pour GitHub Actions | Remplace Mender (D71 à revoir) ; rien d'essayé avec la caméra ; Trixie et partition de démarrage non confirmés |
| 3. Fabriquer le système paquet par paquet | Contenu entièrement choisi | Beaucoup plus à entretenir, sans rien régler de l'A/B |
| 4. Copier la carte du Pi de dev | Immédiat | Elle contient des secrets ; rien de reproductible |

**La limite de la première joue à chaque nouveau noyau** : il démarre avec la description du matériel du jour du flashage. L'écart peut finir par casser le micro ou le capteur ; il faudrait alors reflasher.

| | Pour | Contre |
|---|---|---|
| **1. Accepter l'écart et le surveiller (retenu par l'auteur)** | Tous les correctifs arrivent ; un écart qui casse se voit avant la publication | Une carte d'essai à garder, jamais reflashée |
| 2. Figer le noyau | Plus d'écart | Plus de correctifs de sécurité du noyau |
| 3. Modifier la commande de démarrage de U-Boot | La description suit le noyau | Un programme de démarrage à entretenir ; une erreur empêche le Pi de démarrer |

### Empêcher les écritures hors des données

| | Pour | Contre |
|---|---|---|
| **1. Interdites à nos trois services (retenu par l'auteur)** | Quelques lignes dans les unités ; vaut aussi sur le Pi de dev, donc un oubli se voit tôt | Une coupure pendant une écriture de Debian peut encore abîmer le système |
| 2. Tout le système en lecture seule | Meilleure protection contre les débranchements | Chaque écriture de Debian, NetworkManager et nginx à rediriger ; problèmes invisibles sur le Pi de dev |

Dans les deux cas, la base reste sur une partition modifiable.

### Publier les images mensuelles

| | Pour | Contre |
|---|---|---|
| **1. Brouillon, essayé puis publié par l'auteur (retenu)** | Une caméra cassée par un correctif de Debian ne part pas chez les parents | Demande un essai court, une fois par mois au plus |
| 2. Publication automatique | Aucun travail | Le babyphone sert de banc d'essai ; une panne lente passe au travers |
| 3. Pas de reconstruction mensuelle | Le plus simple | Plus de correctifs si le projet ne bouge pas |

## Décisions de l'auteur (2027-01-01)

1. **Trois parties, une pull request chacune**, l'image et le retour arrière d'abord.
2. **mender-convert**. L'écart entre le noyau et la partition de démarrage est **accepté et surveillé** par une carte d'essai qui n'est jamais reflashée.
3. **SSH fermé**, sauf si la personne qui prépare la carte donne sa clé publique.
4. **Un compte avec mot de passe**, écrit sur l'étiquette : tiré au hasard par l'outil (partie 3) ou choisi en préparant la carte. Aucun mot de passe par défaut dans l'image. Il sert avec un écran et un clavier, et pour `sudo` ; jamais pour SSH.
5. **Deux comptes** : celui de la personne, et celui des services, sans mot de passe ni droits.
6. **Écriture interdite à nos services** hors des données et de la mémoire vive ; le reste au backlog.
7. **L'auteur publie** en V1 ; « construire » et « publier » sont deux étapes séparées, pour qu'un banc d'essai puisse un jour faire la seconde (V2).
8. **Versions à trois nombres** : une reconstruction mensuelle augmente le dernier (`1.2.0`, puis `1.2.1`). La date des correctifs s'affiche à part, jamais dans le numéro.

## La carte SD

| Partition | Contenu | Touchée par une mise à jour |
|---|---|---|
| Démarrage (FAT) | Micrologiciel, U-Boot, `config.txt`, overlays, dossier de dépôt | Non |
| Système A, système B | Raspberry Pi OS Lite, Marmotte, Python, go2rtc, nginx, certbot, modèle YAMNet, client Mender | Une seule des deux |
| Données (`/data`) | Tout ce qui suit | Non |

Chaque copie du système fait **5 Go** ; les données prennent le reste de la carte au premier démarrage. Une carte de 16 Go suffit.

**Sur la partition des données** :

- le code de l'étiquette et la clé VAPID (`MARMOTTE_DATA_DIR`) ; la base de chaque image ;
- les réglages du boîtier (le `.env`, par `MARMOTTE_ENV_FILE`) ;
- le jeton Infomaniak, les certificats et l'état de certbot ;
- les connexions de NetworkManager, Wi-Fi de configuration compris ;
- l'identité SSH du Pi, la clé publique autorisée, l'empreinte du mot de passe du compte ;
- l'état de Mender.

**Tout le reste appartient à l'image.** Le code va dans `/opt/marmotte`, lisible mais pas modifiable par les services. `/srv/marmotte/frontend` garde l'app construite.

## L'allumage

Un programme de préparation, `marmotte-prepare`, tourne à chaque démarrage, **avant** NetworkManager, SSH, nginx et nos services. Il ne demande jamais le réseau. Sur un démarrage ordinaire, il ne change rien.

1. **Dépôt.** Il prend les fichiers posés sur la partition de démarrage (ci-dessous), les range dans les données, puis les efface du dépôt.
2. **Données.** Il crée les dossiers manquants, avec leurs droits ; il tire la clé secrète de Django et l'identité SSH si elles manquent.
3. **Wi-Fi.** NetworkManager lit et écrit ses connexions dans les données.
4. **Accès.** Mot de passe posé sur le compte s'il existe, sinon compte verrouillé. SSH démarre seulement si une clé publique existe. Une clé sans mot de passe ouvre une session sans `sudo`, donc incapable de réparer : le journal le dit, et le runbook demande les deux.
5. **nginx.** Sa configuration est remplie avec le nom du babyphone, lu dans les réglages (fait aujourd'hui par `prepare-pi.sh`). Sans réglages ou sans certificat, nginx ne démarre pas et le journal dit pourquoi ; dans l'image, il est donc désactivé par défaut (aujourd'hui, il sert la page de Debian).
6. **Base**, dans une unité à part, avant nos trois services seulement et avec une durée limitée : copie et migration (section suivante), sous l'utilisateur des services. La lecture des variables de U-Boot et l'effacement des autres bases se font à part, en root, sans jamais ouvrir une base ; `marmotte-app` n'a pas accès à la carte elle-même. Une base bloquée ne doit retarder ni le réseau, ni SSH.

**Un échec d'une étape n'empêche pas les autres** : un jeton mal écrit ne doit pas fermer SSH, qui sert justement à réparer. **Dans l'image, nos trois services ne démarrent que si la base est déclarée prête** par cette étape ; sur le Pi de dev, qui n'a pas cette étape, les unités n'ont pas cette condition. Aujourd'hui, seules la détection et les notifications vérifient les migrations, pas le web, et aucune ne remarque une base plus récente que le code.

### Le dossier de dépôt

La personne qui prépare la carte pose ses fichiers dans un dossier `marmotte/` de la partition de démarrage, visible depuis Linux, macOS et Windows : réglages, jeton Infomaniak, clé publique SSH, empreinte du mot de passe. Le Pi les prend au démarrage suivant.

- Un fichier pris **remplace** l'ancien : remettre la carte dans un PC permet de changer un mot de passe perdu ou d'ajouter une clé. Il faut avoir la carte en main, donc déjà accès à tout.
- Un fichier illisible ou mal formé est laissé en place et dit au journal ; l'ancien reste valable.
- En partie 1, ces fichiers se préparent à la main, avec un runbook. L'outil de la partie 3 écrira les mêmes, et y ajoutera le code de l'étiquette et le Wi-Fi de configuration. En partie 1, ces deux-là se créent avec les commandes actuelles (`create_label_code`, `create_setup_wifi`).

## La base et les versions

**Le problème** : la nouvelle version migre la base au démarrage. Revenue, l'ancienne trouverait une base qu'elle ne connaît pas.

**Chaque image a sa propre base**, rangée sous son **identifiant de construction** (deux constructions de la même version en ont deux). Une nouvelle image travaille sur une copie ; celle de l'ancienne image n'est jamais touchée, donc un retour arrière n'a **rien à remettre**. Le code de l'étiquette, la clé VAPID et les autres fichiers restent communs.

Un fichier retient la **dernière base utilisée**. U-Boot dit le reste : si une validation est attendue (`upgrade_available`), et quelle copie démarrera la prochaine fois. **L'image en marche attend d'être validée** quand une validation est attendue **et** que la copie désignée est celle qui tourne. Le second point compte : après une installation, ou un `mender-update rollback` lancé à la main, c'est l'autre copie qui est désignée.

| Au démarrage | Action |
|---|---|
| La dernière base utilisée est celle d'une **autre** image, et l'image en marche attend d'être validée ou n'a pas de base | Nouvelle image : une vieille base à elle est d'abord effacée, avant toute autre vérification ; copie neuve de la dernière base utilisée, puis migration |
| Sinon, et l'image en marche a sa base (démarrage ordinaire, retour arrière, même image réinstallée) | Migrations manquantes appliquées (aucune d'ordinaire) |
| Aucune base n'existe | Première installation : base créée |

Une fois la base prête, elle devient la « dernière utilisée » ; puis les bases des autres images sont effacées, **seulement si** aucune validation n'est attendue et que la copie désignée est celle qui tourne, les deux relus juste avant d'effacer.

- La copie est complète et cohérente, journal WAL compris, et prend son nom définitif seulement une fois copiée **et migrée**.
- **Base plus récente que le code** (ancienne version installée exprès) : base déclarée non prête, et la dernière base utilisée n'est pas touchée. Tant que la mise à jour n'est pas validée, le redémarrage suivant rend la version d'avant. Si elle l'a été quand même, il faut installer une version au moins aussi récente ; la base est gardée jusque-là.
- **Réglages manquants ou illisibles** : base non prête, nouvel essai au démarrage suivant.
- **Courant coupé** pendant l'installation, ou entre le premier démarrage de la nouvelle version et sa validation : l'ancienne version revient, avec sa base intacte. Coupé une fois l'installation finie, c'est un redémarrage ordinaire : la nouvelle version démarre.
- Ce qui a changé entre la mise à jour et le retour arrière est perdu. C'est accepté : quelques minutes quand la partie 2 limitera l'attente ; en partie 1, tout ce qui suit le premier démarrage de la nouvelle version. Un nid effacé par le bouton caché pendant cette attente reviendrait donc avec l'ancienne version.

**Clore la mise à jour dans Mender.** Si aucune validation n'est attendue mais que Mender garde une trace, `marmotte-prepare` la clôt **avant l'étape « base »**, sans quoi toute mise à jour suivante serait refusée. Deux pièges, lus dans son code : `mender-update rollback` est refusé dans certains états (il faut alors `mender-update resume`), et il peut désigner l'autre copie pour le prochain démarrage si le courant a été coupé pendant une validation. À la fin, la copie désignée doit donc être **celle qui tourne**, sinon elle est remise.

## Un système bloqué redémarre seul

Mender ne revient en arrière qu'au redémarrage. Un noyau qui plante reste figé par défaut.

- **Plantage du noyau** : redémarrage seul après 10 s, actif dès le tout début du démarrage, même si la partie système est illisible.
- **Système figé** : le chien de garde matériel du Pi le redémarre. Raspberry Pi OS l'active déjà une fois systemd lancé (1 minute) ; il reste à couvrir le tout début du démarrage, avec le réglage prévu pour cela dans `config.txt` (`kernel_watchdog_timeout`, à essayer).
- **Pas couvert ici** : un système qui démarre mais dont Marmotte ne marche pas, ou qui s'arrête dans le mode de secours de Debian. Il faut alors le débrancher ; la partie 2 ajoutera un délai de validation.

## Les comptes et les droits

| Compte | Sert à | Mot de passe | Droits |
|---|---|---|---|
| `marmotte` | La personne qui dépanne | Celui de l'étiquette ; verrouillé s'il n'est pas défini | `sudo`, mot de passe demandé |
| `marmotte-app` | Nos trois services et certbot | Aucun, connexion impossible | Ci-dessous |
| `go2rtc` | Le live (inchangé) | Aucun | Caméra et micro |

- **SSH** : par clé seulement, jamais en root, jamais par mot de passe.
- **`marmotte-app`** a le micro, les GPIO et les droits polkit que la règle actuelle donne à l'utilisateur du déploiement : relancer go2rtc, redémarrer le Pi, piloter NetworkManager. Il perd celui de démarrer et d'arrêter nos services, qui ne sert qu'à `just deploy` : sur le Pi de dev seulement, ce droit va au compte du développeur, qui peut aussi y lancer une commande sous `marmotte-app` sans mot de passe (`just deploy` et `just setup-wifi` n'ont pas de terminal pour le demander).
- **Nos services** n'écrivent que dans les données et `/run/marmotte`, ne voient pas les dossiers personnels et ne peuvent pas gagner de droits. Chaque restriction est gardée seulement si tout marche encore sur le Pi : micro partagé (`dsnoop`), filtre de la caméra et bouton (`pinctrl`), capteur, `nmcli`, redémarrage.
- **`marmotte-app` a un numéro d'utilisateur et de groupe fixe** : attribué au hasard des paquets, il pourrait changer d'une image à l'autre, et la base appartiendrait à un autre compte.

## Ce que Raspberry Pi OS fait seul, et qu'il faut empêcher

- **L'assistant de premier démarrage** (création d'un compte, cloud-init).
- **La création d'une nouvelle identité SSH** au premier démarrage de chaque copie (`regenerate_ssh_host_keys`), et l'ouverture de SSH par un simple fichier `ssh` sur la partition de démarrage (`sshswitch`).
- **La mise à jour de la mémoire de démarrage du Pi** (`rpi-eeprom-update`) : un retour arrière ne la déferait pas.
- **Le Wi-Fi éteint par défaut** : l'image officielle écrit `WirelessEnabled=false` dans l'état de NetworkManager, gardé dans la partie système. Sans câble, le babyphone serait injoignable après chaque mise à jour. L'image l'écrit allumé, pays réglé.
- **La partition des données n'est pas vérifiée au démarrage** après la conversion : elle doit l'être, le babyphone étant débranché sans être éteint.

## La construction par la CI

Un workflow séparé de la CI des pull requests, qui garde sa durée.

1. **Partir** de l'image officielle de Raspberry Pi OS Lite 64 bits, d'une version fixée, empreinte vérifiée, sur une machine ARM de GitHub. Les paquets de Debian y sont mis à jour : c'est le seul endroit où un `apt upgrade` est permis.
2. **Préparer** : `prepare-pi.sh` dans l'image ouverte, puis Marmotte (back et ses dépendances, app construite, modèle YAMNet).
3. **Convertir** avec mender-convert, d'une version fixée.
4. **Signer** le fichier de mise à jour. Le client installé refuse un fichier sans signature valable. **Les constructions d'essai ont leur propre paire de clés** : une image d'essai n'accepte que la clé d'essai, et un fichier cassé exprès ne s'installe sur aucun vrai babyphone, même téléchargé par un inconnu.
5. **Vérifier** que l'image ne contient ni `.env`, ni clé, ni mot de passe, ni base, ni connexion Wi-Fi.
6. **Déposer un brouillon** de version GitHub : image compressée, fichier signé, empreintes, liste des paquets et de leurs versions. **Une version mensuelle n'a pas d'image à flasher**, seulement la mise à jour : sa partition de démarrage n'aurait été essayée par personne. Une carte neuve se flashe avec la dernière image essayée, puis se met à jour.

**Quand** :

- **une nouvelle version** : sur l'étiquette Git `vX.Y.Z`, qui doit être égale à `__version__` ;
- **chaque mois** : la **dernière version publiée** est reconstruite, jamais `main`, dont le code n'a pas été essayé. La construction part d'un commit posé sur son étiquette, qui ne change que la version (`__version__` et `openapi.json`) ; seul le dernier nombre augmente. Rien n'est fait si aucune version n'a été publiée. Publier ce brouillon crée son étiquette Git, qui ne doit pas relancer une construction ;
- **à la main**, depuis une branche : pour les essais, sans brouillon, avec le choix d'un **défaut volontaire** (ci-dessous).

**Publier** est un geste à part : l'auteur **installe le brouillon comme une mise à jour** sur la carte d'essai (image, son, une alerte, température, réseau), le valide, puis le publie sur GitHub. Cette carte part de la première version publiée et **n'est jamais reflashée** : elle vieillit comme celle du babyphone. L'image à flasher d'une nouvelle version s'essaie à part, sur une autre carte.

**Avant la toute première publication** : flasher le brouillon, y installer son propre fichier signé, le valider. Sinon, une erreur entre la clé secrète et celle de l'image ne se verrait qu'à la deuxième version, et il faudrait reflasher chaque carte.

**La clé de signature** est créée par l'auteur, une fois, avec une commande donnée par le runbook. La clé publique est dans le dépôt et dans l'image. La clé privée est dans un secret accessible aux seules constructions de versions (jamais depuis une branche quelconque), et chez l'auteur. Perdue aux deux endroits, il faut reflasher chaque babyphone.

## Le script de préparation et le Pi de dev

- **`prepare-pi.sh` garde un seul contenu et gagne un mode « image »** : il installe et active, mais ne démarre rien, ne parle ni à systemd en marche ni à NetworkManager, et ne demande ni utilisateur `sudo` ni réglages.
- Ce qui dépend d'un babyphone précis (nginx rempli, nom, Wi-Fi) passe dans `marmotte-prepare`, qui tourne **aussi sur le Pi de dev**.
- **Le Pi de dev a le même rangement** : mêmes comptes de service, `/opt/marmotte`, `/data` (un simple dossier de sa carte, sans A/B ni Mender). Le développeur y garde son compte et son accès SSH habituels : les étapes « dépôt » et « accès » de `marmotte-prepare`, la création d'une identité SSH et la clôture dans Mender n'y font rien.
- **Un seul déplacement de ses données**, fait par `prepare-pi.sh` : services arrêtés, copie, vérification, puis bascule. Les anciens dossiers sont gardés et signalés, jamais effacés par le script. Les chemins absolus que certbot écrit dans ses fichiers de renouvellement sont corrigés.
- **Sa base reste unique**, dans `MARMOTTE_DATA_DIR`, et `just deploy` la migre comme aujourd'hui : l'étape « base » n'existe que dans l'image.
- `just deploy` et `just setup-wifi` gardent leurs arguments. Ce qu'ils lancent sur la base ou sur NetworkManager (`migrate`, `create_setup_wifi`, `create_label_code`) tourne sous `marmotte-app`.
- Python et certbot, installés par uv, quittent le dossier personnel, que les services ne voient plus.

## Essai sur le Pi, avant le code qui en dépend

Sur la carte de 16 Go. **Un échec du point 2 ou 3 arrête la partie et revient vers l'auteur** : c'est D71 qui serait en cause.

1. La CI sait ouvrir l'image de Raspberry Pi OS, y lancer une commande, la convertir et rendre une image qui démarre, caméra et micro compris. Au passage : le Wi-Fi est allumé, et toutes les connexions de NetworkManager sont dans un seul dossier (la version de Raspberry Pi peut aussi écrire dans `/etc/netplan`). Vérifier aussi si le noyau reçoit l'`initramfs` de la partition de démarrage, qui daterait alors du flashage.
2. Une mise à jour installée puis validée reste en place après deux redémarrages.
3. Une mise à jour jamais validée, et une autre qui ne démarre pas, rendent l'ancienne version. Pour la seconde, sans toucher au Pi. Après chacune, une nouvelle mise à jour s'installe.
4. Le chien de garde matériel redémarre un Pi figé exprès, tôt et tard dans le démarrage. U-Boot attend 2 s une touche (clavier USB ou port série) : vérifier que des parasites ou un clavier branché ne l'arrêtent pas.

Ces essais se font avec une image minimale, sans Marmotte. Ils disent aussi le temps d'installation et la taille réelle du système.

## Tests automatiques

- **Base et versions** : chaque ligne du tableau, une coupure à chaque étape, une copie incomplète, l'effacement après validation, une base plus récente que le code, l'ancienne version réinstallée sans redémarrage après la validation, la même image réinstallée, une version validée sans base prête, un `mender-update rollback` lancé pendant la copie ou avant de relancer l'étape, un premier démarrage sans réglages puis avec.
- **Trace de Mender** : close après un retour arrière ; refus de `rollback` ; copie désignée remise sur celle qui tourne.
- **`marmotte-prepare`** : premier démarrage, démarrage ordinaire sans changement, fichier du dépôt mal formé, étape en échec qui laisse passer les autres, ni clé ni mot de passe.
- **Secrets** : la vérification de l'image échoue si un `.env` ou une clé y est glissé.
- **Unités** : lues par `systemd-analyze verify`, comme aujourd'hui.
- **Version** : l'étiquette différente de `__version__` arrête la construction.

## Livrable sur le vrai matériel

Sur le Pi 4 et la carte de 16 Go, avec un nid d'essai. La carte de dev n'est pas touchée avant le point 8.

1. L'image flashée démarre ; les fichiers du dépôt sont pris ; l'app s'ouvre par son nom en HTTPS ; un téléphone crée le nid, voit le live et reçoit une alerte.
2. Sans clé déposée, SSH est fermé. Avec elle, il s'ouvre, et refuse un mot de passe. Le mot de passe ouvre une session avec un écran et un clavier.
3. **Mise à jour réussie** : installée, validée ; nid, réglages, Wi-Fi et certificat intacts ; aucun avertissement d'identité SSH sur le PC.
4. **Mise à jour jamais validée**, contenant une migration de plus : au redémarrage, l'ancienne version revient avec le nid d'avant.
5. **Mise à jour qui ne démarre pas** : l'ancienne version revient seule.
6. **Courant coupé** pendant l'écriture de la copie inactive, puis pendant la migration : le babyphone redémarre sur l'ancienne version, avec son nid (point 5 des « Review Focus » du plan directeur). Une nouvelle mise à jour s'installe ensuite.
7. Un fichier non signé, puis signé par une autre clé, sont refusés.
8. Le Pi de dev, après `just prepare-pi` et `just deploy`, garde son nid et passe les essais habituels : live, alerte, Jour / Nuit, température, changement de Wi-Fi, redémarrage depuis l'app.

Les points 4 et 5 utilisent les défauts volontaires du workflow. Ces fichiers ne sont jamais joints à une version.

## Documentation à mettre à jour

- `docs/features/image-et-mises-a-jour.md` (nouveau) : rangement, allumage, base et versions, limite de la partition de démarrage.
- Runbooks (nouveaux) : préparer une carte à la main ; créer la clé de signature ; essayer et publier un brouillon ; essayer une mise à jour et un retour arrière.
- `docs/technique/choix-techniques-et-architecture.md` : § 6.2 à 6.5, 15 et 20.1 ; plan directeur : découpage du lot 11.
- `CLAUDE.md` : commandes, réglages, chemins et règle de version. `backend/README.md`.
- Runbooks et docs qui citent `~/marmotte/backend` ou `~/.config/marmotte`.

## Laissé au constructeur

- La façon d'ouvrir l'image dans la CI (`chroot`, `systemd-nspawn` ou autre) et de découper `prepare-pi.sh`.
- Le langage de `marmotte-prepare`, tant que la partie lancée en root reste courte et que la base n'est ouverte que par `marmotte-app`.
- Les sous-dossiers de `/data`, le format de l'identifiant de construction, l'algorithme de signature parmi ceux de Mender.
- La liste exacte des restrictions systemd.
- La forme des défauts volontaires.
- La manière dont le numéro mensuel revient sur `main`, protégée, où `__version__` est défini une seule fois.

## Choix faits à la conception, à relire

- **Le dossier de dépôt** sur la partition de démarrage, au lieu d'écrire directement dans les données : un Mac ne sait pas écrire cette partition. Le résultat est celui décidé, la clé finit dans les données.
- **Les noms des comptes**, `marmotte` et `marmotte-app`.
- **5 Go par copie du système** : large, parce que la taille ne change plus sans reflasher.
- **La reconstruction mensuelle part de la dernière version publiée**, pas de `main`.
- **Deux paires de clés de signature**, une pour les versions, une pour les essais.
- **Une base par image**, au lieu d'une copie de sauvegarde à remettre (P55) : même résultat, sans étape de restauration qu'une coupure pourrait laisser à moitié faite. C'est fait en partie 1, sans quoi le retour arrière ne rend pas le nid.
- **Pas d'image à flasher pour les versions mensuelles.**
- **Le Pi de dev change de rangement**, avec le déplacement de ses données.
- **L'image s'appelle `marmotte` sur le réseau** (`marmotte.local`), pour ne pas se confondre avec `marmotte-dev`.

## Reports et risques connus

- **Partie 2** : délai de validation, entrée en Maintenance (posée avant l'installation, elle est dans les deux bases et doit être retirée dans les deux cas), version installée lue dans l'image et non dans Mender, qui peut garder l'ancien nom, entrée 60 du backlog (pannes annoncées à la fin d'une maintenance), conseil de mettre à jour à la maison (F-55) ; configuration des journaux promise pour le lot 11 (lignes INFO du web, entrée 25 du backlog).
- **Partie 3** : premier certificat. Sans lui, nginx ne démarre pas, donc la page du Wi-Fi de configuration non plus : un babyphone neuf ne s'installe pas encore sans câble.
- **Noyau et partition de démarrage** : si l'écart finit par casser quelque chose, la version n'est pas publiée. La suite demande un reflashage de chaque babyphone, nid à refaire, ou la modification de U-Boot écartée plus haut.
- **Workflow mensuel** : GitHub suspend les tâches programmées d'un dépôt public sans activité depuis 60 jours. Le runbook de publication dit comment le relancer.
- **Licences** : l'image redistribue des logiciels GPL de Debian et de Raspberry Pi. La liste des paquets et l'adresse de leurs sources sont jointes à chaque version ; à revoir avant une large diffusion.
- **Une carte abîmée** dans sa partition des données n'est couverte par rien : reflasher, puis refaire le nid.
