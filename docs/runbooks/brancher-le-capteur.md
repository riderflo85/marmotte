# Procédure : brancher le capteur de température et d'humidité

Dernière vérification : 2026-12-28 · fe65a71

## Résumé

Cette procédure branche le capteur SHT31-D au Pi avec quatre fils, puis vérifie qu'il donne une température et une humidité. Compter une demi-heure.

**Rejouée sur le Pi de dev par l'auteur le 2026-12-28**, sauf la comparaison avec un thermomètre et l'annulation.

> **Attention : Pi éteint ET débranché de sa prise pendant tout le câblage.** Un fil posé à côté peut détruire le Pi ou le capteur. Les broches **2 et 4** portent 5 V : ne jamais y mettre un fil du capteur.

## Prérequis

- [ ] Personne ne compte sur les alertes pendant l'essai : pas de Sieste ni de Surveillance en cours.
- [ ] Le Pi de dev répond en SSH (`marmotte-dev.local`), le dépôt est sur la branche du lot 10 sur le PC.
- [ ] Le capteur SHT31-D, broches soudées, et **quatre fils Dupont femelle-femelle** de 30 à 50 cm, de quatre couleurs si possible.
- [ ] Une bonne lumière, et un thermomètre pour comparer.

## Vue d'ensemble

```mermaid
flowchart LR
    subgraph Capteur["Capteur SHT31-D"]
        VIN["VIN"]
        GND["GND"]
        SDA["SDA"]
        SCL["SCL"]
    end
    subgraph Pi["Pi 4, rangée intérieure"]
        P17["broche 17<br/>3,3 V"]
        P9["broche 9<br/>masse"]
        P3["broche 3<br/>GPIO 2"]
        P5["broche 5<br/>GPIO 3"]
    end
    VIN --- P17
    GND --- P9
    SDA --- P3
    SCL --- P5
```

*Les quatre fils. Les autres broches du capteur (AD ou ADR, AL ou ALERT) restent libres.*

Les broches du Pi, vues de dessus, **la carte microSD en haut**. Les numéros impairs sont vers l'intérieur de la carte, les pairs au bord.

```text
        intérieur de la carte    |    bord de la carte
   ------------------------------+------------------------------
    micro (3,3 V)            1   |   2    5 V : JAMAIS le capteur
    >>> SDA du capteur       3   |   4    5 V : JAMAIS le capteur
    >>> SCL du capteur       5   |   6    micro (masse)
    libre                    7   |   8    libre
    >>> GND du capteur       9   |  10    libre
    filtre de la caméra     11   |  12    micro
    bouton                  13   |  14    bouton (masse)
    libre                   15   |  16    libre
    >>> VIN du capteur      17   |  18    libre
    ...                          |
    masse de secours        25   |  26    libre
    ...                          |
    micro                   35   |  36    réservée (carte son)
    libre                   37   |  38    micro
    micro (L/R, masse)      39   |  40    réservée (carte son)
```

*Les fils à ajouter (`>>>`) et ceux qui doivent déjà être en place. Les ventilateurs du boîtier, débranchés sur le Pi de dev, auraient aussi les leurs.*

## Étapes

```mermaid
flowchart TD
    A["1. Préparer le Pi<br/>depuis le PC"] --> B["2. Éteindre et débrancher"]
    B --> C{"3. Broches 3, 5 et 17<br/>libres ?"}
    C -- non --> X["S'arrêter et noter<br/>ce qui s'y trouve"]
    C -- oui --> D["4. Brancher les 4 fils"]
    D --> E["5. Relire chaque fil"]
    E --> F["6. Rallumer et lire"]
```

*Le câblage se fait entre les étapes 2 et 5, sans courant.*

1. **Préparer le Pi**, depuis la racine du dépôt sur le PC. Sur un Pi où les trois services tournent déjà, `just deploy` d'abord : les unités du lot 10 attendent un signe de vie que l'ancien code ne donne pas.

   ```bash
   just deploy        # Node dans le shell
   just prepare-pi
   ```

   Attendu : `dtparam=i2c_arm=on` et `dtoverlay=i2c-sensor,sht3x` ajoutées à `/boot/firmware/config.txt`, et « redémarrage nécessaire ». Ne pas redémarrer : l'étape 2 éteint le Pi.

2. **Éteindre, puis débrancher** :

   ```bash
   ssh -t -i ~/.ssh/id_ed25519_raspi marmotte-dev.local sudo poweroff
   ```

   Attendre que la LED verte ne clignote plus (une dizaine de secondes), puis **débrancher la prise du Pi**. Vérifier que la LED rouge est éteinte.

3. **Comparer les fils en place avec le schéma**, avant de toucher à quoi que ce soit. Prendre une photo.
   - Micro : 1, 6, 12, 35, 38 et 39. Filtre de la caméra : 11. Bouton : 13 et 14.
   - Se repérer par le fil **WS** du micro : il arrive sur la rangée intérieure, troisième en partant des prises USB. S'il est ailleurs, la carte est tenue dans l'autre sens.
   - **Ventilateurs du boîtier** : s'ils prennent leur courant sur ces broches, c'est sans doute sur la 2 ou la 4 et une masse. Noter lesquelles et **les laisser en place**.
   - Si la **broche 9** est prise, par un fil du micro ou d'un ventilateur, la laisser et mettre le GND du capteur sur une autre masse libre de la même rangée : la **25** (la treizième).
   - Les broches **3, 5 et 17** doivent être libres. Sinon, **s'arrêter** et noter ce qui s'y trouve.

