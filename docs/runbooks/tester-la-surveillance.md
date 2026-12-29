# Procédure : essayer la surveillance et la température (sur le PC, puis sur le Pi)

Dernière vérification : 2026-12-29 · 63f70e7

> **Partie A (PC)** : les commandes `simulate` et les écrans ont été suivis sur un Mac le 2026-12-28, sans go2rtc ni détection, avec l'app construite (`npm run preview`). La suite telle qu'écrite ici (`just web`, `npm run dev`, service des notifications) est **non rejouée ici**.
>
> **Partie B (Pi)** : points 1 à 8 rejoués le 2026-12-29, avec le déploiement et les contrôles, sur un partage de connexion en 5 GHz (sans box). Le **point 9 est non rejoué**, comme les commandes d'annulation de secours (`systemctl revert`, `kill -CONT`, `pkill -CONT`).
>
> **Partie C (Pi)** : seule l'étape 11 (dix relances de go2rtc, puis passage à la demande et retour) a été rejouée. Les étapes 12 à 17 sont **non rejouées ici**. Restent aussi à essayer : « Caméra en panne », « Caméra rétablie » et le pleur entendu par le vrai micro, service des notifications arrêté.
>
> Résultats : `docs/plans/resultats-tests-prealables.md`, « Lot 10 ».

## Résumé

La partie A montre sur le PC ce que l'app dit d'une panne, du climat, de l'heure et de l'internet. La partie B est le livrable sur le Pi, en neuf points ; la partie C, les essais plus longs. Fonctionnement : `docs/features/surveillance.md`, `docs/features/temperature.md`.

## Prérequis

- [ ] PC : `backend/.env` avec `MARMOTTE_SIMULATION=true`, `MARMOTTE_APP_URL=http://localhost:4173` et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example` (sans lui, le web, qui remplace le service des notifications arrêté, écrit une erreur chaque minute) ; `uv sync`, `uv run python manage.py migrate` (dans `backend/`) ; `npm ci` (dans `frontend/`, après `nvm use`) ; un nid et un navigateur appairé (`docs/features/appairage.md`).
- [ ] Pi : préparé, avec le capteur branché (`docs/runbooks/brancher-le-capteur.md`) et le profil `marmotte-setup` ; le dépôt sur la branche du lot 10.
- [ ] Un iPhone appairé, destinataire des alertes, et l'accès à la box.
- [ ] Personne ne compte sur les alertes pendant les essais.

## Vue d'ensemble

```mermaid
flowchart TD
    PC["PC<br/>just deploy, just prepare-pi"]
    subgraph Pi["Raspberry Pi"]
        DET["détection"]
        NOT["notifications"]
        WEB["web"]
        G2["go2rtc et caméra"]
    end
    TEL["iPhone<br/>Sieste, live ouvert"]
    BOX["Box"]
    PC -- "SSH" --> Pi
    Pi --- BOX
    TEL --- BOX
```

*On casse par SSH, on regarde sur le téléphone.*

## Étapes

```mermaid
flowchart TD
    A["A. Simulation sur le PC"] --> D["Déployer : just deploy<br/>puis just prepare-pi"]
    D --> C{"Services actifs,<br/>NRestarts à 0 ?"}
    C -- non --> J["Lire le journal"]
    C -- oui --> B["B. Les neuf points"]
    B --> L["C. Essais plus longs"]
```

*L'ordre des parties.*

### Partie A : sur le PC

Sur le PC, on voit les textes et les écrans. On ne voit **pas** : le chien de garde, la relance de go2rtc (seulement journalisée), un vrai redémarrage, la détection sur un Mac Intel.

1. **Lancer**, dans deux terminaux : `just web`, puis `cd frontend && nvm use && npm run dev` (app sur `http://localhost:5173/`). Sans `just go2rtc`, la caméra est en panne et le démarrage simulé attend 2 min.

   Attendu : après le démarrage, « IA : arrêtée », puis « La détection est en panne. », « Envoi des notifications en panne » et « Redémarrer le babyphone » (ni détection ni service de notifications lancés).

2. **Le climat** (dans `backend/`) :

   ```bash
   uv run python manage.py simulate show
   uv run python manage.py simulate climate 21.5 75
   uv run python manage.py simulate climate 24 35
   uv run python manage.py simulate climate none
   uv run python manage.py simulate board 82
   ```

   Attendu : les marques et les couleurs suivent aussitôt, sur l'état et sur le live ; « Capteur indisponible » 2 min après `none` ; « Le babyphone chauffe trop » à 82. Remettre : `simulate climate 19.4 48`, `simulate board 52`.

