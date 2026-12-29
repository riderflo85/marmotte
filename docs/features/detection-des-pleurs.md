# Fonction : détection des pleurs

Dernière vérification : 2026-12-02 · ff85aa9 ; parties du lot 10 : 2026-12-29 · 9ef174f

## Résumé

Le module `marmotte.detection` écoute le micro et décide quand prévenir les parents : pleur, gémissement, babillage, rire, ou cri. Il compare le son au bruit de fond de la pièce, ne lance YAMNet que lorsqu'un son dépasse ce bruit de fond, et décide sur plusieurs tranches récentes pour tenir les 8 secondes entre le début d'un pleur et l'alerte. Le service lit un fichier son ou le micro et met ses alertes dans la file d'envoi des notifications (lot 3, `docs/features/notifications.md`), avec `--print` en JSON. Depuis le lot 4, il suit le vrai mode du babyphone et les réglages de l'app (relus chaque seconde dans la base, sans que la boucle du micro l'attende), et écrit à chaque pas un fichier d'état en mémoire vive que le web lit (`docs/features/modes-et-etat.md`).

## Contexte

Un pleur manqué est l'erreur la plus grave (D23) : une alerte doit partir au plus 8 s après le début d'un pleur qui dure (D24), sans réveiller les parents pour un bruit de la maison (au plus deux fausses alertes par sieste de 2 h, D81 amendé le 2026-11-26). Le tout tourne sur le processeur du Pi 4, à côté du live (6 % d'un cœur pour YAMNet, mesuré au lot 0).

Le module est du Python pur, sans Django, sauf `queue_sink.py` et `last_resort.py` qui écrivent dans la file des notifications (lot 3) et `mode_reader.py` qui lit le mode et les réglages dans la base (lot 4, ses imports de Django se font au moment de lire) : il deviendra le service `marmotte-detection`, séparé de l'app (D82). Le modèle est caché derrière une interface `Classifier`, pour pouvoir passer à un autre modèle (EfficientAT, D62, piste pour la V2 : `docs/pistes/efficientat.md`) sans toucher au reste. La spec de référence est la § 8 de `docs/technique/choix-techniques-et-architecture.md` ; les mesures du banc sont dans `docs/plans/resultats-tests-prealables.md`, section « Banc de détection (lot 2) ».

## Architecture

```mermaid
flowchart TD
    subgraph Sources["Sources de son"]
        MIC["AlsaSource<br/>micro partagé, canal gauche"]
        FILE["WavFileSource<br/>fichier WAV ou FLAC"]
    end
    subgraph Chaine["DetectionPipeline"]
        LEVEL["Filtre passe-haut 80 Hz<br/>et niveau en dBFS"]
        FLOOR["Bruit de fond<br/>et santé du micro"]
        GATE{"Plus de 3 dB<br/>au-dessus du fond ?"}
        YAM["YamnetClassifier<br/>tranches de 0,975 s"]
        WIN["Fenêtre glissante<br/>3 tranches sur 6"]
        NET["Filet « hurlement »<br/>Screaming ≥ 0,5"]
        PAUSE["Mode Sieste<br/>et pause anti-rafale"]
    end
    READER["ModeReader<br/>mode et réglages de l'app"]
    LIVE["detection.json<br/>état en direct"]
    SINK["QueueSink<br/>file d'envoi des notifications"]
    JSON["JsonLinesSink<br/>option print : une ligne JSON par alerte"]
    MIC --> LEVEL
    FILE --> LEVEL
    LEVEL --> FLOOR --> GATE
    GATE -- oui --> YAM
    YAM --> WIN --> PAUSE
    YAM --> NET --> PAUSE
    PAUSE --> SINK
    PAUSE -. "option print" .-> JSON
    READER -- "mode, sensibilité, pause" --> PAUSE
    FLOOR -. "niveau, fond, micro muet" .-> LIVE
```

*Le son passe par le niveau et le bruit de fond ; YAMNet ne tourne que si la porte s'ouvre ; deux chemins mènent à une alerte, qui va dans la file des notifications, ou en JSON avec `--print`. Le mode et les réglages viennent de la base par `ModeReader` ; l'état du micro part dans un fichier à chaque pas.*

Toutes les données circulent en mono 16 kHz, valeurs flottantes entre -1 et 1. Le son est découpé en **pas** de 7 800 échantillons (0,4875 s) ; une **tranche** de YAMNet couvre deux pas (15 600 échantillons, 0,975 s), et une nouvelle tranche est analysée à chaque pas.

## Flux / Comportement

```mermaid
sequenceDiagram
    participant S as Source
    participant P as DetectionPipeline
    participant Y as YAMNet
    participant D as Fenêtre et filet
    participant A as Anti-rafale
    participant K as QueueSink ou sortie JSON
    S->>P: un pas de 0,4875 s
    P->>P: nettoie, filtre, mesure le niveau, met à jour le bruit de fond
    alt un des deux pas dépasse le fond de 3 dB
        P->>Y: la tranche des deux derniers pas
        Y-->>P: scores des catégories retenues
    end
    P->>D: scores, vides si YAMNet n'a pas tourné
    D-->>P: décision de pleur et/ou cri reconnu
    P->>P: hors Sieste, rien ne part
    P->>A: alerte proposée
    A-->>P: autorisée ou retenue par la pause
    P->>K: AlertEvent
```

*Un passage de la boucle par pas de son ; au plus une alerte par pas.*

À chaque pas :

1. **Nettoyage** : une valeur abîmée (NaN, infini) devient 0, tout est ramené entre -1 et 1. Sans cela, une seule valeur NaN rendrait la chaîne sourde pour de bon.
2. **Niveau** : mesuré après un filtre passe-haut à 80 Hz, qui retire les variations de pression lentes du micro (1 à 2 Hz vers -50 dBFS, lot 0) ; YAMNet, lui, reçoit le son brut.
3. **Bruit de fond** : il suit vite la pièce pendant les 10 premières secondes, puis descend vite (constante de 2 s) et monte lentement (0,1 dB/s au plus), pour qu'un long pleur ne s'y fonde pas. Un son est comparé au bruit de fond tel qu'il était avant lui.
4. **Porte** : YAMNet tourne si l'un des deux pas de la tranche dépasse le bruit de fond de 3 dB ; sinon la tranche compte comme vide.
5. **Fenêtre glissante** : une tranche est positive pour une catégorie quand son score atteint le seuil de cette catégorie (0,5 pour toutes en sensibilité moyenne). Une décision tombe dès que 3 des 6 dernières tranches sont positives pour la même catégorie ; en cas d'égalité, l'ordre est pleur, gémissement, babillage, rire.
6. **Filet « hurlement »** : il part dès qu'une tranche a un score « Screaming » d'au moins 0,5, une fois par épisode, quoi que décide la fenêtre. Il ne part plus sur le niveau seul (amendement du 2026-11-25).
7. **Mode** : seule la Sieste envoie des alertes ; en compte à rebours, en Surveillance silencieuse, pendant le démarrage, la mise en place ou la Maintenance, ni la fenêtre ni le filet ne préviennent. Le mode est le vrai mode du babyphone (voir plus bas).
8. **Anti-rafale** : après une alerte de pleur, la suivante attend 60 s. Une alerte du filet passe outre cette pause et la relance, mais a sa propre pause de 60 s : un pleur continu donne une notification par pause (F-21).
9. **Alerte** : un `AlertEvent` avec un identifiant unique, la catégorie (`scream` pour le filet), l'heure lue sur l'horloge au moment de la décision, la position dans le flux (`offset_s`) et `via_scream_net`.

Le pipeline tient aussi des statistiques (`stats`) : niveau du dernier pas, bruit de fond, micro muet (plus de 10 s sous -100 dBFS, module débranché) et dernière alerte. Le service les écrit dans le journal toutes les 10 s de son.

### Le mode, les réglages et l'état en direct (lot 4)

Sans `--print`, la détection se branche sur la base et sur le dossier d'exécution (`RUN_DIR`) :

- **Le mode.** Un fil (`ModeReader`, `mode_reader.py`) lit la ligne `ModeState` et la ligne `Preferences` toutes les secondes et remplace un instantané en mémoire ; la boucle du micro ne lit que lui et n'attend jamais la base. À chaque pas, `current_mode` calcule le mode avec `effective_mode` (le même calcul que le web, `docs/features/modes-et-etat.md`) à partir de l'instantané et de l'horloge du démarrage : la fin d'un compte à rebours tombe à l'heure sans nouvelle lecture. Si la base ne répond pas, l'instantané précédent reste (avertissement au plus une fois par minute) ; **sans aucun instantané, ou si le calcul du mode échoue, la détection écoute en Sieste**, le cas sûr.
- **Le repli du web.** Si une Sieste était en service avant l'arrêt et que le web ne fait jamais le démarrage, `effective_mode` la reprend seul à `STARTUP_MAX_S` + durée du compte à rebours après l'allumage, soit **2 min 30** avec le réglage par défaut ; aucune notification ne part alors (le web les écrit). Les autres cas (Surveillance, rien en service) et les messages : `docs/features/modes-et-etat.md`, « Le démarrage ».
- **Les réglages à chaud.** Entre deux pas, la boucle du micro appelle `DetectionPipeline.reconfigure(sensitivity, pause_s)` quand la sensibilité ou la pause anti-rafale de l'app a changé : les seuils et la pause changent sans vider la fenêtre glissante ni la pause en cours. Un réglage atteint la détection en 1 s au plus. La sensibilité et la pause de la ligne de commande ne servent plus qu'avec `--print`, ou tant qu'une première lecture de la base n'a pas réussi.
- **Le fichier en direct.** À chaque pas, `LiveStatusWriter` écrit `RUN_DIR/detection.json` ; son format, sa fraîcheur et l'usage qu'en fait le web (état du micro) sont dans `docs/features/modes-et-etat.md`, « Le fichier en direct ». L'historique et le temps d'écoute repartent de zéro quand l'identifiant du démarrage change (un redémarrage simulé sur le PC, `manage.py simulate reboot` : la détection n'est pas à relancer). Une erreur d'écriture, quelle qu'elle soit, est journalisée au plus une fois par minute et n'arrête jamais la détection.
- **`--print`** (banc, essais sans base) : mode fixé à Sieste, sensibilité de `--sensitivity`, aucun fichier, comme avant.

