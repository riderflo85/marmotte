# Résultats des tests préalables (lot 0)

L'auteur a fait les tests sur le Pi de développement les 22 et 23 novembre 2026, d'après le plan `docs/plans/2026-11-19-lot-0-preparation.md`. Les fichiers d'essai (scripts, enregistrements, journaux) restent hors du dépôt.

## Synthèse

| Tâche | Résultat | Choix confirmé |
|---|---|---|
| 1. Achats | Réussi, avec un écart : capteur SHT31-D au lieu du SHT40 | — |
| 2. Pi de développement | Réussi : Pi 4 Rev 1.4 de 8 Go, caméra vue, alimentation saine | — |
| 3. « DNS rebinding » | Réussi sur le réseau de la maison ; famille et partages de connexion pas encore testés | T6 (à la maison) |
| 4. Endurance de go2rtc | Réussi : 2 h fluides, délai sous 1 s | T2 |
| 5. Micro et `dsnoop` | Réussi après correction de la source son de go2rtc | T3 |
| 6. Charge de YAMNet | Réussi : 26,7 ms par tranche, 12 à 14 % du Pi au total | T4, D22 |
| 7. Image Mender et caméra | Réussi : caméra vue avec U-Boot ; client Mender absent de l'image | T9 (démarrage) |
| Hors plan : vision nocturne | Réussi : filtre IR-Cut piloté par GPIO 17 | — |

La règle d'arrêt n'a jamais été déclenchée.

*Ajouté le 2026-12-22 (lot 7)* : le livrable « nom et HTTPS » est réussi sur le Pi. Deux défauts hors lot restent ouverts : la caméra se fige quand le Pi émet en Wi-Fi 2,4 GHz (entrée 39 du backlog) et l'alerte de pleur part environ 20 s après le début du pleur au vrai micro (entrée 40). Détail : section « Lot 7 : nom et HTTPS », « Livrable ».

*Ajouté le 2026-12-25 (lot 8)* : le livrable de l'appairage est réussi sur le Pi, avec deux réserves : la limite des essais n'est pas prouvée depuis une seconde adresse, et l'alarme n'a pas été entendue avec un mode Concentration (un seul essai). La durée de l'appairage reste à observer. Détail : section « Lot 8 : appairage et sécurité (essais sur le Pi) ».

*Ajouté le 2026-12-26 (lot 9)* : les essais à la main du réseau sont faits : NetworkManager se pilote sans mot de passe depuis un service, une page s'ouvre seule sur l'iPhone et l'app marche par le Wi-Fi du babyphone. Reste à voir le passage du 5 GHz au 2,4 GHz sur une box. Détail : « Lot 9 » plus bas.

*Ajouté le 2026-12-27 (lot 9)* : le livrable est essayé en partie sur le Pi avec le code du lot. Le lieu inconnu, le redémarrage, le câble et la panne d'internet imitée marchent. Le partage d'un iPhone allumé pendant que « Marmotte » est ouvert n'est pas rejoint. Plusieurs points restent à essayer. Détail : « Lot 9 », « Livrable ».

## Tâche 1 : achats

- **Micro** : 3 INMP441, broches à souder.
- **Capteur** : 3 **SHT31-D**, achetés par erreur à la place du SHT40/41 à connecteur Qwiic. Ils restent utilisables :
  - précision de ±0,3 °C et ±2 % d'humidité, suffisante pour les plages de couleur du § 14 des specs ;
  - même adresse I²C (0x44) ;
  - pas de connecteur Qwiic : broches à souder et fils Dupont femelle-femelle de 30 à 50 cm.

  **D76 est à amender.**
- **Cartes microSD** : une de 64 Go pour le développement, plusieurs de 16 Go. Une 16 Go suffit pour l'image Mender, qui demande 8 Go.
- **Alimentation** : l'officielle du Pi 4. **Bouton poussoir** : déjà possédé.
- **Dates de livraison** : non relevées ; tout était reçu au début des tests.

## Tâche 2 : Pi de développement

- **Modèle** : `Raspberry Pi 4 Model B Rev 1.4`, 7,6 Gi de mémoire (modèle 8 Go), `aarch64`, Python 3.13.5 pour le système. La révision 1.4 n'est pas concernée par le refus des câbles USB-C « e-marqués », propre à la 1.1.
- **Caméra** : `ov5647 [2592x1944 10-bit GBRG]`, détectée sans `dtoverlay`. Modes : 640×480 à 62,5 i/s, 1296×972 à 46,3 i/s, 1920×1080 à 32,8 i/s, 2592×1944 à 15,6 i/s.
- **Alimentation** : `throttled=0x0`.

## Tâche 3 : « DNS rebinding »

- **Le nom** : domaine en `.fr` acheté chez Infomaniak, sans nom de famille (P39), avec le sous-domaine **`sentinelle`** au lieu de `bebe`. Le nom complet reste dans le gestionnaire de mots de passe de l'auteur, hors du dépôt, comme le jeton. Enregistrement A vers l'IP locale du Pi, TTL de 60 s.
- **Le test** : page affichée sur le Wi-Fi de la maison depuis deux PC, l'iPhone (Safari) et l'Android (Chrome). Les appareils passent par le DNS de la box : **la box ne bloque pas** un nom public qui pointe vers une IP privée.
- **`dig +short`** : la box comme le résolveur public 9.9.9.9 renvoient l'IP du Pi.
- **iCloud Private Relay** : non testé. L'option n'existe qu'avec iCloud+, et l'iPhone de test ne l'a pas. À tester avec un téléphone qui l'a.
- **Pas encore testés** : le Wi-Fi d'un autre lieu et les partages de connexion des deux téléphones.
  - L'auteur les fera quand l'app saura donner un Wi-Fi au Pi (lot 9).
  - Risque : si le DNS d'un opérateur mobile bloque, on ne le saura qu'après le lot 7. Le test peut se faire plus tôt en connectant le Pi au partage avec `nmcli`.
- **API d'Infomaniak**, testée avec Postman (jeton rangé dans le coffre de Postman, absent de l'export), base `https://api.infomaniak.com/2` :
  - `GET /zones/{zone}/records` liste les enregistrements ;
  - `GET /zones/{zone}/records/{id}` lit un enregistrement ;
  - `PUT /zones/{zone}/records/{id}` avec `{"ttl": 60, "target": "<IP>"}` le met à jour (réponse 200 en 2,7 s environ) ;
  - le jeton est refusé sur `/profile` (pas de droit `user_info`) : il est bien limité au DNS ;
  - pour le lot 7, retrouver l'`id` par le nom (`source` = `sentinelle`, `type` = `A`) au lieu de l'écrire en dur.

## Tâche 4 : endurance de go2rtc

- **Logiciel** : go2rtc 1.9.15 (arm64). Source `exec:rpicam-vid … --profile baseline --intra 50 …` en 1080p, 25 i/s, 3 Mb/s.
- **Affichage** : image sur Safari (iPhone) et Chrome (Android) en même temps. **Délai sous 1 s** (D45).
- **Charge sans le son** :
  - aucun `ffmpeg`, donc pas de recompression ;
  - go2rtc et rpicam-vid à 18 % d'un cœur chacun ;
  - Pi inactif à 91,7 %.
- **Endurance** : 30 min sur les téléphones (32,6 °C, `throttled=0x0`), puis **2 h** fluides sur deux PC, son compris. Le type d'écran ne change pas la charge du Pi : go2rtc transmet le H.264 sans le recompresser.
- **Profil H.264** : Safari accepte `baseline`. L'iPhone cible utilise **Brave** (D84). Sur iOS, Brave s'appuie sur le même moteur WebKit que Safari, donc le comportement devrait être le même ; à confirmer au lot 5. *Amendé le 2026-12-04 (lot 5, D84)* : pas d'essai sur Brave ; l'app installée sur l'iPhone tourne dans le moteur de Safari (installation depuis Safari), et c'est Safari que le livrable du lot 5 essaie.

## Tâche 5 : micro et `dsnoop`

- **Carte son** : câblage du plan (L/R relié à GND) avec `dtparam=i2s=on` et `dtoverlay=googlevoicehat-soundcard`. La carte de capture `sndrpigooglevoi` apparaît (carte 1). **Overlay confirmé.**
- **Partage** : avec l'`asound.conf` du plan (`dsnoop` en S32_LE, 48 kHz, 2 canaux, puis `plug`), deux lectures simultanées passent sans « device busy ».
- **Le micro n'émet que sur le canal gauche** (L/R à GND), le droit est un silence numérique. Une lecture en mono par `plug` fait la moyenne des deux canaux et perd 6 dB. Il faut lire en stéréo et garder le canal gauche, comme l'essai de la tâche 6.
- **Son du live** : la syntaxe du plan ne marchait pas, à cause de deux pièges de go2rtc (configuration corrigée plus bas) :
  1. `ffmpeg:-f alsa -i micro#audio=opus` tombe dans le gabarit « fichier » de go2rtc (`-re -i …`), et ffmpeg refuse la commande.
  2. `{input}` écrit dans la source d'un flux en fait un « gabarit » à l'adresse vide. ffmpeg n'est jamais lancé, et l'erreur n'apparaît qu'au niveau de journal `trace`. Seul indice : `/api/streams` montre un producteur `"url": ""`.

  **Solution** : déclarer un gabarit nommé `alsa` dans la section `ffmpeg:` et l'appeler par `#input=alsa`.
- **Source native `alsa:` de go2rtc : inutilisable ici.** Elle ouvre `/dev/snd/pcm…` directement, contourne donc `dsnoop` et prendrait le micro à la détection.
- **ffmpeg** est à installer (`sudo apt install ffmpeg`) : il est absent de Raspberry Pi OS Lite.
- **Serveur RTSP** : la source ffmpeg de go2rtc publie le son sur le serveur RTSP interne de go2rtc. Ce serveur doit rester actif, limité à `127.0.0.1` (§ 7.2 corrigé).

## Tâche 6 : charge de YAMNet pendant le live

**Le script** : `charge.py`, jetable et hors dépôt. Il fait tourner le modèle YAMNet « classification » au format LiteRT (SHA-256 `10c95ea3eb9a7bb4cb8bddf6feb023250381008177ac162ce169694d05c317de`) avec `ai-edge-litert` 2.4.0 sous Python 3.14 (via uv), sur 1 thread. Il lit le micro partagé en stéréo à 16 kHz, garde le canal gauche, et passe **toutes les tranches** à YAMNet, sans premier étage : c'est le pire cas.

**Les conditions** : live image et son vers deux PC ; pleurs joués par un téléphone, de 30 cm à 1,5 m du micro ; musique douce par moments. Durée : 20,6 min, soit 2 534 tranches.

| Mesure | Objectif | Résultat |
|---|---|---|
| Inférence par tranche | moyenne < 100 ms | moyenne 26,7 ms ; p95 29,1 ms ; max 35,1 ms |
| Charge du script | — | 6 % d'un cœur |
| Charge totale (`top`) | — | Pi inactif à 86,4 % : go2rtc 18,5 %, rpicam-vid 15,6 %, ffmpeg (son) 8,6 %, YAMNet 6 % d'un cœur ; 365 Mo de mémoire |
| Température | — | 46,8 °C au maximum |
| `get_throttled` | `0x0` | `0x0` |
| Score « Baby cry, infant cry » | monte pendant les pleurs | jusqu'à 0,92 |
| Live | fluide | fluide |

### Observations pour le lot 2

- **Aucune fausse alerte** : hors des pleurs (silence, parole, musique, clavier), aucune tranche n'a dépassé 0,5.
- **« Crying, sobbing »** sort souvent en tête pendant les pleurs, à côté de « Baby cry, infant cry ». **Proposition** : l'évaluer comme catégorie de pleur pendant le réglage des seuils (lot 2, tâche 8).
- **Musique de fond et distance** réduisent le nombre de tranches au-dessus de 0,5 : de 4 à 10 sur 21 par période de 10 s sans musique, une ou deux avec. Cet essai est pessimiste : un haut-parleur de téléphone est bien plus faible qu'un vrai bébé.
- **Le premier étage (P11) n'est pas nécessaire pour la charge** : YAMNet sur toutes les tranches ne coûte que 6 % d'un cœur.

### Niveau du micro

L'enregistrement `niveau.wav` contient 10 s de silence, puis de la parole à 1 m.

- **Le silence brut est à -50 dBFS**, bien au-dessus du bruit propre de l'INMP441 (vers -87 dBFS). Ce niveau vient de variations de pression très lentes, vers 1 à 2 Hz, inaudibles : 97 % de l'énergie du silence est sous 20 Hz. Le décalage continu est négligeable (-86 dBFS).
- **Après un filtre passe-haut à 60 Hz**, le silence descend à **-68 dBFS** et la parole à 1 m est à **-53 dBFS**, soit 15 dB d'écart.
- **À l'ouverture du micro**, les 2 premières secondes contiennent une forte variation lente : c'est le démarrage.
- **Conséquence pour le lot 2** : mesurer le niveau (bruit de fond, filet « hurlement ») **après un filtre passe-haut**, vers 60 à 100 Hz. Sinon, ces variations lentes cachent le vrai bruit de fond. YAMNet, lui, n'est pas gêné : il a bien classé ces moments en « Silence ».

## Tâche 7 : image Mender et caméra

- **L'image** : « Raspberry Pi OS Trixie Lite » 64 bits du 2026-10-06 pour Pi 4, pré-convertie par mender-convert 5.3.1. Flashée sur une carte de 16 Go avec Raspberry Pi Imager et le dépôt d'images de Mender (`https://docs.mender.io/releases/rpi_imager_schema.json`).
- **La caméra fonctionne avec U-Boot dans la chaîne de démarrage** : `rpicam-hello --list-cameras` liste `ov5647`, et `rpicam-still` prend une photo.
- **`lsblk`** montre la partition de démarrage, les deux partitions système (A/B) et la partition de données `/data`.
- **Le client Mender n'est pas dans l'image** : `mender-update` est introuvable et aucun paquet `mender` n'est installé.
  - La doc de Mender l'installe après coup (étape 6 de son guide Raspberry Pi), avec le paquet `mender-client4` de son dépôt APT, qui existe pour Trixie.
  - Nos choix ne changent pas. Au lot 11, notre image sera construite par mender-convert, qui sait installer le client (option `MENDER_CLIENT_INSTALL`, dont la valeur par défaut est à vérifier).
  - La version du client, le mode autonome (`mender-update install`) et le retour arrière seront vérifiés au lot 11.