3. **La correction** : Réglages, taper `-2` puis `-1,5`. Attendu : « Enregistré. » et la température affichée change tout de suite. Remettre `0`.

4. **L'heure** : `simulate clock unsynced`. Attendu : « Le babyphone n'est pas encore à l'heure ». Puis `simulate clock synced`.

5. **Sans internet** :

   ```bash
   uv run python manage.py simulate cable unplugged
   uv run python manage.py simulate wifi-internet off
   ```

   Attendu après 60 à 90 s : « Réseau : sans internet » et « Le babyphone n'a pas internet. ». Remettre : `simulate wifi-internet on`, `simulate cable online` ; retour en 30 s environ.

6. **Redémarrer** : toucher le bouton, confirmer. Attendu : un démarrage simulé. « Le babyphone redémarre… » ne dure qu'un instant en simulation ; en Surveillance il peut rester 3 min, rien ne coupant le flux (lu dans le code, non essayé).

7. **Un message de panne** (non rejoué ici) : avec un destinataire factice (`docs/features/modes-et-etat.md`, « Parcours du livrable »), lancer la Surveillance sans détection. Attendu : dans le terminal du web, `Failure notice queued: kind=detection_failed`.

### Partie B : sur le Pi

8. **Déployer**, depuis le PC, **dans cet ordre** :

   ```bash
   just deploy
   just prepare-pi
   ```

   L'inverse installerait les unités `Type=notify` sur l'ancien code, qui ne dit jamais qu'il est prêt : systemd le tuerait toutes les 5 min. `just prepare-pi` pose les unités et la règle polkit ; redémarrer s'il le demande (`ssh … sudo reboot`). `just deploy` peut avertir après 90 s si beaucoup d'envois attendent ou si le DNS ne répond pas.

9. **Contrôler**, sur le Pi (`ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local`), 10 min après :

   ```bash
   for s in web detection notifications; do systemctl show -p Id -p ActiveState -p Type -p WatchdogUSec -p NRestarts marmotte-$s; done
   cd ~/marmotte/backend && uv run pytest -m hardware marmotte/climate
   ```

   Attendu : `active`, `Type=notify`, 30 s pour le web et 15 s pour les autres, `NRestarts=0` ; le test passe.

10. **Préparer** : lancer une Sieste sur l'iPhone, ouvrir le live, et dans une session SSH `journalctl -u marmotte-web -f`. Les neuf points suivent, dans cet ordre.

    **Avant chaque `kill`**, `systemctl is-active marmotte-<nom>` doit répondre `active` : pendant une relance, `MainPID` vaut 0, et `kill -9 0` ferme la session SSH.

#### Point 1 : la détection tuée une fois

```bash
kill -9 "$(systemctl show -p MainPID --value marmotte-detection)"
```

Attendu : elle repart en une quinzaine de secondes, l'app dit « Détection relancée à … », **aucune notification**.

#### Point 2 : la détection suspendue

```bash
kill -STOP "$(systemctl show -p MainPID --value marmotte-detection)"
```

Attendu : au bout de 15 s, systemd la tue et la relance (`journalctl -u marmotte-detection -n 30`), sans notification. Si elle reste suspendue : `kill -CONT "$(systemctl show -p MainPID --value marmotte-detection)"`.

#### Point 3 : trois pannes en 10 minutes

Attendre 10 min après le point 2 (sinon les points 1 et 2 comptent aussi). Trois fois de suite : la commande du point 1, puis attendre « IA : active » et encore 30 s.

Attendu : « Détection instable » à la troisième, puis « Détection rétablie » après 10 min sans panne.

#### Point 4 : le micro impossible à ouvrir

Une retouche temporaire de l'unité, effacée par tout redémarrage (`--runtime`). Ne débrancher aucun fil.

```bash
printf '[Service]\nExecStart=\nExecStart=%s -m marmotte.detection --alsa absent\n' "$HOME/marmotte/backend/.venv/bin/python" | sudo systemctl edit --runtime --stdin marmotte-detection
systemctl restart --no-block marmotte-detection
```