## Configuration & Utilisation

Réglages de la chaîne (`DetectionConfig` et constantes, valeurs actuelles) :

| Réglage | Défaut | Effet |
|---|---|---|
| `DetectionConfig.gate_margin_db` | 3,0 dB | Écart au bruit de fond qui fait tourner YAMNet |
| `DetectionConfig.n` | 6 | Tranches récentes regardées par la fenêtre glissante |
| `DetectionConfig.k` | 3 | Tranches positives nécessaires pour décider |
| `DetectionConfig.sensitivity` | `medium` | Choisit le seuil de chaque catégorie (`thresholds_for`) ; la sensibilité de l'app l'emporte dès qu'elle est lue (sans `--print`) |
| `DetectionConfig.pause_s` | 60 s | Pause anti-rafale, pour les pleurs comme pour le filet ; la pause de l'app (30 à 600 s) l'emporte dès qu'elle est lue |
| `CRY_THRESHOLDS` | faible 0,5, moyenne 0,5, forte 0,4 | Score à partir duquel une tranche compte comme pleur ; jamais au-dessus de 0,5, réglé au banc pour ne manquer aucun pleur long |
| `OTHER_THRESHOLDS` | faible 0,7, moyenne 0,5, forte 0,3 | Score à partir duquel une tranche compte comme gémissement, babillage ou rire |
| `YAMNET_NAMES` | pleur : « Baby cry, infant cry » et « Crying, sobbing » ; « Whimper », « Babbling », « Baby laughter », « Screaming » | Catégories YAMNet retenues ; le score d'une catégorie est le plus haut de son groupe |
| `ScreamNet(score_threshold)` | 0,5 | Score « Screaming » qui déclenche le filet |
| `HighPass(cutoff_hz, order)` | 80 Hz, ordre 2 | Filtre avant la mesure du niveau |
| `NoiseFloor(warmup_s, rise_db_per_s, fall_tau_s)` | 10 s, 0,1 dB/s, 2 s | Mise en route, montée et descente du bruit de fond |
| `MicHealth(silent_db, silent_after_s)` | -100 dBFS, 10 s | Seuil et durée du micro muet |

