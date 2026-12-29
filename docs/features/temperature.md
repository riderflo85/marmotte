# Fonction : la température et l'humidité

Dernière vérification : 2026-12-29 · 63f70e7

> **État** : écrit d'après le code de la branche `feat/12-sensor-and-monitoring` (lot 10, pas encore fusionnée). Le capteur est branché sur le Pi (`docs/runbooks/brancher-le-capteur.md`). Le 2026-12-29, sur le Pi : test `hardware` réussi, valeurs, « Capteur indisponible » après une coupure de la ligne de données, retour des valeurs et correction saisie sur l'iPhone. L'avertissement de chaleur n'y a jamais été vu. **L'exactitude du capteur n'a pas été comparée à un thermomètre.**

## Résumé

Le babyphone mesure la température et l'humidité de la chambre avec un SHT31-D, et la température de sa propre puce. L'app montre les deux premières en couleurs, sur l'écran d'état et sur le live, avec une correction réglable. Elle avertit quand le babyphone chauffe trop.

## Contexte

Les parents veulent voir la température avant de coucher le bébé et pendant la sieste (F-38 à F-41). La mesure tourne donc tout le temps, pas seulement en service. Rien n'est gardé : ni courbe, ni historique, ni alerte de température.

## Architecture

```mermaid
flowchart TD
    subgraph Pi["Raspberry Pi"]
        SHT["SHT31-D<br/>I2C, adresse 0x44"]
        DRV["pilote sht3x<br/>/sys/class/hwmon"]
        CHIP["puce<br/>/sys/class/thermal"]
        subgraph WEB["marmotte-web"]
            CW["ClimateWatcher<br/>toutes les 55 s"]
            ST["état : correction<br/>et couleurs"]
        end
    end
    APP["App des parents"]
    SHT --> DRV
    DRV --> CW
    CHIP --> CW
    CW --> ST
    ST --> APP
```

*Le noyau lit le capteur, le web lit des fichiers, l'app n'affiche que ce qu'on lui donne.*

Branchement : `docs/runbooks/brancher-le-capteur.md`. `system/prepare-pi.sh` pose `dtparam=i2c_arm=on` et `dtoverlay=i2c-sensor,sht3x` dans `config.txt`. Le dossier `hwmon` est cherché par son nom (`sht3x`) à chaque lecture, car son numéro change d'un démarrage à l'autre.

## Flux / Comportement

### La mesure et son âge

```mermaid
sequenceDiagram
    participant W as ClimateWatcher
    participant S as Capteur
    participant A as App
    loop toutes les 55 s
        W->>S: lit les fichiers
        S-->>W: valeur, ou rien
    end
    W->>A: dernière bonne mesure et son âge
```

*Une mesure ratée laisse vieillir la précédente.*

- Une mesure toutes les **55 s** (`CLIMATE_POLL_S`), dès le démarrage du web, sur l'instance qui tient le verrou de la boucle.
- La dernière bonne mesure vaut **120 s** (`MEASURE_MAX_AGE_S`). Ensuite, ou sans aucune, l'état ne donne rien : « Capteur indisponible » en gris sur l'écran d'état et dans les Réglages, rien sur le live. Ni notification ni relance.
- Une valeur impossible (hors de −40 à 125 °C, humidité à 0 % ou moins, au-delà de 100 %) rate la mesure **entière**. Une ligne de données coupée peut se lire −45 °C et 0 %, sans erreur du pilote.
- Le journal du web dit `The room sensor gives no reading` quand elle se perd (même chose pour `sensor of the chip`).
- L'app reçoit l'âge, pas l'heure : « mesuré à 14:32 » est calculé avec l'horloge du téléphone.

### Les couleurs et la correction

La correction (`temperature_offset_c`, de −5 à +5 °C) s'ajoute à la température, puis le babyphone arrondit (au dixième, l'humidité à l'unité) et choisit la couleur de la valeur affichée. L'app ne juge rien. L'humidité n'est pas corrigée.