## Hors plan : vision nocturne

- **Symptôme** : image bleue dans le noir. **Cause** : le filtre IR-Cut restait en position jour.
- **Caméra** Quimat (Amazon B07KG8Y8SV) : chaque carte LED infrarouge a sa photorésistance et s'allume seule dans le noir, mais **le filtre ne bascule pas tout seul**.
- **Commande du filtre** :
  - un trou métallisé non soudé, entouré d'un carré, à droite de l'objectif, entre les vis de la carte LED droite ;
  - il est à **1,8 V environ** : la logique de la caméra est en 1,8 V, il ne faut jamais y mettre 3,3 V ;
  - ligne au niveau bas = nuit (filtre retiré) ; ligne relâchée = jour.
- **Câblage** : trou, résistance de 1 kΩ, puis broche 11 du Pi (**GPIO 17**), en « drain ouvert » :
  - nuit : `pinctrl set 17 op dl` ; jour : `pinctrl set 17 ip pn` ; **jamais `op dh`**, qui enverrait 3,3 V ;
  - `gpio=17=ip,pn` dans `/boot/firmware/config.txt` fait démarrer en mode jour. Sans cette ligne, le tirage vers le bas de GPIO 17 par défaut lutte contre la remontée de la caméra, et le filtre peut rester à mi-course.
- **Essais** : 10 bascules sans position intermédiaire. `--saturation 0` dans `rpicam-vid` donne une image en noir et blanc.
- **Pour le lot 5** :
  - décider jour/nuit par logiciel (luminosité estimée ou gain dans les métadonnées de libcamera, avec hystérésis) ;
  - forçage manuel dans l'app ;
  - noir et blanc la nuit. Le changement de saturation demande sans doute de relancer `rpicam-vid` : à étudier.
- **Pour le lot 14** (boîtier) : un fil de plus entre la caméra et le Pi.

## Écarts par rapport aux documents

- Capteur SHT31-D au lieu du SHT40/41 : D76, § 5 et § 14 des specs, lot 10.
- Sous-domaine `sentinelle` au lieu de `bebe` ; flux go2rtc nommé `sentinelle` pendant les essais.
- Cartes de 64 Go (développement) et 16 Go (essai Mender) au lieu de deux cartes de 32 Go.
- Commande du filtre IR-Cut par GPIO 17 (§ 5).
- Son du live par ffmpeg seulement, avec le serveur RTSP interne actif sur `127.0.0.1` (§ 7.1 et 7.2).
- Micro lu en stéréo, canal gauche ; niveau mesuré après un filtre passe-haut (§ 7.3 et 8.1, lot 2).

Mis à jour dans `docs/technique/choix-techniques-et-architecture.md` : § 5, 7.1, 7.2, 7.3, 8.1, 14, 15 et 20.1.

## Impacts sur les lots suivants

- **Lot 2** (détection) :
  - `AlsaSource` doit lire en stéréo et garder le canal gauche, au lieu de demander du mono à `plug` (-6 dB) ;
  - `rms_dbfs` doit être calculé après un filtre passe-haut ;
  - « Crying, sobbing » est à évaluer au réglage des seuils.
- **Lot 5** (live) :
  - gabarit `alsa` et serveur RTSP en `127.0.0.1` ;
  - à essayer : remplacer `#raw=-ac 1`, qui fait aussi la moyenne avec le canal muet (-6 dB), par `#raw=-af pan=mono|c0=c0`, qui ne garde que le canal gauche. Autre piste, au niveau d'ALSA : un module `route` qui ne garde que le gauche pour tous les lecteurs ;
  - logique jour/nuit et noir et blanc ;
  - vérification sur Brave (iPhone).
  - *Amendé le 2026-12-04 (lot 5)* : fait ou tranché. Source son `#raw=-af pan=mono|c0=c0` retenue (canal gauche seul), gabarit `alsa` et serveur RTSP en `127.0.0.1` ; jour/nuit **à la main** avec un seul interrupteur (D109) et noir et blanc **fait par l'app** (D110), sans relance de `rpicam-vid` ; Brave : pas d'essai (D84). Voir `docs/features/live.md`.
- **Lot 6** (app) : quand le relais répond `video: false`, ne brancher que la piste son (Safari, section « Lot 5 : live ») ; une nouvelle tentative est une `RTCPeerConnection` neuve, jamais la même offre postée deux fois.
- **Lot 7** (nom et HTTPS) :
  - sous-domaine `sentinelle` ; enregistrement retrouvé par son nom ;
  - le certificat Let's Encrypt du lot 3 a été obtenu à la main (`certbot`, défi DNS-01 par le plugin d'Infomaniak) : le renouvellement automatique reste à écrire.
  - *Ajouté le 2026-12-22 (lot 7)* : fait (section « Lot 7 : nom et HTTPS », « Livrable »).
- **Détection** (*ajouté le 2026-12-22, lot 7*) : le délai de l'alerte au vrai micro (environ 20 s, D24 en demande 8) est à expliquer et à corriger (entrée 40 du backlog).
- **Lot 9** (réseau) et **lot 14** (boîtier) (*ajouté le 2026-12-22, lot 7*) : le Wi-Fi du Pi en 2,4 GHz fige la caméra ; le choix du Wi-Fi et la place de l'antenne et de la nappe en dépendent (entrée 39 du backlog).
- **Lot 8** (appairage) : F-37 n'est pas garanti avec Apple (section « Lot 3 : notifications (essai sur l'iPhone) ») ; P45, prévenir quand un téléphone destinataire ne s'est pas manifesté depuis longtemps, en s'appuyant sur le renvoi de l'abonnement à chaque ouverture de l'app.
- **Lot 10** (capteur) : SHT31-D.
- **Lot 11** (système et mises à jour) : client Mender à installer dans notre image ; la configuration retenue ci-dessous est à reprendre dans le script de préparation. *Ajouté le 2026-12-22 (lot 7)* : le web, la détection et les notifications sont à lancer par systemd (lancés dans des sessions SSH, ils meurent avec elles). *Ajouté le 2026-12-07 (lot 5)* : la trace `CancelledError` du flux SSE à l'arrêt du web.
- **Lot 14** (boîtier) : fil de commande du filtre IR-Cut.

## Reste à tester (non bloquant)