Le service en ligne de commande, dans `backend/` :

| Option | Défaut | Effet |
|---|---|---|
| `--wav PATH` ou `--alsa DEVICE` | obligatoire, l'un ou l'autre | Fichier son à lire, ou périphérique ALSA à écouter (`micro` sur le Pi) |
| `--loop` | non | Relit le fichier en boucle |
| `--realtime` | non | Avec `--wav` seulement : lit le fichier au rythme réel, comme un micro, au lieu d'aller aussi vite que le processeur (la simulation du lot 4 en a besoin pour un micro `ok`) |
| `--print` | non | Écrit les alertes en JSON sur la sortie standard, sans base ni Django, au lieu de les mettre dans la file des notifications |
| `--sensitivity` | `medium` | `low`, `medium` ou `high` ; ne vaut que pour `--print`, ou tant que les réglages de l'app ne sont pas lus |
| `--models-dir PATH` | `backend/models` | Dossier de `models.toml` et du modèle |

Sans `--print`, le mode et les réglages viennent de la base (voir « Le mode, les réglages et l'état en direct ») ; avec `--print`, le mode est fixé à Sieste. Au premier lancement, le modèle YAMNet (environ 4 Mo, Apache 2.0) est téléchargé depuis l'adresse de `backend/models/models.toml`, dans un fichier `.part` vérifié par son empreinte SHA-256 avant d'être renommé ; un modèle déjà présent est vérifié à chaque démarrage, et refusé s'il a changé. Le fichier `backend/models/yamnet.tflite` est ignoré par Git, et `just deploy` ne l'écrase pas sur le Pi.

Exemple réel, sur un fichier de 10 s de silence suivies de 9 s de pleurs :

```bash
cd backend
uv run python -m marmotte.detection --wav sieste.flac --print
```

```json
{"id": "09adca2a-5ab5-40de-8b2c-60fb446f7b2c", "kind": "cry", "at": "2026-11-25T16:52:22.852403+00:00", "offset_s": 11.7, "via_scream_net": false}
```

Le journal (sortie d'erreur) donne toutes les 10 s : `level -45.0 dBFS, floor -54.2 dBFS, mic silent: False, last alert: None`. Sur le Pi : `uv run python -m marmotte.detection --alsa micro` (il faut `libportaudio2`). Essai du 2026-11-26 avec des pleurs joués au téléphone : `docs/plans/resultats-tests-prealables.md`, section « Essai du micro avec des pleurs ».

*Amendé le 2026-12-26 (lot 9)* : sur un Pi préparé, c'est le service `marmotte-detection` qui lance cette commande ; l'arrêter (`systemctl stop marmotte-detection`) avant de la lancer à la main. Journal : `journalctl -u marmotte-detection -f`.

### Banc d'essai

Le banc (`backend/bench/`) contient 127 sons Freesound sous licence CC0 ou CC BY, convertis en FLAC mono 16 kHz, listés dans `manifest.toml` avec leur catégorie et, pour les pleurs, les segments de chaque épisode ; `CREDITS.md` les crédite avec un lien vers leur licence.

```bash
cd backend
uv run python -m marmotte.detection.bench run            # rapport, code de sortie 1 si le garde-fou échoue
uv run python -m marmotte.detection.bench run --sensitivity high   # low, medium (par défaut) ou high
uv run python -m marmotte.detection.bench run --local    # ajoute backend/bench/local/manifest.toml, ignoré par Git
uv run python -m marmotte.detection.bench prepare telechargement.mp3 --label cry \
    --source https://freesound.org/s/12345/ --author quelqu_un --license CC0-1.0 \
    --segments "0.5:14.2" --title "Titre du son"
```

`prepare` refuse toute licence autre que CC0 1.0, CC BY 3.0 ou CC BY 4.0, convertit le son, puis l'ajoute au manifeste et aux crédits. Le banc local sert aux enregistrements non libres (vidéos, enregistrements du bébé) : sa licence n'est pas contrôlée, et il reste hors de Git.

`run` rejoue chaque son de bébé entre 15 s de pièce calme et 5 s de fin, sans pause anti-rafale, puis 6 h de bruits de fond enchaînés dans un ordre et à un gain (±6 dB) tirés au sort (graine 42). Un pleur long (plus de 8 s) est signalé si une alerte part dans les 8 s qui suivent son début. Le rapport donne les pleurs longs manqués, les fausses alertes par 2 h, la part de sons signalés par catégorie, l'objectif D81 (« met » ou « NOT met ») et le garde-fou de la CI.

**Garde-fou de la CI** (P67) : la fusion est refusée si un pleur long est manqué, ou si les fausses alertes dépassent `MAX_FALSE_ALERTS_PER_2H` (1,34 par 2 h, soit le niveau mesuré au réglage du lot 2). Les sensibilités faible et forte rejouent aussi les sons de bébé (sans les bruits de fond, environ 20 s chacune) : aucune ne doit manquer un pleur long. Le job `detection` de `.github/workflows/ci.yml` lance `pytest -m "model or bench"` sur x86 et ARM quand la détection, le banc, le modèle, les dépendances ou les réglages de Python changent ; le modèle est gardé en cache selon l'empreinte de `models.toml`.

## Points d'attention

- **L'objectif D81 est tenu depuis son amendement du 2026-11-26** (au plus deux fausses alertes par 2 h, au lieu d'une) : 4 fausses alertes en 6 h de fonds, soit 1,33 par 2 h, toutes dues à une porte qui grince que YAMNet note 0,96 « pleur de bébé ». L'auteur l'accepte : elle peut signaler que quelqu'un entre dans la pièce. Aucun réglage essayé ne tenait à la fois 0 pleur manqué et 1 fausse alerte par 2 h ; si YAMNet ne suffit pas en conditions réelles, la piste est EfficientAT (`docs/pistes/efficientat.md`). Le seuil de 0,5 tombe pile sur un des niveaux de score de YAMNet, et la marge du garde-fou est nulle.
- **La sensibilité ne monte jamais le seuil des pleurs** (décision de l'auteur, 2026-11-26) : faible et moyenne le gardent à 0,5, forte le baisse à 0,4 ; elle règle surtout les gémissements, babillages et rires. Aucune sensibilité ne manque un pleur long du banc, et toutes donnent 1,33 fausse alerte par 2 h (la porte). Faible signale 60 % des gémissements, 40 % des babillages et 30 % des rires ; forte, tous les pleurs du banc (même `cry-393769`), 80 %, 70 % et 90 %. À 0,3 pour les pleurs, forte passait à 2,66 fausses alertes par 2 h (un chat).
- **Le filet ne rattrape plus un cri que YAMNet ne reconnaît pas** (2 cris sur 8 du banc : un bébé de 4 mois pris pour un chien, un enfant excité qui court).
- **Un pleur court peut passer** : `cry-393769` (6 s) ne donne aucune alerte ; seuls les pleurs de plus de 8 s sont garantis.
- **Un pleur faible mêlé à une musique douce passe** : sur le Pi, un pleur joué moins fort par un téléphone à environ 1,5 m, avec une musique douce, ne déclenche aucune alerte, en sensibilité moyenne comme forte. Limite acceptée pour la V1 (décision de l'auteur, 2026-11-26) : un haut-parleur de téléphone est bien plus faible qu'un vrai bébé. À revoir avec des essais en conditions réelles ; le banc ne contient aucun pleur mêlé à une musique.
- **Un son continu peu au-dessus du bruit de fond s'y fond** : 6 dB au-dessus d'une musique, le modèle cesse de tourner après environ 30 s, d'où une seule alerte sur 2 minutes. Les vrais pleurs, entrecoupés de respirations, devraient l'éviter ; à vérifier avec des enregistrements réels.
- **Mesures faites sur PC (x86)** ; le job ARM de la CI dira si le modèle se comporte pareil sur l'architecture du Pi.
- **Le micro demande PortAudio** : `sounddevice` n'est importé qu'à l'ouverture d'`AlsaSource`, pour que le reste tourne sans `libportaudio2` (CI, PC). Si le périphérique ALSA se bloque, la lecture attend sans fin : depuis le lot 10, chaque pas de son est un signe de vie, et systemd relance après 15 s sans lui le service `marmotte-detection` (`docs/features/surveillance.md`). Une détection arrêtée ou instable est notifiée. Lancée à la main, elle n'a pas ce chien de garde.
- **Les alertes passent par la file des notifications** (lot 3) : sans `--print`, la détection a besoin du `.env` et de la base, et attend jusqu'à 15 s à l'arrêt que ses alertes soient envoyées. Voir `docs/features/notifications.md`.
- **La détection n'alerte qu'en Sieste, et le mode vient du web** (lot 4) : après un redémarrage, tant que le web n'a pas fait le démarrage, elle écoute en `starting` (aucune alerte) jusqu'au repli de 2 min 30, qui la remet seule en Sieste si une Sieste était en service. Un test du micro avec un bruit lancé dans les premières dizaines de secondes d'écoute peut échouer : le bruit de fond n'est pas encore descendu (voir `docs/features/modes-et-etat.md`).

## Tests & Vérification

```bash
cd backend
uv run pytest marmotte/detection/tests -m "not hardware and not model and not bench"   # comme la CI de base, environ 50 s
uv run pytest -m "model or bench"                                                     # vrai YAMNet et banc complet, environ 2 min 20 sur PC
uv run pytest marmotte/detection/tests/test_audio.py -m hardware                      # sur le Pi seulement
```

Les tests de la chaîne utilisent de faux classifieurs (`marmotte/detection/tests/fakes.py`) : on vérifie la décision sans le modèle. Les tests marqués `model` font tourner le vrai YAMNet (classification de l'extrait de pleur, porte qui claque, fête dès le démarrage, ligne de commande) ; `bench` rejoue le banc complet.

Les tests du lot 4 : `test_mode_reader.py` (instantané gardé quand la base échoue, mode `sieste` sans instantané, fin du compte à rebours sans relecture ; avec le marqueur `model`, la détection suit un mode `silent` et écrit son fichier), `test_reconfigure.py` (la fenêtre glissante survit à un changement de sensibilité, la nouvelle pause vaut pour l'alerte suivante), `test_live_writer.py` (fichier, historique de 6 s, repart de zéro à un nouveau démarrage, erreur d'écriture sans exception) et `test_paced_source.py` (`--realtime`).

Recette à la main : créer un fichier de 10 s de silence suivies d'un pleur, le passer à `python -m marmotte.detection --wav … --print` et vérifier qu'une ligne `"kind": "cry"` sort, avec un `offset_s` dans les 8 s qui suivent le début du pleur.

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/common/enums.py` | `Mode`, `Service`, `SoundClass`, `Sensitivity`, partagés par les services |
| `backend/marmotte/detection/types.py` | Formats : 16 kHz, pas, tranche, `AlertEvent` |
| `backend/marmotte/detection/audio.py` | Sources : tableau, fichier son, micro ALSA, `PacedSource` (rythme réel) ; conversion en mono 16 kHz |
| `backend/marmotte/detection/level.py` | Filtre passe-haut, niveau, bruit de fond, santé du micro |
| `backend/marmotte/detection/classifier.py` | Interface `Classifier`, `YamnetClassifier`, catégories retenues |
| `backend/marmotte/detection/model_files.py` | Téléchargement et vérification du modèle |
| `backend/marmotte/detection/decision.py` | Seuils, fenêtre glissante, filet, anti-rafale |
| `backend/marmotte/detection/pipeline.py` | `DetectionConfig`, `DetectionPipeline`, statistiques |
| `backend/marmotte/detection/service.py`, `sinks.py`, `__main__.py` | Boucle du service (`run`, avec `before_chunk` et `on_hop`), sortie JSON, ligne de commande |
| `backend/marmotte/detection/mode_reader.py` | `ModeReader` : mode et réglages de la base, en mémoire (lot 4) |
| `backend/marmotte/detection/live_writer.py`, `backend/marmotte/common/live_status.py` | `LiveStatusWriter` et format du fichier en direct (lot 4) |
| `backend/marmotte/detection/queue_sink.py`, `last_resort.py` | Alertes dans la file d'envoi, filet de la détection, dernier recours (lot 3) |
| `backend/marmotte/detection/bench/` | Manifeste, préparation des sons, rejeu et garde-fou du banc |
| `backend/bench/` | Sons du banc, `manifest.toml`, `CREDITS.md` |
| `backend/models/models.toml` | Adresse, empreinte et licence du modèle |
| `.github/workflows/ci.yml` | Job `detection` (banc sur x86 et ARM) |

## Références

- Issue #4 (lot 2) et son plan : `docs/plans/2026-11-19-lot-2-detection.md` ; issue #6 (lot 4), qui branche le vrai mode : `docs/plans/2026-11-30-lot-4-web-socle.md`.
- Décisions et propositions : D23, D24, D25, D62, D81, D82, D95, D100 à D108 (le mode), P10, P11, P12, P13, P16, P17, P67, P73.
- Voir aussi : `docs/technique/choix-techniques-et-architecture.md` (§ 8), `docs/fonctionnel/specs-fonctionnelles.md` (F-20, F-21), `docs/plans/resultats-tests-prealables.md` (« Banc de détection (lot 2) »), `docs/features/modes-et-etat.md`, `backend/bench/CREDITS.md`.