| | ● vert, « idéal » | ▲ jaune, « acceptable » | ⚠ orange, « à corriger » |
|---|---|---|---|
| Température | 18,0 à 20,0 °C | 16,0 à 17,9 et 20,1 à 22,0 °C | sous 16,0 ou au-dessus de 22,0 °C |
| Humidité | 40 à 60 % | 30 à 39 et 61 à 70 % | sous 30 ou au-dessus de 70 % |

La marque double la couleur (NF-09) ; le mot est lu par les lecteurs d'écran.

La correction se règle dans les Réglages : « Correction de la température (en °C) », une décimale au plus, virgule ou point, avec la « Température affichée : … » à côté pour comparer avec un thermomètre. Elle agit tout de suite, sans attendre la mesure suivante.

### La température du babyphone

La puce est lue au même rythme dans `/sys/class/thermal/thermal_zone0/temp`, sans capteur et sans correction, arrondie au degré. L'écran d'état la montre en petit, « Babyphone : 52 °C ». À partir de **80 °C** (le Pi ralentit), un avertissement la remplace : « Le babyphone chauffe trop », avec « 82 °C : il ralentit. Dégage ses aérations et éloigne-le de toute source de chaleur. ». Elle n'est jamais sur le live, et rien ne s'affiche sans mesure.

## Configuration & Utilisation

| Réglage | Défaut | Effet |
|---|---|---|
| `temperature_offset_c` (`PATCH /api/preferences`) | 0,0 | Correction, de −5 à +5 °C |

`GET /api/state` porte `climate` (`temperature_c`, `temperature_level`, `humidity`, `humidity_level`, `age_s`, tous `null` sans mesure récente) et `board` (`temperature_c`, `hot`).

Sur le PC (`MARMOTTE_SIMULATION=true`), dans `backend/` ; la simulation est relue toutes les secondes :

```bash
uv run python manage.py simulate climate 21.5 75   # température et humidité
uv run python manage.py simulate climate none      # pas de capteur
uv run python manage.py simulate board 82          # la puce
```

Au départ : 19,4 °C, 48 %, puce à 52 °C. « Capteur indisponible » apparaît 120 s après `climate none`.

## Points d'attention

- **Un capteur branché après le démarrage n'est pas vu** : redémarrer.
- **Le pilote ne vérifie pas la somme de contrôle** : une valeur fausse mais plausible peut s'afficher jusqu'à la mesure suivante.
- **Un capteur débranché** montre ses dernières valeurs jusqu'à 2 min.
- **La chaleur du Pi fausse la mesure** si le capteur en est près : la correction sert à cela.

## Tests & Vérification

```bash
cd backend && uv run pytest marmotte/climate -m "not hardware"
cd backend && uv run pytest -m hardware marmotte/climate    # sur le Pi, capteur branché ; réussi le 2026-12-29
```

## Fichiers clés

| Chemin | Rôle |
|---|---|
| `backend/marmotte/climate/utils/sensor.py`, `simulated.py` | Lecture réelle et simulée |
| `backend/marmotte/climate/utils/watcher.py` | La tâche de mesure |
| `backend/marmotte/climate/utils/levels.py` | Seuils des couleurs et de la puce |
| `backend/marmotte/status/utils/state.py` | Correction, arrondi, `ClimateOut`, `BoardOut` |
| `frontend/src/components/ClimateLine.tsx`, `StatusScreen.tsx`, `SettingsScreen.tsx` | L'affichage et le réglage |

## Références

- Issue #12. Exigences : F-38 à F-41.
- Voir aussi : `docs/runbooks/brancher-le-capteur.md`, `docs/features/surveillance.md`, `docs/plans/2026-12-28-lot-10-capteur-surveillance-design.md`, `docs/plans/resultats-tests-prealables.md` (« Lot 10 »).