| Test | Quand |
|---|---|
| Nom du babyphone sur le Wi-Fi d'un autre lieu et sur les partages de connexion des deux téléphones | Par l'auteur, quand l'app saura donner un Wi-Fi au Pi (lot 9). *Amendé le 2026-12-21 (lot 7)* : le partage de l'iPhone a été essayé, avec un Mac invité (section « Lot 7 : nom et HTTPS »). Restent le partage de l'autre téléphone (Android) et un autre lieu |
| Live sur Brave (iPhone) | **Clos** : pas d'essai sur Brave, l'app installée tourne dans le moteur de Safari (D84, décision de l'auteur du 2026-12-02, mention du 2026-12-04) ; le live s'essaie sur Safari (`docs/runbooks/tester-le-live-sur-le-pi.md`) |
| iCloud Private Relay | Avec un téléphone qui a iCloud+ |
| Client Mender, mode autonome, retour arrière | Lot 11 |
| Autres lignes du § 20.1 (portail captif, PWA sur iPhone, partage de connexion de l'iPhone retrouvé, batterie) | Dans leurs lots |
| Détection avec un vrai bébé, dont un pleur mêlé à une musique ou une berceuse (section « Essai du micro avec des pleurs ») | Par l'auteur, en conditions réelles |
| Live sur un Android (Chrome) ; niveau du son du live face au lot 0 (section « Lot 5 : live ») | Au lot 6, avec l'app. *Amendé le 2026-12-08 (conception du lot 6)* : l'essai sur un vrai Android passe au dernier lot, avec l'essai final (recette, lot 13), faute d'Android sous la main ; Chrome sur le PC tient lieu du chemin de Google. Le niveau du son se mesure à la livraison du lot 6, avec `volumedetect` (`docs/runbooks/tester-l-app.md`, étape 10) |
| `rpicam-vid` figé : repart-il seul quand le web remet le préchargement au bout de 30 s ? | Lot 10 (entrée 23 du backlog). *Amendé le 2026-12-21 (lot 7)* : vu sur le partage de connexion, sans spectateur, le web remet le préchargement 36 s après le gel et `rpicam-vid` repart 30 s plus tard ; avec des lives ouverts, la vidéo est restée figée environ 7 min (une observation chaque fois, section « Lot 7 : nom et HTTPS »). À confirmer par un essai voulu |
| Livrable du lot 6, étapes reportées : iPad Pro (côte à côte, écran allumé, zoom), coupures et alarme (bouton silencieux compris), niveau du son du live, reprise du premier lancement après `789ef63` (section « Lot 6 : app ») | Par l'auteur, avec le runbook `docs/runbooks/tester-l-app.md` (partie B, étapes 2, 5, 7, 9 et 10). *Amendé le 2026-12-25* : bouton silencieux essayé, voir « Lot 8 » |
| Essais du lot 7 restants : adresse `172.20.10.x` du Pi dans la réponse du relais (déduite à la tâche 11, réponse à relire) ; socket UDP 8555 de go2rtc au démarrage du Pi avec l'unité de la branche ; `hlim` du live d'un invité sur le partage (point 2 bis c) ; heure sur le partage ; installation et notifications d'un nouvel appareil pendant une rafale (section « Lot 7 : nom et HTTPS », « Livrable ») | À la prochaine occasion sur le Pi. *Amendé le 2026-12-22 (lot 7)* : au démarrage, relevé le matin, la réponse de go2rtc portait l'UDP 8555 (un seul démarrage, « Livrable ») ; la tenue du live en TCP sur IPv6 avec une caméra stable et le changement d'adresse réel, live ouvert, sont faits |
| Caméra figée quand le Pi émet en Wi-Fi 2,4 GHz ; délai de l'alerte de pleur au vrai micro | Entrées 39 et 40 du backlog |

## Configuration retenue

Ajouts à `/boot/firmware/config.txt` :

```
dtparam=i2s=on
dtoverlay=googlevoicehat-soundcard
gpio=17=ip,pn
```

`/etc/asound.conf`, tel que testé (`<carte>` = 1 sur le Pi de développement) :

```
pcm.micro_hw {
    type dsnoop
    ipc_key 4242
    slave { pcm "hw:<carte>,0"; format S32_LE; rate 48000; channels 2; }
}
pcm.micro {
    type plug
    slave.pcm "micro_hw"
}
```

Au lot 11, désigner la carte par son nom (`hw:CARD=sndrpigooglevoi,DEV=0`), pour ne pas dépendre de l'ordre de détection des cartes son.

`go2rtc.yaml` de l'essai :

```yaml
log:
  exec: debug

ffmpeg:
  alsa: "-f alsa -i {input}"

streams:
  sentinelle:
    - "exec:rpicam-vid -t 0 -n --inline --codec h264 --width 1920 --height 1080 --framerate 25 --bitrate 3000000 --profile baseline --intra 50 -o -"
    - "ffmpeg:micro#input=alsa#audio=opus#raw=-ac 1"
```

Commandes du filtre IR-Cut : `pinctrl set 17 op dl` (nuit) et `pinctrl set 17 ip pn` (jour).

## Banc de détection (lot 2)

Mesuré le 25 novembre 2026 sur le PC avec le banc `backend/bench/` (`uv run python -m marmotte.detection.bench run`, dans `backend/`), d'après la tâche 8 du plan `docs/plans/2026-11-19-lot-2-detection.md`. Les 127 sons viennent de Freesound, sous licence CC0 ou CC BY, et l'auteur les a vérifiés à l'écoute (crédits : `backend/bench/CREDITS.md`).

**Le banc** : 33 pleurs (dont 32 pleurs longs de plus de 8 s), 10 gémissements, 10 babillages, 10 rires, 8 cris, et 56 bruits de fond (75 min : pièce calme, conversation, fête, télévision, musique, cuisine, toux, animaux, bruits de la maison). Chaque son de bébé est rejoué entre 15 s de pièce calme (le bruit de fond a fini sa mise en route de 10 s) et 5 s de fin. Les bruits de fond s'enchaînent dans un ordre tiré au sort, à ±6 dB, jusqu'à **6 h**. Deux tirages indépendants (graine fixe 42) : ajouter un son de bébé ne change ni l'ordre ni le gain des bruits de fond.

**Un pleur long est signalé** si une alerte part dans les 8 s qui suivent son début. Les sons de bébé sont rejoués sans pause anti-rafale : une alerte plus tôt, sur le début du pleur, ne peut pas cacher un pleur long que la chaîne ne détecte pas. Les bruits de fond sont rejoués avec la pause, comme en vrai.

**Pourquoi 6 h** : sur 2 h, les bruits de fond ne passent qu'environ 1,6 fois, et le résultat dépend du tirage. Le même réglage donnait de 0 à 2 fausses alertes par 2 h selon la graine (6 graines : 1,99 ; 2,0 ; 0 ; 1,0 ; 0,99 ; 1,0). Sur 6 h, chaque bruit de fond passe environ 5 fois.

### Réglage retenu

| Réglage | Plan | Retenu |
|---|---|---|
| Catégories « pleur » | « Baby cry, infant cry » | + « Crying, sobbing » |
| Seuil (`THRESHOLDS`) | faible 0,5, moyenne 0,3, forte 0,15 | faible 0,7, **moyenne 0,5**, forte 0,3 |
| Fenêtre glissante | 2 tranches sur 4 | **3 tranches sur 6** |
| Premier étage (`gate_margin_db`) | 6 dB (3 dB dès la tâche 5, cf. registre du lot) | 3 dB |
| Pause anti-rafale | 60 s | 60 s |
| Filet « hurlement » | niveau 25 dB au-dessus du bruit de fond pendant 1 s, ou « Screaming » ≥ 0,5 | **« Screaming » ≥ 0,5 seulement**, avec sa propre pause de 60 s ; son alerte relance aussi la pause des pleurs |

### Rapport final

| Mesure | Objectif (D81) | Résultat |
|---|---|---|
| Pleurs longs manqués | 0 | **0 sur 32** ; alerte 2,1 s après le début en médiane, 7,8 s au plus |
| Fausses alertes | au plus 1 par 2 h | **4 en 6 h, soit 1,33 par 2 h : objectif pas encore tenu** (toutes dues à la porte qui grince) |
| Sons signalés (au moins une alerte) | — | pleurs 97 %, gémissements 70 %, rires 70 %, cris 62 %, babillages 60 % |

**Le garde-fou de la CI** (P67, décision de l'auteur) : la fusion est refusée si un pleur long est manqué, ou si les fausses alertes dépassent le niveau mesuré à ce réglage (4 en 6 h, `MAX_FALSE_ALERTS_PER_2H` dans `backend/marmotte/detection/bench/runner.py`). L'objectif D81 reste affiché dans le rapport du banc (« NOT met ») ; la piste pour l'atteindre est EfficientAT, derrière la même interface `Classifier` (D62).

*Amendé le 2026-11-26 (décision de l'auteur)* : D81 vise désormais au plus deux fausses alertes par 2 h. La porte qui grince est acceptée : elle peut signaler que quelqu'un entre dans la pièce. Ce réglage tient l'objectif (« met ») ; le garde-fou de la CI ne change pas. EfficientAT devient une piste pour une V2 (`docs/pistes/efficientat.md`).

**Premier passage, avec les réglages du plan** (2 h de fonds) : 1 pleur long manqué, 161 fausses alertes en 2 h, dont 157 du filet « hurlement » déclenché par le niveau.

### Sensibilités

Le banc mesure la sensibilité moyenne. Les seuils faible et forte l'encadrent, mais **aucun des deux ne tient le garde-fou** :

| Sensibilité | Pleurs longs manqués | Fausses alertes par 2 h | Gémissements, babillages, rires signalés |
|---|---|---|---|
| faible (0,7) | 4 sur 32 | 1,0 | 50 %, 40 %, 20 % |
| moyenne (0,5) | 0 | 1,33 | 70 %, 60 %, 70 % |
| forte (0,3) | 0 | 2,66 (porte, chat) | 90 %, 70 %, 90 % |

La sensibilité n'est pas encore réglable dans l'app ; avant de l'ouvrir, il faudra revoir ce qu'elle change (par exemple, ne jamais monter le seuil des pleurs).

**Réglage du 2026-11-26** (décision de l'auteur, issue #21) : la sensibilité ne monte jamais le seuil des pleurs. Faible et moyenne le gardent à 0,5, forte le baisse ; les gémissements, babillages et rires suivent la sensibilité (0,7, 0,5, 0,3). Mesures sur le même banc (6 h de fonds) :

| Sensibilité (seuil des pleurs / des autres sons) | Pleurs longs manqués | Fausses alertes par 2 h | Pleurs, gémissements, babillages, rires signalés |
|---|---|---|---|
| faible (0,5 / 0,7) | 0 sur 32 | 1,33 | 97 %, 60 %, 40 %, 30 % |
| moyenne (0,5 / 0,5) | 0 | 1,33 | 97 %, 70 %, 60 %, 70 % |
| forte, pleurs à 0,45 (/ 0,3) | 0 | 1,33 | 97 %, 70 %, 70 %, 90 % |
| **forte, pleurs à 0,4 (/ 0,3), retenu** | 0 | 1,33 | 100 %, 80 %, 70 %, 90 % |
| forte, pleurs à 0,35 (/ 0,3) | 0 | 1,33 | 100 %, 80 %, 70 %, 90 % |
| forte, pleurs à 0,3 (/ 0,3) | 0 | 2,66 (porte, chat) | 100 %, 90 %, 70 %, 90 % |

Les 4 fausses alertes de chaque ligne viennent de la porte qui grince ; le chat n'alerte qu'avec un seuil des pleurs à 0,3. Forte retient 0,4 : tous les pleurs du banc sont signalés, sans fausse alerte de plus, loin du chat. La CI vérifie que faible et forte ne manquent aucun pleur long.

### Autres réglages essayés

Sur 6 tirages de 2 h, aucun réglage ne tient à la fois « 0 pleur long manqué » et « au plus 1 fausse alerte par 2 h » :

| Seuil moyen, fenêtre | Pleurs longs manqués | Fausses alertes par 2 h (6 tirages) |
|---|---|---|
| 0,5, 3 sur 6 (retenu) | 0 | de 0 à 2, moyenne 1,16 |
| 0,4, 3 sur 6 | 0 | de 1 à 3, moyenne 1,66 |
| 0,4, 4 sur 7 ou 8 ; 0,5, 4 sur 8 | 1 ou 2 (`cry-346663`…) | 0 partout |
| 0,4 ou 0,5, 4 sur 6, ou 5 et 6 sur 8 à 10 | 2 à 5 | 0 partout |
| 0,3, 4 sur 6 à 8 | 1 (`cry-346663`) | 0 à 2 (chat) |
| 0,2, 4 sur 6 | 0 | 0 à 3 (porte, chat) |

Exiger 4 tranches positives fait disparaître la porte, mais fait manquer un vrai pleur ; le pleur manqué est l'erreur la plus grave (D23).

### Écarts et limites

- **Filet « hurlement » sur le niveau, retiré** (décision de l'auteur ; spec amendée, § 8.1 point 5 et F-20). Le bruit de fond monte lentement (0,1 dB/s), pour qu'un long pleur ne s'y fonde pas. Du coup, toute toux, casserole ou début de musique au-dessus d'un fond calme déclenchait le filet. Fausses alertes par 2 h, selon le réglage : 157 (25 dB pendant 1 s), 45 (35 dB pendant 1 s, avec sa propre pause), 31 (45 dB pendant 3 s, avec sa propre pause). Sans lui, 2 cris du banc ne passent plus par le filet : un bébé de 4 mois que YAMNet prend pour un chien, un enfant excité qui court.
- **Le filet sonnait à chaque respiration** : pendant un pleur de 100 s, il se réarmait entre deux souffles et passait outre la pause anti-rafale, soit 13 notifications. Il a désormais sa propre pause, et son alerte relance celle des pleurs : un pleur continu ne donne qu'une notification par pause (F-21).
- **La porte qui grince** (`background-household-346267`) donne toutes les fausses alertes : YAMNet la note 0,96 « Baby cry, infant cry » et 0,98 « Crying, sobbing ». Elle alerte à la plupart de ses passages, selon le gain tiré.
- **Gémissements et babillages** sont moins souvent signalés qu'avec le réglage du plan (90 % et 100 %) : c'est le prix des fausses alertes. Ils ne font pas partie des objectifs bloquants. Un pleur court (`cry-393769`, 6 s) ne donne aucune alerte.
- **Un son continu peu au-dessus du bruit de fond** finit par s'y fondre : le bruit de fond monte de 0,1 dB/s, et le modèle cesse de tourner quand l'écart passe sous 3 dB. Un pleur continu 6 dB au-dessus d'une musique n'est plus analysé après environ 30 s (une seule alerte sur 2 min). Les vrais pleurs ont des respirations qui font redescendre le bruit de fond ; à vérifier avec les enregistrements du bébé.
- **Le délai** de 7,8 s au plus tient dans le budget de 8 s, avec peu de marge.
- **Mesuré sur PC (x86)** : le job `detection` de la CI rejoue le banc aussi sur ARM, comme le Pi ; son premier passage dira si les résultats y sont les mêmes.
- **Les niveaux du banc ne sont pas ceux d'une vraie chambre** : chaque enregistrement a son propre gain. À reprendre avec les enregistrements du bébé, gardés en local (`python -m marmotte.detection.bench run --local`).

## Essai du micro avec des pleurs (lot 2)

Fait le 26 novembre 2026 sur le Pi de dev : le service de détection écoute le micro partagé (`uv run python -m marmotte.detection --alsa micro`, dans `backend/`) pendant que l'auteur joue des sons au téléphone. Les alertes et les lignes de stats (toutes les 10 s) sont relevées ; aucun son n'est enregistré.

| Écoute | Son joué | Niveau (bruit de fond) | Alerte |
|---|---|---|---|
| 1 (5 min), moyenne | pleur net, à environ 50 cm | −61 à −50 dBFS (−63 dBFS) | pleur, 35 s après le début de l'écoute |
| | coup sur le bureau | −31 dBFS | aucune |
| | deuxième pleur | −52 à −45 dBFS | pleur, 68 s après la première alerte |
| | pleur moins fort, à environ 1,5 m, avec une musique douce | −45 à −43 dBFS | aucune, mais la pause anti-rafale en couvrait l'essentiel |
| 2 (2 min), moyenne | le même pleur moins fort avec la musique, seul, environ 30 s | environ −51 dBFS (−61 dBFS) | **aucune** |
| 3 (2 min), forte | le même son, environ 50 s | −60 à −50 dBFS (−67 à −64 dBFS) | **aucune** |

- **Le micro fonctionne** : lecture continue, « mic silent: False » tout du long, arrêt propre sur Ctrl+C. Le test du vrai micro (`uv run pytest marmotte/detection/tests/test_audio.py -m hardware`) passe aussi.
- **Le délai n'est pas mesuré** : l'heure de début de chaque son n'a pas été notée.
- **Un pleur faible mêlé à une musique douce passe**, en sensibilité moyenne comme forte. Le son reste environ 10 dB au-dessus du bruit de fond : le modèle tournait sans doute, c'est la reconnaissance qui ne suit pas. C'est le constat de la tâche 6 : avec de la musique, une ou deux tranches seulement dépassent 0,5 par période de 10 s, alors que la fenêtre en demande 3 sur 6. Les scores tranche par tranche n'ont pas été relevés, et le banc ne contient aucun pleur mêlé à une musique.
- **Décision de l'auteur** : limite acceptée pour la V1, car un haut-parleur de téléphone est bien plus faible qu'un vrai bébé. À revoir avec des essais en conditions réelles ; si YAMNet ne suffit pas, la piste est EfficientAT (`docs/pistes/efficientat.md`).
- **Pour le prochain essai** : laisser au moins 60 s entre une alerte et le son suivant. Pendant la pause anti-rafale, aucune autre alerte de pleur ne part (F-21) : elle masque un son qui commence trop tôt.

## Lot 3 : notifications (essai sur l'iPhone)

Fait le 30 novembre 2026, d'après la tâche 12 du plan `docs/plans/2026-11-26-lot-3-notifications.md` et le runbook `docs/runbooks/tester-les-notifications-sur-iphone.md`. Matériel : le Pi 4 de dev, un iPhone sous iOS 27 avec l'app ajoutée à l'écran d'accueil depuis Safari, et Google Chrome sur le PC. Le nom est celui du lot 0 (`sentinelle.<domaine>.fr`), avec un certificat Let's Encrypt obtenu à la main sur le Pi.

**Mise en place** : le nom pointe vers le Pi, l'heure est synchronisée, certbot et son plugin sont installés, le certificat est reçu (essai `--dry-run`, puis pour de bon), `just deploy` applique les migrations `phones` et `notifications`, uvicorn sert en HTTPS sur le port 8443 (`/api/health` répond depuis le PC), le service démarre (`Notifications service 0.1.0 started: 4 push threads, a pause of 250 ms after each round`), la clé VAPID est créée, et les deux téléphones s'abonnent.

| Scénario | Résultat | Durées |
|---|---|---|
| 1. Test | Arrivé sur l'iPhone et sur Chrome ; toucher la notification sur l'iPhone ouvre la page de test (`navigate` marche sur iOS 27 avec le format déclaratif). Apple répond 201, sans `BadJwtToken` | Google 153 à 158 ms, Apple 388 ms (2 envois) |
| 2. Pleur, service lancé | « Bébé pleure » arrivé sur les deux ; le téléphone sonne environ 2 s après l'envoi, selon l'auteur ; `urgency=high`, `ttl=600`, `claimant=service`, 201 | Apple 124 ms, Google 130 ms |
| 3. Service arrêté | Alerte arrivée sur les deux par le filet (`claimant=detection`, 201), environ 2,4 s après la dernière ligne de stats de la détection (2 s de filet, 0,5 s de tour) ; les deux envois partent en parallèle ; la détection finit par `Queue sink closed` puis `Detection stopped` | Google 146 ms, Apple 396 ms |
| 4. Service figé (`kill -STOP`) | Identique au 3 (`claimant=detection`) ; au `kill -CONT`, le service reprend sans rien renvoyer : **aucun doublon** sur l'iPhone | comme au 3 |
| 5. App retirée de l'iPhone | Apple répond **201** aux trois tests envoyés depuis Chrome sur environ 3 min, jamais 410 : l'abonnement reste valide, Chrome n'est pas prévenu | Apple 503, 506 et 161 ms |
| 6. Priorité | 6 lignes `kind=cry` avec `urgency=high`, 0 sans (F-24 vérifié) ; `kind=test` en `urgency=normal` | — |

- **Durées d'un envoi** : de 124 à 506 ms chez Apple, de 60 à 164 ms chez Google. Environ 2 s entre l'envoi et la sonnerie, d'après l'auteur ; le filet part environ 2,4 s après la décision de la détection.
- **Apple accepte l'identité VAPID** : 201 partout, aucun 403 `BadJwtToken`. La piste de garder l'en-tête VAPID une heure par push service n'est pas nécessaire.
- **`navigate` marche sur iOS 27** avec le format déclaratif : toucher la notification de test ouvre la page de test.
- **Pas de doublon** quand le service figé se réveille : les envois du filet sont déjà `sent`, il ne renvoie rien.
- **F-24 vérifié** : toutes les alertes partent en `Urgency: high`, les tests en `normal`.
- **F-37 n'est pas garanti avec Apple** (scénario 5) : pour une app retirée de l'écran d'accueil, Apple continue de répondre 201 et ne donne jamais le 410 qui marque l'abonnement invalide. C'est un comportement connu de WebKit (bug 249766). Le remède est prévu au lot 8 (P45) : prévenir quand un téléphone destinataire ne s'est pas manifesté depuis longtemps ; l'app renvoie son abonnement à chaque ouverture, ce qui donne la date de la dernière manifestation. Avec Google (Chrome), le 410 reste attendu : non essayé ici.
- **Non vérifié** : le chemin de Google sur un vrai Android (Chrome sur le PC à la place), la reprise à 10 s d'un envoi figé en cours (tests automatiques seulement), le chemin non déclaratif d'iOS 16.4 à 18.3 (l'iPhone de l'essai est en iOS 27).

## Lot 4 : service web socle (parcours du livrable en simulation)

Fait le 2 décembre 2026 par l'auteur, sur le PC, d'après la tâche 14 du plan `docs/plans/2026-11-30-lot-4-web-socle.md` et le « Parcours du livrable » de `docs/features/modes-et-etat.md`. Mise en place : `MARMOTTE_SIMULATION=true` dans `backend/.env`, `migrate`, trois sons d'essai, deux téléphones factices (leurs envois sont refusés avant toute requête, clés fausses : une ligne ERROR par envoi dans le service des notifications, ce qui suffit à vérifier ce qui part, à qui et quand). Quatre terminaux : `just web`, le service des notifications, la détection (`--wav … --loop --realtime`) et `curl -N` sur `/api/state/events`.

| Pas | Résultat |
|---|---|
| 1. Démarrage et caméra en panne | `simulate reboot` : `starting` (micro `unknown` environ 2,5 s, Sieste grisée `mic_not_ok` pendant ce temps), un état toutes les 15 s avec `startup_remaining_s` qui descend, `setup` à la limite des 2 min, caméra toujours `failed` ; panne acceptée (`failure_accepted` vrai), puis remise à faux quand la caméra revient |
| 2. Test du micro | Réussi sur `bruit.wav` ; juste après le redémarrage de la détection, **503 `detection_starting`** ; 30 s plus tard sur `calme.wav` : `failed`, micro `test_failed`, Sieste refusée (409 `mic_not_ok`) ; de nouveau réussi sur `bruit.wav` |
| 3. Sieste | Compte à rebours de 10 s : « Sieste lancée » à 15:23:48,2, première alerte de pleur à 15:23:58,4 (0,25 s après la fin), aucune avant ; la suivante 71 s plus tard (pause anti-rafale de 60 s) |
| 4. Surveillance et « Terminer » | « Surveillance silencieuse », plus aucune alerte malgré le pleur, « Surveillance terminée », second « Terminer » : 409 `not_in_service` |
| 5. Redémarrage simulé | En Sieste : `starting`, puis `countdown` de 30 s (le réglage, la Sieste avait été lancée avec 10 s) et **un seul** « Babyphone redémarré » ; en Surveillance : `silent` tout de suite et **un seul** « Babyphone démarré en Surveillance », parti dès le micro `ok`, aucune alerte |
| 6. Panne du micro | Silence parfait : « Micro en panne » en `urgency=high`, une seule fois ; retour du son : « Micro rétabli » 5 s après le micro `ok` |
| 7. Web arrêté en Sieste | Arrêt du web en quelques secondes avec le flux ouvert ; **une alerte de pleur est partie pendant l'arrêt** (la détection calcule le mode seule) ; au retour du web, `sieste` sans nouveau compte à rebours ni notification |
| 8. Destinataires | Retrait du téléphone 2 : « Alertes coupées » à lui seul, le second retrait n'envoie rien (entrée 14 du backlog) ; retrait du dernier destinataire : 409 `last_recipient` ; « Je prends les alertes » : « Alertes activées » au téléphone 2, « Alertes coupées » au téléphone 1 |

- **Une panne du web ne coupe pas les alertes** (pas 7), et son retour ne rejoue ni compte à rebours ni notification : les deux anti-objectifs principaux du lot sont vérifiés en vrai, au-delà des tests automatiques.
- **Aucun doublon** dans tout le parcours : une notification par événement et par téléphone.
- **Piège rencontré** : au premier lancement, `camera.status` valait `unknown` (sonde hors simulation) : la ligne `MARMOTTE_SIMULATION=true` n'était pas lue par les services lancés avant de la mettre. Ils lisent `.env` à leur démarrage seulement (`--reload` surveille le code, pas `.env`).
- **Non vérifié** : la réception sur un vrai téléphone (téléphones factices ici ; chemin d'envoi vérifié au lot 3), l'essai sur le Pi avec le vrai micro (débrancher et rebrancher le micro en Sieste, test avec un bruit et seuil de 12 dB), reporté.

## Lot 5 : live (essai sur le Pi)

Fait par l'auteur les 4 et 7 décembre 2026, d'après la tâche 10 du plan `docs/plans/2026-12-02-lot-5-live.md` et le runbook `docs/runbooks/tester-le-live-sur-le-pi.md`. Matériel : le Pi 4 de dev (caméra `ov5647` avec son filtre IR-Cut sur GPIO 17, micro INMP441), un iPhone avec Safari, et Google Chrome sur un MacBook à la place d'un Android. La page d'essai `/live-test/` est servie en HTTPS sur le port 8443, avec le certificat du lot 3. Avant cela, le 4 décembre sur le PC (Firefox, fausse caméra) : ouverture du live, Jour / Nuit, réouverture en caméra à la demande en 0,32 s, nouvelle tentative du client, son seul pendant plus d'une minute.

| Étape | Résultat |
|---|---|
| Préparation du Pi (4 et 7 déc.) | `just prepare-pi` : premier passage complet sans redémarrage (les lignes de `config.txt` y étaient depuis le lot 0), second passage sans changement. go2rtc actif, ports 1984 et 8554 sur `127.0.0.1`, 8555 en TCP et UDP, `/api/config` en 404. La détection lit le micro pendant que go2rtc tourne. Les trois tests `hardware` passent, une fois le test de `pinctrl` corrigé (format réel, voir plus bas) |
| Ouverture (étape 8) | Image et son sur les deux appareils en même temps ; première image 0,45 s après le toucher sur Safari, 2,12 s sur Chrome |
| Délai (étape 9) | **0,34 s**, son compris et synchronisé : sur une image filmée, l'horloge du PC affiche 11:56:02,25 et le live 11:56:01,91. F-28 demande moins de 1 s |
| Son (étape 10) | Clair. Niveau non mesuré (`volumedetect` non lancé) : le gain de 6 dB sur le lot 0 n'est pas chiffré |
| Jour / Nuit (étape 11) | « Nuit » met le filtre (`pinctrl get 17` : `op -- pn \| lo`) et passe les deux écrans en noir et blanc aussitôt, sans couper le live ; « Jour » remet le filtre (`ip    pn \| hi`) et la couleur |
| Caméra à la demande (étape 12) | Veille, ouverture, extinction au départ du dernier appareil et réouvertures rapides conformes. Après un « Essai 2 » suivi d'une fermeture, **jamais `failed`** : la première tentative abandonnée ne compte pas comme spectateur (correction `5c49f9c`). Délais d'ouverture et d'extinction non relevés |
| go2rtc arrêté (13.1) | Conforme, sans écart signalé |
| Piste coincée (13.2) | `kill -STOP` sur `rpicam-vid` : l'image se fige, le son continue, la caméra passe `failed`. « Rouvrir » : « nouvel essai… », puis « Caméra indisponible, son seul ». **Défaut sur Safari** : pas de son, alors que Chrome le jouait. Corrigé (`1807bfd`) : le nouvel essai sur Safari donne le son |
| Ports et internet (14) | Depuis le PC : 8555 et 8443 ouverts, 1984 et 8554 fermés. Capture STUN (`udp port 3478 or udp port 19302`) pendant le live : 0 paquet |
| Première image (15) | Environ 2 s pour 3 ou 4 ouvertures sur une dizaine, moins pour les autres. Jugé acceptable : `--intra 50` est gardé |
| Pi démarré caméra débranchée (16) | Conforme à l'attendu selon l'auteur, durées non relevées : démarrage, caméra `unknown` puis `failed`, mise en place au bout de 2 minutes avec la caméra `failed`. Le live s'ouvre avec « nouvel essai… », puis « Caméra indisponible, son seul », avec le son |

- **Le délai est sous la seconde** : 0,34 s sur le Pi, F-28 vérifié.
- **Safari ne joue pas le son d'un flux dont la piste vidéo existe mais ne reçoit aucune image.** C'est le cas de la piste coincée : go2rtc répond `a=sendonly` et n'envoie aucune image. Les compteurs de go2rtc montraient pourtant le son parti vers Safari (les octets audio du consommateur connecté montaient). Quand la réponse dit `video: false`, la page ne branche plus que la piste son. L'app du lot 6 doit faire de même (`docs/features/live.md`). Une caméra absente (`a=inactive`) ne pose pas ce problème.
- **La première tentative abandonnée** est bien listée par go2rtc sans `remote_addr` (relevé sur le Pi) : elle ne compte pas comme spectateur.
- **Sans STUN, la connexion s'établit** : les consommateurs relevés étaient connectés par un candidat `prflx`, ou par le nom mDNS du navigateur (`….local`, candidat `host`).
- **`pinctrl get 17` sur le Pi** : la colonne de commande affiche `--`, pas `dl`. Nuit : `17: op -- pn | lo // GPIO17 = output` ; jour : `17: ip    pn | hi // GPIO17 = input`. Le test `hardware` lit désormais la fonction, le tirage et le niveau.
- **Le web arrêté avec des pages ouvertes** : passé les 3 s de `--timeout-graceful-shutdown`, Uvicorn annule le flux SSE et écrit une trace `CancelledError` (« Exception in ASGI application »). C'est sans conséquence ; à régler avec les services systemd (lot 11). Le live continue après l'arrêt du web : go2rtc sert les téléphones directement, le web ne fait que négocier l'ouverture.
- **Non vérifié** :
  - un vrai Android (essai fait avec Chrome sur un MacBook) ;
  - le niveau du son ;
  - `ss` et la capture des adresses publiques de l'étape 14 (seule la capture STUN a été faite) ;
  - les délais de la caméra à la demande sur le Pi ;
  - un `rpicam-vid` figé plus de 30 s repart-il seul quand le web remet le préchargement ? Au premier essai, un second « Rouvrir » a ramené l'image et `rpicam-vid`, mais on ne sait pas si un `kill -CONT` avait été lancé avant. *Amendé le 2026-12-21 (lot 7)* : voir la ligne correspondante de « Reste à tester ».

## Lot 6 : app (livrable sur les appareils)

Fait par l'auteur le 12 décembre 2026, d'après la tâche 18 du plan `docs/plans/2026-12-08-lot-6-app-socle.md` et la partie B du runbook `docs/runbooks/tester-l-app.md`. Matériel : le Pi 4 de dev (caméra et micro du lot 5), l'app servie en HTTPS sur le port 8443 avec le certificat du lot 3, un iPhone en iOS 27 (app installée depuis Safari), Brave sur le PC (l'option « Utiliser les services Google pour la messagerie Push » activée) à la place de Google Chrome. Avant, sur le PC, les essais à la main des tâches 6, 10, 12 et 14 (simulation, `just go2rtc`, Brave et Firefox) étaient conformes.

| Étape | Résultat |
|---|---|
| Déploiement (1) | `just deploy` : app construite et envoyée, migrations à jour ; `/`, `/live` en 200, un fichier absent de `/assets/` en 404, `/api/health` répond |
| iPhone : installation, premier lancement, test (2) | Installation depuis Safari, nom, « Activer », « Envoyer un test » : la notification arrive en **environ 1 s**. **Défaut** : toucher la notification de test pendant le premier lancement ramenait à sa première étape (iOS ouvre lui-même l'adresse de la notification, la page se recharge). Corrigé (`789ef63`) : le premier lancement reprend à l'étape des notifications ; **à revérifier sur l'iPhone** après un nouveau déploiement |
| Mise en place jusqu'à la Sieste (3) | Conforme : cadrage, test du micro, compte à rebours, passage sur le live |
| Livrable : alerte sur l'iPhone verrouillé (4) | **Conforme** : l'alerte arrive en environ 1 s, la toucher ouvre l'app sur le live, avec l'image. **Le son ne vient pas seul** : il faut toucher « Toucher pour le son » ; accepté pour la V1 par l'auteur (F-25 amendée) |
| iPad Pro (5) | Reporté |
| PC (6) | Conforme dans Brave : la notification est affichée par le service worker ; un clic avec l'app ouverte sur Téléphones passe le même onglet sur le live, sans second onglet ; l'app fermée, une fenêtre s'ouvre sur le live |
| Coupures (7) | Reporté |
| iPhone en 4G (8) | Conforme : pas d'écran noir, « Le babyphone ne répond pas » à 8 s, pas d'alarme ; une alerte arrive quand même et ouvre le live |
| Son (9) | Les trois états du bouton et « coupé et gardé » retenu à la réouverture : conformes. La musique d'une autre app continue quand on touche Marmotte. L'alarme avec le bouton silencieux : reportée avec les coupures. *Amendé le 2026-12-25* : essayée, voir « Lot 8 » |
| Niveau du son du live (10) | Reporté |

- **F-25** : sur l'iPhone, une alerte touchée ouvre le live avec l'image, et le son vient après un toucher. C'est accepté pour la V1.
- **Les délais d'une notification** sont d'environ 1 s, test comme alerte.
- **Reste à faire** (étapes reportées) : l'iPad Pro (côte à côte, écran allumé 10 min, zoom), les coupures (Wi-Fi de l'appareil, câble du Pi avec le message en moins de 30 s et l'alarme à 2 min, go2rtc arrêté), l'alarme avec le bouton silencieux de l'iPhone, le niveau du son du live (`volumedetect`), et la reprise du premier lancement après le correctif `789ef63`. Ces essais suivent les étapes 5, 7, 9 et 10 de la partie B du runbook. *Amendé le 2026-12-25 (lot 8)* : l'alarme avec le bouton silencieux de l'iPhone est entendue (section « Lot 8 »). Restent à essayer : l'alarme avec le son du live sur « coupé et gardé », et le bandeau « Touche l'écran une fois… » sans toucher préalable.

## Lot 7 : nom et HTTPS (essais à la main sur le Pi)

Fait par l'auteur le 21 décembre 2026, d'après la tâche 1 du plan `docs/plans/2026-12-15-lot-7-nom-https.md`. Matériel : le Pi 4 de dev avec la version 0.1.0 déployée (celle du lot 6, avec le module `webapp` : sans les changements de la branche du lot 7, donc sans l'ajout de candidats du relais), un Mac et un iPhone. Deux réseaux : l'après-midi le **partage de connexion de l'iPhone** (le Pi en Wi-Fi sur `172.20.10.3/28`, avec une IPv6 globale, sans aucun profil Wi-Fi de la maison), puis le soir la **box, par câble**. Les sous-sections suivent l'ordre dans lequel chaque sujet a commencé. Le web est lancé comme au lot 5 (Uvicorn en HTTPS sur le port 8443) ; les règles nftables d'essai sont une copie hors du dépôt où `8443` s'ajoute à `443` (`nft -c` puis `nft -f`, sans erreur, SSH resté ouvert). Le filet `systemd-run` de l'étape 1 n'a pas été posé : aucun changement de réseau n'était prévu et le câble en tenait lieu. Sur le partage, le nom `sentinelle.<domaine>.fr` pointait d'abord vers la box (un seul `A`, TTL 60, aucun `AAAA`), et le DNS64 de l'iPhone en tirait un `AAAA` synthétisé (`64:ff9b::…`).

### L'API d'Infomaniak (étape 2)

Mesurée sur un enregistrement d'essai `essai-lot7` (`A`, TTL 60), créé puis supprimé, jamais sur `sentinelle`.

| Appel | Réponse |
|---|---|
| Liste de la zone | 200, `{"result":"success","data":[…]}` ; 15 enregistrements |
| Création (`POST`) | 201 en environ 1,3 s ; `data` est l'enregistrement créé |
| Lecture d'un enregistrement | 200 ; `data` est l'enregistrement |
| Correction (`PUT` avec `ttl` et `target`) | 200 en 3,06 s ; `data` est l'enregistrement corrigé |
| Suppression (`DELETE`) | 200 en environ 1,2 s ; `data` vaut `true` |
| Lecture d'un enregistrement supprimé | 404, code `dns_record_does_not_exists`, « Dns record does not exists » |
| Jeton faux | 401, code `not_authorized`, « Not authorized. » |
| Requête mal formée (`target` absent) | `{"result":"error","error":{"code":"validation_failed","description":"Validation failed","errors":[{"code":"validation_rule_required",…,"context":{"attribute":"target"}}]}}` ; code HTTP non relevé (rien n'a été créé) |

- **Un enregistrement** a les champs `id`, `source`, `target`, `ttl`, `type` et `updated_at` (un entier). `source` est **relatif à la zone** (`sentinelle` ; `.` pour la racine).
- **Pagination** : aucune vue sur une zone de 15 enregistrements ; `per_page` ignoré.
- Les fausses réponses de `backend/marmotte/naming/tests/fixtures/infomaniak/` ont pris ces formes (`updated_at`, « Not authorized. »).

### Partage de connexion (étape 5)

Pi sur le partage, go2rtc relancé par l'auteur sur ce réseau (UDP 8555 sur `172.20.10.3` seulement). Après avoir changé le `A` vers `172.20.10.3`, le Pi voit la nouvelle adresse après 81 s (TTL 60).

| Essai | L'app s'ouvre ? | Le live s'ouvre ? En combien de temps ? |
|---|---|---|
| `A` seul | **Mac** : non. Le `A` est injoignable (le Mac n'a aucune adresse `172.20.10.x`) et le `AAAA` synthétisé (`64:ff9b::ac14:a03`, un NAT64 qui n'existe nulle part) ne mène nulle part : `curl` dépasse son délai de 20 s. Par l'IPv6 du Pi directement : 200 en 0,66 s. **iPhone** : **faussé** (voir plus bas) | **Non mesuré** : le Mac n'ouvre pas l'app, l'essai de l'iPhone est faussé |
| `A` et `AAAA` (vers l'IPv6 du Pi), règles nftables chargées | **Mac** : `curl` par le nom, 200 par l'IPv6 du Pi en 0,26 s (la règle `hoplimit` 1 ne gêne pas : le Mac est sur le même lien). **Mac et iPhone** : Safari « mouline » sans aucune requête au web ; l'app s'ouvre sur les deux une fois Safari quitté | Oui sur les deux appareils, **en TCP sur IPv6** ; première image, puis image figée (voir « Gels de la caméra ») ; après trois « Rouvrir », « Caméra indisponible, son seul » et caméra `failed` |
| `A` et `AAAA`, règles chargées, et `webrtc.candidates: ["172.20.10.3:8555"]` (go2rtc relancé) | Oui : le live a été ouvert sur l'iPhone, puis sur le Mac | Négocié **en TCP sur IPv6** (`prflx`) sur les deux, comme sans la ligne ; **aucune image mesurable**, la caméra était déjà figée avant les ouvertures |

- **L'essai « `A` seul » de l'iPhone est faussé** : Safari disait « connexion au serveur impossible » sans aucune requête dans le journal du web, mais Uvicorn n'écoutait alors qu'en IPv6 (lancé sur `--host ::`, qui pose `IPV6_V6ONLY` ; `--host ""` donne `0.0.0.0` et `[::]`). Web ensuite en double pile : `https://172.20.10.3:8443` fait arriver au web une requête de `172.20.10.1` (réponse 400) : l'iPhone joint donc bien en IPv4 les appareils de son partage. L'essai par le nom n'a pas été refait.
- **Le Mac est en IPv6 seul sur le partage** : même `/64` que le Pi (il est voisin NDP du Pi), aucune adresse `172.20.10.x`, seulement `192.0.0.2` (l'adresse du CLAT). Hypothèse non vérifiée : l'option DHCP 108 (RFC 8925, « IPv6 seul préféré »), que le Pi sous Linux ignore.
- **Délai pour voir le `AAAA`** : une fois créé (avant, le `AAAA` était celui que synthétisait le DNS64, TTL 60), le vrai `AAAA` est vu par le Pi après **78 s** et par le Mac après **103 s**. L'étape 6 du plan (attente d'un parent, en 4G) n'a pas été faite comme écrite ; ces deux délais en tiennent lieu.
- **Safari garde la réponse du DNS64** jusqu'à ce qu'on le quitte. Sur le Mac, une connexion restait en `SYN_SENT` vers l'ancien `AAAA` synthétisé alors que le résolveur du système donnait déjà le vrai `AAAA`. Sur l'iPhone, même symptôme (« mouline », aucune requête au web), cause non relevée.

### Le live

| Situation | Transport vu | Première image, tenue |
|---|---|---|
| Partage ; UDP 8555 de go2rtc sur l'IPv4 seulement ; Mac et iPhone en IPv6 vers le Pi | `http+tcp`, candidat `prflx` en IPv6, port TCP 8555 | Voir « Gels de la caméra » ; **tenue du TCP non mesurée** |
| Box ; go2rtc démarré avant l'adresse, **sans socket UDP 8555** ; iPhone en Wi-Fi à la maison | `http+udp`, `prflx` en IPv6, sur des **ports UDP au hasard** | 0,88 s ; vidéo continue (60 Mo envoyés en environ 2,7 min), aucun gel |
| Box ; go2rtc relancé (socket UDP 8555 sur l'IPv4 de la box) ; iPhone en Wi-Fi à la maison | `http+udp`, IPv4 (adresse privée de l'iPhone) | 2,02 s ; tient plus de 2 min (46 Mo envoyés), caméra stable |

- **go2rtc n'ouvre jamais son UDP 8555 en IPv6** : `newUDPMux` (`pkg/webrtc/api.go`) forme l'adresse par `fmt.Sprintf("%s:%s", ip, port)`, et une IPv6 sans crochets ne se lie pas. Le journal de 1.9.15 sur le Pi le montre (`listen udp addr=172.20.10.3:8555`, aucune IPv6). Un client en IPv6 seul n'a donc que l'ICE-TCP sur 8555. Le défaut est le même dans le code de 1.10.0, de 1.11.0 et de la branche principale (lu, non essayé).
- **Sans socket UDP 8555, le live passe en UDP sur un réseau IPv6** (ligne 2 du tableau), sur des ports au hasard. Explication probable : sans `UDPMux`, pion collecte des candidats sur des ports au hasard, IPv6 compris. Avec l'`UDPMux` de 8555, l'IPv6 n'a que le TCP. La règle `udp sport 8555 ip6 hoplimit set 1` ne couvre donc pas ces ports au hasard.
- **L'adresse `172.16.0.0/12`** : go2rtc retire de ses réponses toute adresse de cette plage (il la prend pour une adresse Docker), celle du partage comprise. Le relais déployé n'a pas l'ajout des candidats. Avec `webrtc.candidates` dans `/var/lib/go2rtc/go2rtc.yaml` (la ligne a été vérifiée par un `grep` après la relance), le live passe pourtant encore en TCP sur IPv6 : la présence du candidat dans la réponse n'a **pas été vérifiée**. Raisonnement, non essayé : le Mac, sans IPv4 sur le partage, ne pourrait pas se servir d'un candidat IPv4. Pour l'iPhone, hypothèse non vérifiée : WebKit sur l'iPhone qui partage ne collecte pas d'adresse sur le pont de son partage.
- **Ordre de démarrage de go2rtc** : au redémarrage du Pi, go2rtc démarre 5 s avant le bail DHCP d'`eth0` (d'après les horodatages, relevés avant la mise à l'heure du Pi) et n'a **aucun socket UDP 8555**, puisqu'il n'ouvre ses sockets que sur les adresses présentes à son démarrage. L'unité déployée (lot 5) a `After=network.target` ; la branche passe à `After=network-online.target` et ajoute `Wants=network-online.target`, et `NetworkManager-wait-online` a fini au moment du bail : la branche règle ce cas une fois `just prepare-pi` passé (à vérifier à la tâche 11). `NameWatcher` ne relance pas go2rtc à son premier tour, ce qui va avec cet ordre.
- **Au passage** : après une relance de go2rtc sans spectateur, le préchargement se fait d'abord en son seul (pas de `rpicam-vid`), puis la correction du web remet vidéo et son (`rpicam-vid` démarre, environ 400 Ko/s, stable pendant 40 s). Autour des relances, le web journalise des `ReadTimeout` et `ReadError` sur `PUT` et `DELETE /api/preload`. Une coupure du partage (par un appel sur l'iPhone) rend au Pi les mêmes adresses. Une résolution de `marmotte-dev.local` a échoué une fois (mDNS, passager). À la fin des essais sur le partage, l'API de go2rtc ne répondait plus à l'écoute (cause non relevée).

### Gels de la caméra

La vidéo reçue par go2rtc s'arrête de monter alors que le son continue. **Vus seulement sur le partage de connexion** (Wi-Fi actif), **cause inconnue** ; noté au backlog.

- **Rapporté par l'auteur** : sur le partage, la première image est venue en environ 2 s puis l'image s'est figée, sur les deux appareils (iPhone et Mac) ; l'image n'était pas nette non plus.
- **Durées avant gel** : 12 s, environ 67 s, environ 2,5 min, environ 3 min, environ 3 min. Entre la veille au soir et le midi du 21, go2rtc n'avait reçu qu'environ 4,4 min de vidéo (web arrêté, personne pour remettre le préchargement).
- **À l'arrêt** : `rpicam-vid` est vivant mais à 0,3 % de CPU, les octets vidéo reçus par go2rtc restent bloqués (929 666 sur un relevé), les files d'envoi TCP sont à 0, l'alimentation est saine (`throttled=0x0`), rien dans le noyau ni dans le journal de go2rtc. Le symptôme est celui d'un `rpicam-vid` suspendu (`kill -STOP`) du lot 5.
- **Pas de lien avec un spectateur** : un gel précède de 5 s l'arrivée du premier spectateur ; un autre arrive à 2,5 min sans aucun spectateur. Les coïncidences avec l'ouverture d'un live (3 fois sur 4) étaient fortuites ou un facteur secondaire.
- **Pas de lien avec le filtre IR-Cut** : une bascule Jour / Nuit (GPIO 17) pendant une surveillance sans spectateur n'a fait aucun à-coup.
- **Pas de lien avec le TCP** : le gel survient aussi sans spectateur.
- **Reprise** : sans spectateur, le web remet le préchargement (36 s après le gel), `rpicam-vid` est relancé 30 s plus tard et la vidéo repart ; avec des lives ouverts, la vidéo est restée figée jusqu'à la fin de l'écoute, sans reprise vue (environ 7 min).
- **Sur la box, par câble** : la caméra est stable depuis le démarrage (`rpicam-vid` pendant plus de 10 min, environ 380 Ko/s, 14 % de CPU).
- **Logiciel inchangé depuis le lot 5** : derniers paquets installés le 23 novembre 2026 (noyau 6.18.60, `rpicam-apps-lite` 1.15.0 avec `rpicam-apps-core` 1.13.0, `libcamera` 0.7.2). **Pistes** : la nappe de la caméra (le Pi a été transporté depuis), le Wi-Fi actif (le point commun des gels vus).
- Les mesures du live sur le partage ont été arrêtées à ce stade, faussées par ces gels ; elles sont à refaire avec une caméra stable (tâche 11).

### Diffusion d'une correction (étape 3)

Pi sur la box par câble, `essai-lot7` en TTL 60. Un `dig` toutes les secondes depuis le Mac, à partir de l'appel, d'abord sur le serveur DNS d'Infomaniak qui sert la zone, puis sur la box.

| Opération | Serveur de la zone | Box |
|---|---|---|
| Création | 66 s | 1 s de plus que le serveur de la zone |
| Correction 1 | 69 s | 95 s |
| Correction 2 | 67 s | 118 s |
| Correction 3 | 72 s | 119 s |

- Une correction met **environ 1 min 10 à arriver chez Infomaniak, et environ 2 min sur la box** : bien plus que les 18 s du plan. L'alarme sonnera à un changement d'adresse, ce que la doc doit dire. *Amendé le 2026-12-22 (D132)* : elle **peut** sonner, sans certitude (voir « Livrable », point 3). Les causes de ces délais ne sont pas établies.

### Étape 4 : go2rtc sans socket UDP, sur la box

Le plan donne au Pi une autre adresse à la main, rouvre le live, puis relance go2rtc. L'étape a été faite **sur l'état laissé par le démarrage du Pi** (go2rtc sans socket UDP 8555 sur l'adresse du moment, voir « Ordre de démarrage de go2rtc ») : c'est le même mécanisme, sans risquer de perdre le Pi sur le câble. Les mesures sont les lignes 2 et 3 du tableau de la sous-section « Le live ». Le cas du **changement d'adresse** reste à essayer à la tâche 11.

- **Avant la relance de go2rtc** : le plan attendait « pas d'image en UDP » ; on n'a **pas vu** cela. Un réseau avec IPv6 garde le live, en UDP sur IPv6.
- **Après la relance** (par l'auteur) : l'image est là, en UDP sur IPv4.
- **Remise en état** (partage puis box) : `A` de `sentinelle` de nouveau vers la box (un seul `A`, TTL 60, aucun `AAAA`, aucun `essai-lot7`), web arrêté, table nftables d'essai effacée par le redémarrage du Pi, `go2rtc.yaml` d'origine remis.

### Décisions de l'étape 7 (21 décembre 2026)

Les quatre décisions de l'auteur sont D129 à D132 du journal : D129, le live des invités en IPv6 seul ; D130, la portée de la règle d'un seul saut ; D131, le `AAAA` ; D132, le reste du tableau. **D131 a été revue le soir même** (voir la ligne « L'étape 6 dépasse 2 minutes »).

| Résultat (plan) | Constat | Décision de l'auteur |
|---|---|---|
| L'app s'ouvre partout avec `A` seul | Non : le Mac en IPv6 seul ne l'ouvre pas ; iPhone non mesuré (essai faussé) | Plan inchangé : `AAAA`, test du DNS64 et règle d'un seul saut gardés (D132) |
| L'app ne s'ouvre chez un invité qu'avec `AAAA` | Oui, pour le Mac | Plan inchangé (D132) |
| La règle d'un seul saut bloque un invité | Non : le Mac, sur le même lien, joint le Pi règles chargées. Mais le live peut passer par des ports UDP au hasard, qu'une règle sur `udp sport 8555` ne couvre pas | Règle gardée, et **elle vise tout go2rtc** : `meta skuid` de l'utilisateur go2rtc dans la chaîne `output`, plus seulement le port 8555 (D130) ; le reste de la règle est gardé (D132) |
| Le live s'ouvre sans `candidates` (par IPv6) | Oui, en TCP sur IPv6 (tenue non mesurée) | Garder l'ajout du relais (tâche 2), un opérateur en IPv4 seul n'ayant pas ce secours (D132). **Rien ne change maintenant pour l'IPv6 seul** : mesurer la tenue du TCP à la tâche 11, sur le partage et avec une caméra stable ; sinon des ports UDP d'une plage fixe (`listen: ":8555/tcp"` et `filters.udp_ports`, règles nftables étendues) (D129) |
| Le live ne s'ouvre dans aucun cas | Non : il s'ouvre dans tous les cas essayés (TCP sur IPv6, UDP sur IPv6, UDP sur IPv4) | — |
| L'étape 6 dépasse 2 minutes | Non pour le délai du DNS (78 s au Pi, 103 s au Mac, sous 2 min) ; mais Safari garde l'ancienne réponse jusqu'à ce qu'on le quitte | **`AAAA` publié seulement sur un réseau avec DNS64**, comme avant (D131, revue le même soir : l'auteur avait d'abord retenu un `AAAA` permanent, puis l'a écarté parce qu'il ne règle pas le cas de Safari et publierait l'IPv6 de la maison dans le DNS public ; la doc dit de quitter l'app ou Safari au bout de 2 minutes) |
| Diffusion (étape 3) de plus de 18 s | Oui : environ 1 min 10 chez Infomaniak, environ 2 min sur la box | À écrire dans la doc : un changement d'adresse met environ 2 min à arriver, l'alarme sonnera à ce moment (D132). *Amendée le 2026-12-22* : elle **peut** sonner, sans certitude ; sur la box, retour après 1 min 47 s, sous les 2 minutes de l'alarme, qui n'a pas sonné, et la diffusion du nom tombe autour de ce seuil (« Livrable », point 3) |

La règle nftables est faite (`34c5c9b`). Le `AAAA` ne change pas dans le code. Ces décisions sont portées par `docs/features/nom-et-https.md`.

### Non mesuré

*Amendé le 2026-12-22* : état au soir de la tâche 1. La suite est dans « Livrable » ci-dessous, cause probable des gels comprise.

- **Faute d'essai** : Android ; l'essai « `A` seul » de l'iPhone (faussé, non refait) ; l'étape 6 telle qu'écrite (en 4G) ; les relevés prévus à l'étape 5 sur le partage (`getent ahostsv6 ipv4only.arpa`, `timedatectl`), dont les résultats n'ont pas été notés.
- **À la tâche 11** : la tenue du live en TCP sur IPv6 ; la présence de `172.20.10.3` dans la réponse de go2rtc quand `candidates` est posé (à la tâche 11, avec l'ajout du relais : déduite, réponse non relue, « Livrable », point 4) ; un changement d'adresse réel du Pi, live ouvert ; le démarrage de go2rtc avec l'unité de la branche, après `just prepare-pi`.
- **Sans cause établie** : les gels de la caméra (on ne sait pas non plus si le Wi-Fi était actif pendant les essais sur la box) et les délais de diffusion.

### Livrable (tâche 11, 21 et 22 décembre 2026)

Fait par l'auteur sur le Pi avec la branche déployée (`just prepare-pi` puis `just deploy`, `.env` sans port), d'après `docs/runbooks/tester-le-nom-et-le-https.md`, avec un iPhone et un Mac (Chrome). Contrôles de départ bons : nginx, nftables, go2rtc et la minuterie de certbot actifs, 80, 443 et 8555 ouverts en IPv4 et IPv6, `http` en 301, `/api/health` 200 par nginx, Uvicorn sur `127.0.0.1:8000` seulement, `A` à l'adresse du Pi et aucun `AAAA` sur la box.

Le Pi n'avait **aucun Wi-Fi de la maison** (Ethernet et profil du partage seulement) : les points 2 à 4 ont été adaptés (filet : rebrancher le câble). Passer le Mac sur le partage a coupé les trois sessions SSH, et le web, la détection et les notifications sont **morts avec elles** ; ils ont été relancés détachés (`setsid nohup`).

| Point | Fait | Résultat et délais |
|---|---|---|
| 1. Box | App réinstallée sur l'iPhone, ouverte aussi sur le Mac ; pleur enregistré devant le micro ; live | **Réussi.** Alerte reçue par les deux téléphones (envoi en 139 et 161 ms) ; première image en 2 s environ sur l'iPhone, 1 s sur le Mac |
| 4. Câble retiré (Pi sur le partage et en Ethernet, puis câble débranché) | Relevé toutes les 2 s | **Réussi.** go2rtc relancé par le web 11 s après, sans geste, UDP 8555 sur l'adresse `172.20.10.x` ; vidéo de la caméra revenue 36 s plus tard environ ; `A` et `AAAA` justes chez Infomaniak en 2 min 4 s au plus ; nouvel `A` au résolveur du partage en **2 min 25 s** (le `AAAA` y était encore celui du DNS64 à 3 min 12 s). Le Mac n'a pas joint le Pi pendant environ 7 min (ni mDNS, ni IPv6 du même `/64`), cause non établie. Une session de l'iPhone qui partage s'est établie en UDP depuis `172.20.10.1` (2,4 GHz : son reçu, image figée par la caméra) ; on en déduit que l'adresse `172.20.10.x` du Pi était dans la réponse du relais, qui n'a pas été relue. Câble rebranché : go2rtc relancé **deux fois** à 8 s d'écart ; délai de retour du nom non relevé |
| 2. Partage, live en **5 GHz** | Partage relancé sans « Maximiser la compatibilité » ; live sur l'iPhone qui partage et sur le Mac invité (IPv6 seul) | **Réussi.** Première image en moins de 1 s ; toutes les sessions en **TCP sur IPv6** (`prflx`) ; caméra stable ; la session du Mac a tenu **9 min 19 s**, jusqu'à un geste de l'auteur : le TCP tient (D129). Au raccrochage du Pi, go2rtc relancé **deux fois** à 6 s d'écart (caméra revenue 35-40 s après la dernière relance) ; le Mac n'a pas joint le Pi en IPv6 pendant environ 1 min 30, cause non établie |
| 2 bis a. Utilisateur `go2rtc` | Datagramme UDP IPv6 vers `2001:db8::1` | **Réussi** : `hlim 1` pour `go2rtc`, `hlim 64` pour le témoin `root` |
| 2 bis b. SYN-ACK à cookie | `tcp_syncookies=2` (puis remis à 1), capture dans les deux sens | **Réussi** : SYN entrant `hlim 64`, SYN-ACK `[S.E]` et FIN `hlim 1`. Une première capture en `-Q out` n'avait pas vu le SYN-ACK (cause non trouvée) |
| 2 bis c. Live d'un invité sur le partage | Sauté | a et b couvrent les deux règles ; il demandait le Wi-Fi rallumé |
| 3. Adresse changée en pleine Sieste, live ouvert (par le câble, radio Wi-Fi coupée) | Autre bail dans la box, `down` puis `up` du profil Ethernet, détachés | **Réussi, sans geste.** Nouvelle adresse en 7 s ; go2rtc relancé une fois, en 11 s ; vidéo de la caméra revenue en 51 s ; résolveur de la box : nouvelle adresse en 85 s, puis alternance avec l'ancienne jusqu'à 1 min 50 s ; `/api/health` par le nom en échec pendant **1 min 47 s** ; live de l'iPhone revenu en **2 min 4 s**. **Pas d'alarme** ; la caméra n'est pas passée par « en panne » ; l'app a montré le Pi « injoignable » |
| 5. Renouvellement | À blanc, puis forcé avec le live ouvert | **Réussi.** À blanc hors terminal : 10 min, dont **7 min 37 s d'attente au hasard** de certbot et 2 min de propagation DNS. Forcé : numéro de série changé, fichier témoin effacé, `marmotte-certbot.service` en succès, live jamais coupé. Après redémarrage, l'état donne 89 jours, `renewal_late` faux |
| 6. Heure | `sudo reboot`, sur la box | **Réussi.** Horloge en retard d'environ 13 s au réveil, **synchronisée 37 s après l'allumage** (timesyncd) ; NTP actif ; nginx, go2rtc, nftables et la minuterie actifs ; Sieste reprise, micro et caméra bons. Partage non essayé (radio coupée ; l'heure ne dépend pas du réseau) |
| 7. Jeton faux | Jeton inventé, puis adresse changée ; bon jeton remis | **Réussi.** go2rtc relancé en 6 s ; `DnsRefused: … HTTP 401`, au plus une ligne par minute ; zone inchangée ; **une** notification après **5 min 7 s**, sur les deux téléphones. Bon jeton : zone corrigée en une minute environ, sans relancer le web ; nom juste sur la box 2 min 30 s environ après. Pas d'alarme malgré environ 8 min de coupure en Sieste : app en arrière-plan et page cachée, comportement prévu (F-45). Aucun live ouvert |
| 8. Rafale en Sieste, live ouvert sur l'iPhone | Lancée **depuis le Pi lui-même** ; Mac en fenêtre Invité comme nouvel appareil | **Réussi.** 12 flux : 10 en 200, 2 en 429 ; `/api/health` : 1 683 en 200, 937 en 429 ; refus de nginx pour la seule adresse du Pi ; live et caméra intacts ; app ouverte jusqu'au live sur le Mac, sans « Trop de demandes ». Installation et notifications du nouvel appareil non essayées |
| 9. Par adresse IP, ports, 4G | Depuis le Mac sur la box, puis sur le partage (4G, IPv6) | **Réussi.** Par IP : TLS refusé (curl 35), HTTP fermé (curl 52) ; en IPv4 et IPv6, seuls 22, 80, 443 et 8555 répondent ; 1984, 8000 et 8554 sur `127.0.0.1`. Depuis la 4G : ping, 22 et 8555 sans réponse ; sur 80 et 443 la connexion TCP s'établit sans aucune réponse, **comme vers une adresse inexistante du même `/64`** : un intermédiaire (box ou opérateur), pas le Pi. IPv4 publique non essayée (aucun port redirigé) |
| 10. Charge de nginx, live sur l'iPhone | `ps`, `top`, `free`, `vcgencmd` | **Réussi.** nginx : maître 10,6 Mo, ouvriers 7 à 9 Mo, 0 % de processeur ; `rpicam-vid` 9 %, `ffmpeg` 9 % ; 7,2 Go disponibles, 51,6 °C, charge 0,5. Après un rechargement, deux anciens ouvriers restent « is shutting down », tenus par les flux d'état ouverts avant. Live essayé sur un seul appareil |

*Ajouté le 2026-12-22* : la double relance de go2rtc (point 2) est corrigée par la règle nouvelle, il n'est relancé que si l'IPv4 du Pi change.

*Mesuré le 2026-12-22 au matin* (Pi sur la box par câble, radio Wi-Fi coupée) :

- **Règle de la relance** : une adresse IPv6 ajoutée à `eth0` à la main (`sudo ip -6 addr add fd00:db8::cafe/64 dev eth0`, adresse fictive), **sans relancer go2rtc** (même processus, `NRestarts=0`) : la réponse de go2rtc à une offre porte un candidat TCP 8555 de type `host` sur cette adresse (4 candidats : UDP 8555 IPv4, TCP 8555 IPv4, TCP 8555 sur l'IPv6 de la box, TCP 8555 sur l'adresse ajoutée), et son port TCP 8555 (écoute `*:8555`) accepte une connexion sur elle. **Non rejoué** : un vrai live d'un invité après un vrai changement d'IPv6 seul.
- **Démarrage** : au démarrage du Pi, go2rtc a démarré dans la même seconde que `NetworkManager-wait-online`, sans relance (`NRestarts=0`), et sa réponse porte l'UDP 8555 sur l'IPv4 de la box : `network-online` a suffi à ce démarrage (un seul démarrage observé).

*Mesuré le 2026-12-22* (anciens processus de nginx du point 10 ; Pi sur la box par câble, branche déployée à `991dcdb`, `worker_shutdown_timeout 30s` installé, web lancé à la main, `/api/health` en 200 par nginx) : flux d'état (`/api/state/events`) ouvert par nginx avec `curl`, depuis le Pi, à 10:00:20 ; `sudo systemctl reload nginx` à 10:00:37, deux nouveaux processus ; l'ancien reste « is shutting down », ferme le flux à 10:01:07 (30 s après le rechargement) et a disparu à 10:01:09. Aucune erreur ni avertissement dans le journal du web. **Non mesuré** : le retour du flux d'une vraie app après cette fermeture (c'est le navigateur qui le rouvre, après son propre délai : le flux n'envoie pas de `retry:`).

#### Constats hors du lot

- **La caméra se fige quand le Pi émet en Wi-Fi 2,4 GHz** (entrée 39 du backlog). Preuves : sur le partage en 2,4 GHz, sans aucun live, l'envoi de 300 Mo du Pi au Mac (environ 26 Mbit/s) a mis la vidéo à 0 en 2 s, figée à chaque reprise tant que l'envoi durait, repartie seule à la fin ; les mêmes 300 Mo en **5 GHz** (24 s, environ 96 Mbit/s) n'ont rien figé ; sur le câble, radio allumée mais déconnectée (recherche de réseaux), la caméra s'est figée en boucle ; radio coupée, stable. Le gel est très probablement dû à l'émission en 2,4 GHz ; le mécanisme n'est pas établi. La radio Wi-Fi du Pi est restée coupée à la fin des essais.
- **L'alerte de pleur part environ 20 s après le début du pleur** au vrai micro (entrée 40 ; D24 en demande 8) : environ 20 à 30 s pendant une rafale, environ 22 s sur le témoin sans rafale (délais notés par l'auteur). **Biais de la rafale** : lancée depuis le Pi, elle ajoutait le TLS des `curl` à celui de nginx (charge de 12 à 15 sur 4 cœurs, vagues ralenties à 20 ou 30 s) ; la rafale n'est pas la cause du délai. Une première rafale n'avait donné aucune alerte : le micro ne recevait presque rien (−70 à −80 dBFS), et le pleur rejoué sans rafale l'a déclenchée.

## Lot 8 : appairage et sécurité (essais sur le Pi)

Fait par l'auteur le 25 décembre 2026, d'après la tâche 12 du plan `docs/plans/2026-12-23-lot-8-appairage.md` et le runbook `docs/runbooks/tester-l-appairage.md`. Matériel : le Pi 4 de dev, un bouton poussoir à 4 pattes entre les broches 13 et 14 (sans résistance), un iPhone, un second appareil et un PC.

| Point (étape du runbook) | Résultat |
|---|---|
| Bouton (1, 2, 4) | Relâché : `27: ip    pu \| hi // GPIO27 = input`, la forme que le code attend. La ligne « appuyé » n'a pas été notée, mais le test matériel passe (`uv run pytest -m hardware marmotte/nest`) et le bouton tenu a effacé le nid |
| Mise à jour (3) | Base copiée avant ; `just prepare-pi`, redémarrage, `just deploy` : les 5 migrations passent, les appareils enregistrés sont effacés comme annoncé |
| Refus sans clé (5) | À travers le vrai nginx : 401 `not_paired` sur `/api/state`, `/api/state/events`, `/api/phones`, `/api/nest`, `/api/preferences` et `POST /api/live/offer` ; `/api/health` répond 200 ; `/api/docs` et `/api/openapi.json` répondent 404 |
| Nid et invitation (6) | Nid créé sur l'iPhone, second appareil entré sur invitation, notification de test reçue par les deux ; le bouton de partage marche très bien |
| Limite des essais (7) | Après les codes faux, « Trop d'essais. » et l'attente. L'entrée d'un appareil à une autre adresse pendant l'attente n'est pas prouvée (voir plus bas) |
| Retrait pendant le live (8) | Environ 15 s avant que l'appareil retiré quitte le live et affiche « Cet appareil n'est plus appairé » (délai accepté par l'auteur) ; aucune alarme déclenchée ; live de l'iPhone revenu en 2 à 3 s (go2rtc relancé par systemd en 3 s ; les 36 à 51 s du lot 7 suivaient un changement d'adresse, situation différente). La notification du retrait est partie au troisième essai, 4 s après le retrait (deux échecs réseau, cause non établie ; le Pi était sur un partage de connexion) |
| Bouton pendant une Sieste (9) | Sieste terminée, nid effacé, appareils prévenus |
| Retour du super admin et remplacement (10) | Nid intact, ancien iPhone retiré (message envoyé ; affichage non noté), second appareil prévenu. L'appareil remplacé reçoit « Cet appareil a été retiré du nid » et se retrouve dehors. Le service de push a accepté chaque message au premier essai |
| Alarme, fenêtre d'invitation ouverte (11) | Web arrêté environ 3 min 30 pendant une Sieste : la fenêtre s'est fermée seule, « Arrêter l'alarme » affiché. **Son** : iPhone sur silence avec un mode Concentration, pas entendu (premier essai) ; iPhone sur silence sans Concentration, entendu (second essai) |
| Durée de l'appairage (12) | Commencé le 25 décembre 2026 ; résultat à noter le lendemain, puis après plus de 7 jours. Ne retient pas la fusion |

**Non prouvé ou non essayé**

- **La limite des essais, côté autres adresses** : aucun appareil à une autre adresse n'a rejoint le nid pendant l'attente (pas de troisième appareil sous la main ; de plus, le PC joignait le Pi en IPv6, où le compteur est commun à tout le `/64`).
- **Le mode Concentration** est le suspect pour l'alarme non entendue, sans preuve : un seul essai, à refaire.
- **Non essayés** : Android ; les alertes perdues ou en retard sur d'autres réseaux ; une vraie étiquette ; l'alarme avec le son du live sur « coupé et gardé » ; le bandeau « Touche l'écran une fois… » sans toucher préalable.

**Conséquences**

- Le **bouton silencieux** de l'iPhone ne coupe pas l'alarme : la question laissée ouverte au lot 6 est tranchée.
- Avec un mode **Concentration**, ne pas compter sur le son de l'alarme tant que l'essai n'est pas refait (`docs/features/app.md`, « Points d'attention »).
- À refaire : la limite des essais avec un appareil à une autre adresse, et l'alarme avec un mode Concentration.

## Lot 9 : réseau autonome (essais à la main sur le Pi)

Faits avec l'auteur le 26 décembre 2026, d'après la tâche 1 du plan `docs/plans/2026-12-26-lot-9-reseau.md`. Matériel : le Pi 4 de dev (Debian 13, NetworkManager 1.52.1, dnsmasq 2.91), branché par câble à un réseau local en IPv4 seul, un iPhone (iOS 18.7) et un Mac. Le code du lot n'était pas installé : tout a été fait avec `nmcli`, une page jetable à la place de nginx, puis la version du lot 8 de l'app.

Quelques mots : **polkit** décide qui peut donner des ordres à NetworkManager ; **`managed no`** demande à NetworkManager de lâcher une interface, donc d'éteindre la radio ; **`route-metric`** est la priorité d'un chemin vers internet, la plus petite gagne ; un **profil** est un réseau enregistré, « 5 GHz » s'il n'accepte que cette bande, « toutes bandes » sinon.

| # | Question | Réponse |
|---|---|---|
| 1 | Un service pilote-t-il NetworkManager sans mot de passe ? | **Oui**, avec les quatre droits polkit prévus : `up`, `down`, `add`, `edit`, `delete`, `rescan`, `device modify`, `device set managed`. Droits lus depuis un service du système ; ordres donnés depuis un service de l'utilisateur, sans session ni `sudo` |
| 2 | Compter les téléphones sans root ? | **Oui**, `iw dev wlan0 station dump`, depuis un service |
| 3 | Mot de passe par l'entrée standard ? | **Oui**, intact : espaces au bord, guillemets, `#`, `\` (même à la fin), accents, 64 chiffres hexadécimaux. Voir les pièges plus bas |
| 4 | Socket lié à une interface sans root ? | **Oui**, par l'option `SO_BINDTODEVICE` (le socket ne sort que par l'interface nommée), sur `eth0` et `wlan0` |
| 5 | La page s'ouvre-t-elle seule sur l'iPhone ? | **Oui**. Au journal : 70 s après la connexion avec le réglage DNS du plan, 4 s avec le réglage corrigé (environ 10 s vues par l'auteur). Un seul essai de chaque, et le premier a peut-être été fait par QR code, le second en tapant le mot de passe |
| 6 | L'app par ce Wi-Fi, 4G allumée ? | **Oui** : app installée, par son nom, en HTTPS, live compris |
| 7 | Une recherche garde-t-elle l'iPhone connecté ? | **Oui** : trois recherches de 3,7 s, 0,5 s de silence au plus, 5 à 9 points d'accès en 5 GHz vus |
| 8 | L'iPhone revient-il tout seul ? | **Non concluant** : pas revenu 45 s après la réouverture, mais il connaissait un autre Wi-Fi sur place, et le Wi-Fi n'a été fermé que 61 s (2 min prévues). Rien n'en dépend |
| 9 | `managed no` arrête-t-il l'émission, et la caméra reste-t-elle fluide ? | **Oui** : 0 paquet émis en 10 min, plus long silence de la vidéo 0,5 s, aucun gel |
| 10 | Câble sans internet : les alertes passent-elles par le Wi-Fi ? | **Oui pour joindre les serveurs** d'Infomaniak et d'Apple (aucune alerte envoyée). En IPv4, rien en 6 s avant `route-metric 700`, réponse en 0,3 à 0,6 s après. En IPv6, que seul le partage de l'iPhone avait, tout passait déjà. Coupure imitée par une règle nftables sur le Pi |
| 11 | Deux profils d'un même nom se relaient-ils ? | **Relais non vu**. Partage en 2,4 GHz, les deux profils présents : le profil toutes bandes se connecte en 3 s. Le profil 5 GHz ne s'est jamais connecté (le partage de l'iPhone en 5 GHz n'était pas capté). *Ajouté le 2026-12-27* : départ sur le profil 5 GHz vu (canal 44), relais vers le profil toutes bandes toujours pas vu |
| 12 | La remise à l'heure relance-t-elle certbot ? | **Oui** : 0,03 s après la correction de l'heure |
| 13 | Un réseau bloqué se débloque-t-il ? | **Pas seul** (5 min après l'échec), ni par une simple recherche. **`nmcli connection up` le ramène en 3 s** : c'est ce que fera la recherche du babyphone, toutes les 2 min (règle écrite, version `nmcli` écrite, pas encore essayée sur le Pi) |
| 14 | Un téléphone sur ce Wi-Fi atteint-il le réseau de la maison ? | **Oui sans la règle** du pare-feu, **non avec elle** ; la page reste joignable |

**Corrections au plan**

- **DNS** : `address=/#/10.42.0.1` seul ne détourne que les adresses IPv4 ; les autres demandes (`AAAA`, l'adresse IPv6 d'un nom, et `HTTPS`, ses réglages de connexion) partent vers internet par le câble et reviennent avec les vraies réponses (mesuré). C'est la cause probable, pas prouvée, des 70 s de la question 5. Le fichier devient `address=/#/10.42.0.1`, `local=/#/`, `no-resolv`.
- **`nmcli connection edit` rend 0 même quand l'enregistrement échoue** : il faut lire « Error: » dans sa sortie. Cette sortie répète le mot de passe, donc elle n'est jamais journalisée.
- **Longueur du mot de passe** : NetworkManager compte des octets, pas des caractères (63 « é » sont refusés).
- **Échecs de connexion** : `nmcli connection up` rend 4 dans tous les cas vus ; la raison est sur la sortie d'erreur (celle que gardent les deux fichiers `activate_*.txt`), et un mauvais mot de passe écrit en plus une ligne sur la sortie standard.
- **Langue** : avec `LC_ALL=C.UTF-8`, les raisons d'échec de `nmcli` sont en anglais, mais les détails venus de NetworkManager restent dans la langue du Pi.
- **Liste des réseaux** : pendant l'émission, le Pi y voit son propre Wi-Fi ; il faut l'en retirer.
- **Test d'internet** : essayer toutes les adresses d'un serveur, car une box sans IPv6 refuse la première.
- **Canal** : le Pi a choisi seul le canal 13, que des téléphones achetés hors d'Europe ne voient pas. Prévoir un canal fixe (1, 6 ou 11).

**Conséquences**

- **Partage d'un iPhone** : sans « Maximiser la compatibilité », il n'a pas été capté (il l'avait été plus tôt dans la soirée, sur le canal 44) ; avec, le Pi le rejoint seul en quelques secondes, mais en 2,4 GHz, où la caméra peut se figer (entrée 39 du backlog). F-51 reste à prouver. *Ajouté le 2026-12-27* : avec le code du lot, le partage allumé pendant « Marmotte » n'a pas été rejoint (« Livrable »).
- **À refaire sur une box** (pas fait à la tâche 14) : la question 11 en entier.
- Les sorties réelles de `nmcli` et `iw`, noms et adresses remplacés, sont dans `backend/marmotte/network/tests/fixtures/`.

### Livrable (tâche 14, 27 décembre 2026)

Avec le code du lot sur le Pi, et un réseau local en IPv4 seul, dont on ne pouvait pas couper internet à la box. Les numéros sont ceux de la partie B de `docs/runbooks/tester-le-reseau.md`.

| Point | Résultat | Détail |
|---|---|---|
| 0. Services après un redémarrage | En partie | Déploiement et redémarrages faits ; un service tué n'a pas été essayé |
| 1. Lieu inconnu | Réussi | Avec un iPhone |
| 2. Redémarrage au même endroit | Réussi | |
| 3. Box et Pi coupés pendant une Sieste | Pas essayé | |
| 4. Box relancée pendant une Sieste | Pas essayé | |
| 5. Partage de connexion | Échec | Partage enregistré, allumé pendant « Marmotte » : jamais rejoint seul, deux essais (« Essai du soir », plus bas). L'heure de Sieste n'est pas essayée |
| 6. App sur « Marmotte » | En partie | App ouverte, Sieste refusée ; le choix d'un réseau depuis l'app n'est pas essayé |
| 7. Réseau supprimé dans l'app | Réussi | |
| 8. Le câble | En partie | Panne d'internet imitée sur le Pi ; deux cas pas essayés (plus bas) |
| 9. Bouton | En partie | Effacement vu ; la suite n'est pas faite |

**Constats**

- **Préparation** : `just prepare-pi`, `just deploy` (deux fois), essai `hardware` (1 réussi, première version du test), `just setup-wifi` : profil conforme, QR code affiché, aucun fichier laissé.
- **Écriture**, avec deux réseaux inventés : mot de passe (63 octets, « Error: », guillemets, « \ », accents, espaces au bord) intact ; nom (espaces au bord, « : », « \ », emoji) intact ; réseau caché conforme.
- **Un défaut trouvé et corrigé** : le nom du réseau rejoint n'était pas lu.
- **Lieu inconnu** : « Marmotte » est là 51 s après le démarrage ; l'iPhone s'y connecte 30 s après, par QR code. Deux mots de passe faux refusés (le second était une faute de frappe), « Marmotte » de retour environ 30 s après le choix. Le bon : connecté en 8,5 s, sur le profil 5 GHz (canal 44). App rouverte par son nom.
- **Redémarrage au même endroit** : Wi-Fi rejoint seul à 16 s, « Marmotte » jamais ouvert.
- **Câble** : branché, Wi-Fi éteint après 71 s ; débranché, Wi-Fi de nouveau connecté après 16 s. L'auteur a retrouvé l'app en 1 minute environ dans les deux cas (durée de vie du nom : 60 s).
- **Panne d'internet par le câble** (imitée par une table nftables), Wi-Fi encore connecté : sortie par le Wi-Fi en 12 s, alerte de pleurs acceptée par Apple (201) pendant la panne.
- **La même panne, Wi-Fi déjà éteint** : Wi-Fi reconnecté 5 min 30 après la coupure, alerte acceptée pendant la panne (201, 302 ms) et reçue sur l'iPhone. Internet rétabli : Wi-Fi éteint 89 s après.
- **`--replace`** : un seul profil, ancien mot de passe refusé, nouveau accepté.
- **Dans l'app** : un réseau supprimé n'est pas rejoint. Sur « Marmotte », l'app s'ouvre par son nom, live compris, et la Sieste est refusée.
- **Partage de l'iPhone (échec)** : enregistré puis allumé pendant « Marmotte », il n'est pas rejoint en plus de 10 min. Pour le Pi, un téléphone est resté connecté à « Marmotte » tout ce temps (de 103 s à 1010 s), or il attend 5 min sans téléphone. Pas établi : l'iPhone est-il vraiment resté connecté, ou compté à tort ? On ne sait pas non plus si les recherches du Pi ont vu le partage : sans l'avoir vu, il garde « Marmotte » ouvert, téléphone présent ou non. La première cause suffit à expliquer l'échec (simulé : rien en service, un téléphone compté, « Marmotte » ne se fermait jamais) ; corrigée depuis, et essayée le soir (plus bas).
- **Bouton** : nid effacé, notification acceptée par Apple (réception pas confirmée), réseaux supprimés, « Marmotte » rouvert en 4 s. L'iPhone n'a ensuite pas pu le rejoindre (« connexion impossible », avec le bon mot de passe, aucune trace sur le Pi pendant 16 min). Un Mac l'a rejoint, puis l'iPhone éteint et rallumé aussi. Cause inconnue. La suite (page, réseau, appairage) n'est pas faite.
- **Hors du lot** : au dernier démarrage, le micro ne s'ouvrait plus et la détection redémarrait en boucle (cause inconnue, noté au backlog). Les essais de ce démarrage (`--replace`, app sur « Marmotte », partage, bouton) ont donc été faits sans détection. Les alertes citées plus haut datent des démarrages précédents. Le micro s'ouvrait de nouveau au démarrage suivant, le soir.

**Essai du soir (27 décembre 2026)**, avec le code final du lot (règle changée, `main` intégré)

- **Avant** : Pi allumé avec le câble, micro ouvert dès le démarrage et aucune relance de la détection ; déploiement sans erreur ; nid recréé, notification de test envoyée, partage de l'iPhone choisi dans la liste de l'app et enregistré.
- **Déroulé** : câble débranché, « Marmotte » visible au bout de 5 min, rejoint par l'iPhone, qui allume ensuite son partage (2,4 GHz, canal 6, « Maximiser la compatibilité »).
- **La règle changée marche** : l'iPhone est resté connecté à « Marmotte » jusqu'à sa fermeture (ce que le matin n'avait pas permis d'établir) ; le Pi a vu le partage, puis a fermé « Marmotte » après 10 min sans geste, et encore deux fois ensuite, après 5 min sans téléphone.
- **La connexion échoue quand même** : 15 demandes en trois passages, 15 rejets (`CTRL-EVENT-ASSOC-REJECT`, code 16), environ 0,4 s après chaque demande, avant la vérification du mot de passe.
- **Causes écartées** (service web arrêté, jonction à la main) : le Wi-Fi tout juste sorti de l'émission (même rejet plusieurs minutes après) ; l'adresse matérielle du Pi, la même que celle de « Marmotte » (même rejet avec une adresse au hasard).
- **Ce qui a débloqué** : le partage éteint puis rallumé sur l'iPhone. Encore rejeté à 22:36:01, le Pi est connecté à 22:36:12, avec internet, sans changement de son côté. C'est donc très probablement l'iPhone qui refusait le Pi ; pourquoi n'est pas établi, et le geste n'a été essayé qu'une fois.
- **Pas vu** : le Pi qui rejoint le partage tout seul après ce geste.

**Jamais essayés** : points 3 et 4 ; du point 5, l'heure de Sieste sur un partage ; du point 8, la page de configuration sans réseau connu après la panne, et le Pi rallumé sans câble avec un réseau connu après une nuit au câble ; la suite du point 9 ; le relais du 5 GHz vers toutes bandes (seul le départ en 5 GHz est vu) ; la page sur un réseau sans internet ; une connexion abandonnée ; un réseau WPA3 seul ; un nom de réseau non UTF-8 ; Android.

## Lot 10 : capteur et surveillance (essais à la main sur le Pi)

Fait par l'auteur le 28 décembre 2026, d'après la tâche 1 du plan `docs/plans/2026-12-28-lot-10-capteur-surveillance.md` et le runbook `docs/runbooks/brancher-le-capteur.md`. Matériel : le Pi 4 de dev (noyau 6.18.60, caméra `ov5647`, micro INMP441, ventilateurs débranchés), un SHT31-D, le Pi en Wi-Fi 2,4 GHz sur un partage de connexion.

| # | Question | Résultat |
|---|---|---|
| 1 | Le capteur donne-t-il des valeurs plausibles ? | **Oui**, à l'adresse 0x44, dès le premier démarrage : 24,3 °C et 54 %. 900 lectures à une par seconde, sans erreur. Un souffle : 55 → 77 % en 10 s, revenu en 20 s. **Pas comparé à un thermomètre.** |
| 2 | Débranché puis rebranché à chaud, la lecture revient-elle ? | **Oui, seule.** Mais dans ces deux essais, le pilote **n'a rendu aucune erreur**, seulement des valeurs impossibles. Fil VIN retiré : une seule lecture fausse (−45 °C, humidité plausible), sans doute parce que SDA et SCL l'alimentent encore. Ligne SDA coupée 4 s par logiciel (`pinctrl set 2 ip pu`) : −45 °C et 0 % à chaque lecture, juste dès le retour. Un fil SDA vraiment débranché donnerait plutôt une erreur d'entrée-sortie (déduit, non essayé) |
| 3 | La température de la puce se lit-elle sans `sudo` ? | **Oui** : `/sys/class/thermal/thermal_zone0/temp` (type `cpu-thermal`), à 0,1 °C de `vcgencmd measure_temp`, cinq fois. 34 °C à l'allumage, 48 °C au plus pendant les essais |
| 4 | Combien de temps met chaque programme à démarrer ? | Pi froid, **deux** démarrages : détection 9,5 et 9,9 s, web 5,2 et 5,3 s, notifications 4,4 et 4,5 s. Pi chaud, trois relances : 5,4 s, 4,0 s et 2,4 s au plus. Une panne s'annonce donc après **40 s** (27 + 9,9, arrondi au-dessus) |
| 5 | Un `rpicam-vid` suspendu est-il remplacé ? | **Oui** : par `POST /api/exit`, 5 fois sur 5, en 3,3 à 4 s ; par `systemctl restart`, 1 sur 1, en 1 s. L'essai s'est arrêté là : la nouvelle caméra s'arrêtait souvent ensuite (ci-dessous). À refaire dix fois au livrable |
| 6 | L'utilisateur de Marmotte peut-il redémarrer le Pi par polkit, des sessions SSH ouvertes ? | **Oui** : `CanReboot` répond `challenge` sans la règle, `yes` avec `org.freedesktop.login1.reboot` et `reboot-multiple-sessions` ; le Pi a redémarré |
| 7 | `/run/systemd/timesync/synchronized` apparaît-il à la synchronisation ? | **Oui** : le fichier est créé à la seconde de « Initial clock synchronization », 37 s après l'allumage. Vu sur un démarrage avec internet ; pas essayé sans |

**Après une relance de go2rtc, la caméra s'arrêtait au bout de 2 s** : il ne restait que le son, 30 à 60 s (déjà vu au lot 7, sans explication).

- **Preuve** : go2rtc relancé, `rpicam-vid` relevé toutes les 0,2 s pendant 14 s. Web arrêté : 3 fois sur 3, un seul `rpicam-vid`, stable, avec des images. Web en marche : 2 fois sur 2, `rpicam-vid` arrêté environ 1,5 s après son départ, puis le son seul.
- **Mécanisme**, lu dans le code de go2rtc 1.9.15 : il met lui-même son préchargement une seconde après son démarrage (`internal/streams/streams.go`). Le web, qui le voit absent pendant cette seconde, envoie un `PUT /api/preload` ; go2rtc traite les deux l'un après l'autre, et le second **retire le premier** (`AddPreload`, `preload.go`), ce qui arrête la caméra.
- **Déduit, pas observé** : le `PUT` du web pendant ces deux relances (il ne se journalise pas à ce niveau ; aux démarrages du Pi, le web a bien écrit qu'un `PUT` restait sans réponse), l'ordre des deux demandes, et pourquoi la vidéo ne revient pas (la caméra n'est sans doute pas encore libérée quand go2rtc la rouvre).
- **Ni le Wi-Fi en 2,4 GHz ni le capteur** n'en sont la cause : ils étaient là dans les deux cas.
- **Suite** : corrigé à la tâche 7 du plan (le web attend avant de redemander le préchargement).

**Câblage relevé** : le fil L/R du micro est sur la broche **39** ; il n'avait jamais été noté.

### Livrable (tâche 15, 29 décembre 2026)

Fait avec l'auteur, d'après `docs/runbooks/tester-la-surveillance.md`, sur le code `63f70e7` déployé par `just deploy` puis `just prepare-pi`. Le Pi en Wi-Fi **5 GHz sur un partage de connexion** (pas de box ce jour-là), l'app installée sur un iPhone, la Sieste en cours et le live ouvert. Les heures viennent du journal du Pi et de la file des notifications.

| Point | Résultat |
|---|---|
| Au repos | Web et notifications sans relance pendant plus de 10 min, trois services en `notify` (chien de garde 30, 15 et 15 s), `CanReboot` à `yes`, test `hardware` du capteur réussi |
| 1. Détection tuée | De retour à l'écoute **11 s** après, aucune notification |
| 2. Détection suspendue | Tuée par le chien de garde à **15 s**, de retour 27 s après la suspension, aucune notification, live non coupé |
| 3. Trois pannes en 80 s | Retour en 10 s chaque fois. « Détection instable » en file 3 s après la troisième, « Détection rétablie » 10 min après le dernier retour |
| 4. Micro impossible à ouvrir | « Détection en panne » en file **44 s** après l'arrêt. Redémarrage demandé depuis l'app : Pi injoignable **30 s**, web prêt 18 s après l'allumage, Wi-Fi rejoint seul, Sieste reprise, « Babyphone redémarré » sans heure (celle du Pi ne s'est réglée qu'à 37 s) |
| 5. Notifications arrêtées | « Envoi des notifications en panne » en file **49 s** après, envoyée par le web. Un pleur envoyé par la détection en **3 s**, une seule fois. Service relancé : « Notifications rétablies » 1 min après |
| 6. Web suspendu | Tué par le chien de garde à **30 s**, prêt à 38 s. L'app a retrouvé l'état seule, Sieste gardée sans nouveau compte à rebours, aucune notification |
| 7. Caméra figée, live ouvert | go2rtc relancé par le web **15 s** après, image de retour **20 s** après, aucune notification |
| 8. Capteur coupé (ligne SDA, `pinctrl set 2 ip pu`) | « Capteur indisponible », puis retour des valeurs ; un souffle fait bien monter l'humidité ; correction de −1 °C puis de 0 saisie sur l'iPhone |
| go2rtc relancé dix fois, `rpicam-vid` suspendu | **10 sur 10** : une seule caméra, toujours là 15 s après, avec des images. Par l'API en 4,0 à 4,4 s, par systemd en 1,9 à 2,1 s. La caméra qui s'arrêtait au bout de 2 s (plus haut) ne se reproduit plus. « Caméra instable » est partie pendant la série, comme prévu. Ensuite, caméra passée de permanente à la demande et retour depuis l'app, aussi vite que possible (durée non relevée) : l'image est là |

- **Pleur du point 5** : un fichier du banc lu sur le Pi par une seconde détection, pas le micro. Un vrai pleur, entendu par le vrai micro, a donné son alerte plus tard, le service des notifications en marche.
- **Capteur** : 24,9 °C et 53,5 % ; toujours pas comparé à un thermomètre.
- **Chaleur** : puce à 51 °C au plus pendant 5 min relevées, live ouvert une partie du temps. D'après l'auteur, des lives de plus d'une heure n'ont jamais atteint 80 °C (sans relevé). L'avertissement de chaleur n'a donc jamais été vu sur le Pi.
- **Quatre messages partis au second essai**, avec 2 à 6 s de retard. Pour trois d'entre eux, le programme n'avait rien envoyé depuis au moins 5 min ; les envois faits juste après un démarrage ou un autre envoi sont passés du premier coup. Relevé une fois : échec en 52 ms, sans réponse. Sans doute une connexion gardée ouverte que le réseau avait oubliée (déduit, pas prouvé ; vu sur un partage de connexion, pas essayé sur une box).
- **Vu une fois** : « ALSA input overflowed » deux minutes après le redémarrage, pendant une copie de fichier vers le Pi. À surveiller.

**Pas encore essayé sur le Pi** :

- avec une box : démarrer sans internet (point 9), la box sans internet, le câble mort, une vraie sieste sans message de panne, dix redémarrages demandés par l'app ;
- « Caméra rétablie » (le redémarrage du point 4 est venu avant les 10 min qui suivent « Caméra instable ») et « Caméra en panne » ;
- le pleur entendu par le vrai micro, service des notifications arrêté.