Attendu : après 45 s environ (3 s pour voir l'arrêt, puis 40 s), « Détection en panne » arrive et le bouton « Redémarrer le babyphone » apparaît. Le toucher et confirmer : le Pi redémarre, la retouche disparaît, la Sieste reprend (« Babyphone redémarré »).

Annuler sans redémarrer : `sudo systemctl revert marmotte-detection`, puis `systemctl restart --no-block marmotte-detection`.

#### Point 5 : les notifications arrêtées

`stop` est un arrêt voulu, que systemd ne répare pas (un `kill -STOP` serait réparé par le chien de garde).

```bash
systemctl stop marmotte-notifications
```

Attendu : après 50 s environ (10 s sans tour réussi, puis 40 s), « Envoi des notifications en panne » (« Pendant une Sieste, les alertes de pleur passent par le service de secours ») arrive, envoyé par le web. Jouer un pleur près du micro : l'alerte arrive aussi.

Sans pleur à jouer, une seconde détection lit un fichier du banc, avec son propre `MARMOTTE_RUN_DIR` (dans `~/marmotte/backend`) :

```bash
d=$(mktemp -d /run/marmotte/essai.XXXX)
MARMOTTE_RUN_DIR=$d timeout 60 .venv/bin/python -m marmotte.detection --wav bench/clips/cry-211528.flac
rm "$d/detection.json" && rmdir "$d"
```

Annuler : `systemctl start --no-block marmotte-notifications`. Attendu : « Notifications rétablies » après un peu plus d'une minute.

#### Point 6 : le web suspendu

```bash
kill -STOP "$(systemctl show -p MainPID --value marmotte-web)"
```

Attendu : relancé au bout de 30 s, l'app retrouve l'état, la Sieste continue sans nouveau compte à rebours. Si le web reste suspendu : `kill -CONT "$(systemctl show -p MainPID --value marmotte-web)"`.

#### Point 7 : la caméra figée, live ouvert

```bash
sudo pkill -STOP rpicam-vid
```

Attendu : « Image figée, reconnexion… », puis le journal du web dit `The camera stayed without an image: go2rtc restarted through its API` et l'image revient seule (mesuré une fois : relance 15 s après le gel, image à 20 s). La caméra est dite en panne 5 s après le gel : si l'image n'est pas revenue 40 s plus tard (environ 45 s après le gel), « Caméra en panne » arrive, puis « Caméra rétablie » : le noter.

Si rien ne revient : `sudo pkill -CONT rpicam-vid`, puis `systemctl restart go2rtc`. Vérifier ensuite qu'il n'y a qu'un `rpicam-vid` : `pgrep -a rpicam-vid`.

#### Point 8 : le capteur

1. Sur l'écran d'état, « mesuré à » avance à peu près chaque minute. Souffler doucement sur le capteur : l'humidité monte à la mesure suivante.
2. Couper la ligne de données **par logiciel**, jamais en retirant un fil sous tension :

   ```bash
   pinctrl set 2 ip pu
   ```

   Attendu en 2 min au plus : « Capteur indisponible » en gris, rien sur le live.
3. **Remettre** :

   ```bash
   pinctrl set 2 a0 pu
   ```

   Attendu : les valeurs reviennent en une minute. (`pinctrl` n'a pas demandé `sudo` sur le Pi de dev. Un redémarrage remet aussi la broche.)
4. Réglages : taper une correction de `-1`. La température change aussitôt. Remettre `0`.

#### Point 9 : démarrer sans internet

1. Débrancher l'arrivée internet de la box (le Wi-Fi reste), puis `sudo poweroff`, attendre que la LED verte ne clignote plus, débrancher la prise et la rebrancher.
2. Attendu : « Le babyphone n'est pas encore à l'heure », et après 60 à 90 s « Le babyphone n'a pas internet. ». Sans internet, le téléphone peut ne plus trouver le nom du babyphone : le noter.
3. Le téléphone ne disant alors rien, contrôler aussi par SSH :

   ```bash
   ls /run/systemd/timesync/synchronized
   journalctl -u marmotte-web -b | grep "internet is"
   ```

   Attendu : le fichier n'existe pas, et le journal dit `The internet is lost: no alert can leave`.
4. Rebrancher internet. Attendu : les deux messages disparaissent ; les deux mêmes commandes montrent le fichier et `The internet is back`.

Avec le Pi **sur le câble**, rebrancher internet avant 5 min : passé ce délai, il cherche un Wi-Fi connu qui a internet, puis peut ouvrir son Wi-Fi de configuration.

### Partie C : essais plus longs

11. **go2rtc relancé dix fois**, web en marche, live fermé ou non : avant chaque relance `sudo pkill -STOP rpicam-vid`, puis cinq fois `curl --max-time 5 -X POST 'http://127.0.0.1:1984/api/exit?code=0'`, cinq fois `systemctl restart go2rtc`. `curl` finit par `Empty reply from server` : c'est normal, go2rtc sort sans répondre. Attendu à chaque fois : un seul `rpicam-vid` (`pgrep -a rpicam-vid`), encore là 15 s après, et des images. Puis passer la caméra de permanente à la demande et revenir en permanente en moins d'une seconde. Noter le temps de démarrage de l'image.
12. **Dix redémarrages demandés par l'app** (provoquer la panne avec le point 4 ou 5), dont un avec le live ouvert et le Pi chargé, un avec la détection suspendue (faire d'abord le point 5 ; le bouton apparu, `kill -STOP` de la détection comme au point 2, puis confirmer dans les 15 s), un avec une session SSH ouverte, deux demandes rapprochées depuis deux appareils. Attendu : jamais « Débranche-le, puis rebranche-le. ». Comparer la durée à « 2 min 30 », noter si l'alarme de 2 min sonne sur le téléphone qui a demandé, et suivre le journal depuis le PC pendant la demande (`ssh <hôte> journalctl -f -u marmotte-web`) : le Pi ne garde que le démarrage en cours, `journalctl -b -1` ne trouve rien ensuite.
13. **Box sans internet, Wi-Fi seul** : avertissement en 60 à 90 s, disparition en 30 s environ après le retour. Puis la même chose avec un câble branché mais sans internet, en rétablissant internet avant 5 min (sinon, comme au point 9, le Pi cherche un Wi-Fi connu qui a internet, puis peut ouvrir le sien).
14. **Démarrage à froid avec une Sieste en cours**, avec et sans internet : `sudo poweroff`, attendre que la LED verte ne clignote plus, débrancher la prise, la rebrancher. La Sieste est gardée. Noter `systemctl cat systemd-timesyncd`.
15. **Une vraie sieste**, ou 2 h de Sieste : **aucun** message de panne.
16. **La puce** : live ouvert 30 min, noter « Babyphone : … °C ».
17. **Sur l'iPhone** : les marques ● ▲ ⚠, le clavier de la correction (signe moins), la place de l'avertissement et du bouton sur le live, avec un bandeau en haut.

## Vérification

- [ ] Les trois services `active` ; `systemctl is-active go2rtc` aussi.
- [ ] `sudo systemctl revert marmotte-detection` fait, ou le Pi redémarré depuis le point 4.
- [ ] `pgrep -a rpicam-vid` : un seul processus.
- [ ] `pinctrl get 2` : fonction `SDA1`.
- [ ] Correction remise à 0, Sieste terminée.

## Rollback / Annulation

Chaque essai s'annule à son point : `revert` pour l'unité, `start` pour les notifications, `kill -CONT` ou `pkill -CONT` pour un processus suspendu, `pinctrl set 2 a0 pu` pour le capteur. En dernier recours, `sudo reboot`.

Pour revenir à la version d'avant, l'ordre s'inverse, depuis cette version : `just prepare-pi` (les anciennes unités), puis `just deploy`. Les migrations déjà appliquées restent (non essayé).

## Points d'attention

- Les messages arrivent seulement en service : hors Sieste et Surveillance, les pannes se lisent dans l'app.
- Les pannes s'additionnent sur 10 min : espacer les essais, sinon « instable » apparaît.
- Ne jamais brancher ni débrancher un fil du Pi sous tension.
- `journalctl -p warning` cache les lignes de nos programmes (écrites sur la sortie d'erreur, sans priorité). Pour la détection et les notifications, filtrer avec `grep -iE "warning|error"` (sans tenir compte des majuscules : un plantage finit par `ValueError`, sans niveau). Le web n'écrit pas le niveau de ses messages : `journalctl -u marmotte-web | grep -v "INFO:"`.

## Références

- Issue #12 ; conception `docs/plans/2026-12-28-lot-10-capteur-surveillance-design.md`, « Livrable sur le vrai matériel » ; résultats `docs/plans/resultats-tests-prealables.md`, « Lot 10 ».
- Voir aussi : `docs/features/surveillance.md`, `docs/features/temperature.md`, `docs/runbooks/brancher-le-capteur.md`.