4. **Brancher les quatre fils**, d'abord côté capteur, puis côté Pi, dans cet ordre. **Lire le nom écrit à côté de chaque broche du capteur** : leur ordre change d'un modèle à l'autre.

   | Ordre | Capteur | Broche du Pi | Repère |
   |---|---|---|---|
   | 1 | GND | **9** (prise : **25**, étape 3) | cinquième de la rangée intérieure, juste avant le fil du filtre (11) |
   | 2 | SDA | **3** | deuxième de la rangée intérieure, juste après le micro (1) |
   | 3 | SCL | **5** | troisième de la rangée intérieure |
   | 4 | VIN | **17** | neuvième de la rangée intérieure, deux après le bouton (13) |

5. **Relire avant de rallumer** :
   - [ ] **aucun fil du capteur** sur les broches **2 et 4** ;
   - [ ] VIN va à la broche **17**, GND à la broche **9** (ou à l'autre masse choisie), et pas l'inverse ;
   - [ ] SDA va à la broche **3**, SCL à la broche **5** ;
   - [ ] les quatre fils sont enfoncés, et aucun métal ne touche le voisin ;
   - [ ] les fils du micro, du filtre, du bouton et des ventilateurs n'ont pas bougé (comparer avec la photo) ;
   - [ ] le capteur n'est posé sur rien de métallique.

6. **Rallumer**, attendre deux minutes, puis lire sur le Pi :

   ```bash
   for d in /sys/class/hwmon/hwmon*; do
     [ "$(cat "$d/name")" = sht3x ] && cat "$d/temp1_input" "$d/humidity1_input"
   done
   ```

   Attendu : deux nombres, en millièmes. Par exemple `19412` puis `48230` : 19,4 °C et 48 %.

## Vérification

- [ ] La température est à 2 °C près celle du thermomètre, posé à côté du capteur.
- [ ] Souffler doucement sur le capteur fait monter l'humidité en quelques secondes.
- [ ] **Le micro entend toujours** : ouvrir le live, parler près du micro et s'entendre. `arecord -l` ne suffit pas : la carte son s'affiche même avec un fil du micro débranché.
- [ ] L'image du live marche ; les ventilateurs tournent, s'ils sont branchés.

| Ce qui se passe | Que faire |
|---|---|
| Le Pi ne démarre pas, une odeur, un composant brûlant | **Débrancher la prise tout de suite**, retirer les quatre fils, puis rallumer sans eux |
| Rien ne s'affiche à l'étape 6 | `journalctl -k \| grep -i -e sht3x -e i2c`, puis éteindre et débrancher. Vérifier **d'abord VIN et GND** : inversés, ils peuvent détruire le capteur. Puis SDA et SCL : inversés, ils n'abîment rien |
| `-45000` et `0`, ou une erreur d'entrée-sortie (« Remote I/O error ») | Le capteur ne répond plus : éteindre, débrancher, enfoncer les quatre fils |
| Toujours rien | Éteindre, débrancher, revoir les soudures. Certaines cartes sont à l'adresse 0x45 : la ligne devient `dtoverlay=i2c-sensor,sht3x,addr=0x45`, dans `config.txt` **et** dans `BOOT_LINES` de `system/prepare-pi.sh`, sinon le prochain `just prepare-pi` remet l'ancienne |
| Plus de son dans le live, mais `arecord -l` montre la carte son | Un fil du micro a bougé : éteindre, débrancher, comparer avec la photo |
| `arecord -l` ne montre plus de carte son | Une ligne de `/boot/firmware/config.txt` : `dtparam=i2s=on` et `dtoverlay=googlevoicehat-soundcard` doivent y être |

## Rollback / Annulation

Éteindre et débrancher le Pi, puis retirer les quatre fils. Les deux lignes de `config.txt` peuvent rester : sans capteur, elles ne servent à rien et ne gênent rien. Pour les enlever, les supprimer dans `/boot/firmware/config.txt` (`sudo nano`), puis redémarrer ; le prochain `just prepare-pi` les remet.

Ensuite, refaire l'essai du son dans le live : un fil du micro a pu bouger.

## Points d'attention

- **3,3 V, jamais 5 V.** La carte du capteur accepte souvent 5 V, mais elle renverrait alors cette tension sur SDA et SCL, que le Pi ne supporte pas.
- **Ne pas brancher ni débrancher un fil sous tension.** Le seul essai qui le fait (plan du lot 10, tâche 1, question 2) retire le fil VIN **du côté du Pi**, pour que son bout libre ne porte plus de courant, puis le remet sur la **17** (rangée intérieure), **jamais sur la rangée du bord** : sur la 2 ou la 4, le 5 V arriverait au Pi par SDA et SCL.
- Un capteur branché après le démarrage n'est pas vu : redémarrer.
- Garder le capteur loin du Pi, qui chauffe : collé à lui, il mesurerait trop haut.

## Références

- Issue #12, plan `docs/plans/2026-12-28-lot-10-capteur-surveillance.md` (tâche 1) et sa conception.
- Câblage du bouton : `docs/runbooks/tester-l-appairage.md`. Du micro : `docs/plans/2026-11-19-lot-0-preparation.md` (tâche 5). Du filtre : `docs/plans/resultats-tests-prealables.md`.
- Résultats de la tâche 1 : `docs/plans/resultats-tests-prealables.md`, section « Lot 10 ».
