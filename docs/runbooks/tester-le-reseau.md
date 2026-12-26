# Procédure : essayer le réseau autonome (sur le PC, puis sur le Pi)

Dernière vérification : 2026-12-26 · f9733a0

> **Partie A (PC)** : suivie le 2026-12-26 sur un Mac, étapes 1 à 12 dans l'ordre, les écrans dans Chromium. Entre les étapes 10 et 11, `just web` a été relancé ; l'attendu de l'étape 11 a été constaté par l'API, pas à l'écran. **Partie B (Pi) : jamais essayée.**
>
> **À venir** (tâches 11 et 12 du plan) : la version `nmcli` du réseau, `manage.py create_setup_wifi`, `just setup-wifi` et l'étape « réseau » de `prepare-pi.sh`. **La partie B ne peut pas être suivie avant.**

## Résumé

La partie A essaie le Wi-Fi de configuration, sa page, les réseaux de l'app et le câble avec des réseaux fictifs, sans toucher au réseau du PC. La partie B est le livrable sur le vrai matériel. Fonctionnement : `docs/features/reseau.md`.

## Prérequis

- [ ] `backend/.env` avec `MARMOTTE_SIMULATION=true` et `MARMOTTE_APP_URL=http://localhost:4173` (le web ne lit ce fichier qu'à son lancement).
- [ ] `uv sync`, `uv run python manage.py migrate` (dans `backend/`) ; `npm ci` (dans `frontend/`, après `nvm use`).
- [ ] Partie B : un Pi préparé, l'accès à sa box, **un câble Ethernet à portée de main**.

## Vue d'ensemble

```mermaid
flowchart TD
    subgraph PC["Partie A : le PC"]
        WEB["just web<br/>port 8000"]
        VITE["npm run dev<br/>port 5173"]
        SIM["manage.py simulate"]
    end
    BROWSER["Navigateur<br/>app et wifi.html"]
    BROWSER --> VITE
    VITE -- "/api" --> WEB
    SIM -- "simulation.json" --> WEB
```

*Sur le PC, Vite joue le rôle de nginx pour la page de configuration.*

```mermaid
flowchart LR
    A["Mettre le Pi<br/>en lieu inconnu"] --> B["Wi-Fi de configuration"]
    B --> C["Page : choisir le réseau"]
    C --> D{"Réussi ?"}
    D -->|non| B
    D -->|oui| E["App par son nom"]
    E --> F["Câble, box, partage, bouton"]
```

*Partie B : le chemin du livrable.*

## Étapes

### Partie A : sur le PC

1. **Lancer**, dans deux terminaux :

   ```bash
   just web                                            # à la racine
   cd frontend && nvm use && npm run dev               # second terminal
   ```

   L'app est sur `http://localhost:5173/`. Il faut un nid et un navigateur appairé : sans nid, `cd backend && uv run python manage.py create_label_code`, puis créer le nid dans l'app.

   Attendu : l'écran d'état montre « Réseau » bon.

2. **Regarder l'état simulé** (dans `backend/`) :

   ```bash
   uv run python manage.py simulate show
   ```

   Attendu au départ : `cable: online`, `home wifi: on`, `saved wifi: Maison`.

3. **Arriver dans un lieu inconnu** :

   ```bash
   uv run python manage.py simulate cable unplugged
   uv run python manage.py simulate home-wifi off
   uv run python manage.py simulate reboot
   uv run python manage.py simulate setup-phone on     # un téléphone reste connecté
   ```

   Attendu après environ 50 s :

   ```bash
   curl --max-time 5 http://localhost:8000/api/pairing   # "setup_open": true
   ```

   Après `simulate reboot`, l'app reste sur « Démarrage… » jusqu'à 2 min. Ensuite : le bandeau avec « Choisir un réseau » ; dans « Mise en place », la Sieste est grisée. Sans `setup-phone on`, le Wi-Fi de configuration se referme 60 s toutes les 5 min.

4. **Ouvrir la page de configuration** : `http://localhost:5173/wifi.html`. Attendu : `Livebox-1234`, `Voisins`, `Cave`, `Café`, `Bureau` (grisé) ; pas `Maison`.

5. **Un mauvais mot de passe** pour `Livebox-1234` (8 caractères au moins). Attendu : « Mot de passe refusé », et le champ redemandé.

6. **Le bon** : `marmotte-test`. Attendu : la page dit que le babyphone rejoint le réseau, et garde ce message (le Wi-Fi de configuration est fermé, la page n'est plus lue). `simulate show` : `saved wifi: Maison, Livebox-1234` ; le bandeau disparaît.

7. **Gérer les réseaux dans l'app** : Réglages, « Réseaux du babyphone ». Ajouter `Voisins` (« Enregistré », sans essai), puis le supprimer. Attendu : `Livebox-1234` est « connecté » et sans bouton « Supprimer ».

8. **Le câble** :

   ```bash
   uv run python manage.py simulate cable online
   ```

   Attendu en 5 s environ, dans les Réglages : « Le babyphone est sur le câble ». Cela ne prouve pas que le Wi-Fi est éteint : la preuve vient au bout d'1 min à 1 min 30 (le test d'internet passe toutes les 30 s), quand `Livebox-1234` n'est plus « connecté » et reçoit son bouton « Supprimer ».

9. **Le bouton de réinitialisation** (il **efface le nid** : l'app redemande ensuite un appairage). D'abord revenir au lieu inconnu :

    ```bash
    uv run python manage.py simulate cable unplugged
    uv run python manage.py simulate reset-button
    ```

    `Livebox-1234` est enregistré et à portée : le Pi peut le rejoindre avant le bouton. Peu importe, le bouton l'efface.

    Attendu après environ 30 s : `simulate show` dit `saved wifi: none`, et la page de configuration répond de nouveau.

10. **Un réseau sans internet** : `uv run python manage.py simulate cable offline`, puis toucher `Café` sur la page (réseau ouvert : pas de mot de passe). Attendu : « Ce réseau n'a pas internet », la page revient, `Café` reste enregistré.

11. **Internet perdu par le câble** (long) : `uv run python manage.py simulate cable online`, attendre 1 min 30, puis `uv run python manage.py simulate cable offline` (`home-wifi` toujours `off`). Attendu : le Wi-Fi de configuration s'ouvre après environ 6 à 7 min (5 min, puis une recherche de 60 s), aucun réseau enregistré ne donnant internet.

12. **Remettre en état**, avec `uv run python manage.py` devant chacune : `simulate cable online`, `simulate home-wifi on`, `simulate setup-phone off`, `simulate reboot`. Pour retrouver `saved wifi: Maison`, supprimer `simulation.json` dans le dossier d'exécution (`backend/.data/run/` sur un Mac).

### Partie B : sur le Pi (jamais essayée)

1. `just prepare-pi`, puis `just deploy` (avec Node dans le shell). Attendu : trois fois `active` à `systemctl is-active marmotte-web marmotte-detection marmotte-notifications` (sur le Pi).
2. **À venir** : `just setup-wifi`, qui créera le Wi-Fi `Marmotte` et affichera une seule fois son mot de passe et un QR code. Le noter sur l'étiquette, **jamais dans le dépôt**.
3. Suivre les points du livrable, câble à portée de main :

- [ ] **0.** Pi redémarré : les trois services tournent sans SSH ; un service tué revient seul ; `just deploy` les relance.
- [ ] **1.** Sans réseau connu ni câble : le Wi-Fi apparaît, le QR code le fait rejoindre, la page s'ouvre, un mot de passe faux est expliqué, le bon marche, puis l'app s'ouvre par son nom.
- [ ] **2.** Redémarrage au même endroit : il se connecte seul.
- [ ] **3.** Sieste en service, box et Pi coupés ensemble, box rallumée après le Pi : il la retrouve et une alerte arrive. Refaire avec un iPhone resté sur le Wi-Fi du babyphone.
- [ ] **4.** Box relancée pendant une Sieste : le Wi-Fi de configuration ne s'ouvre pas, le babyphone revient.
- [ ] **5.** Partage de connexion ajouté à l'avance depuis l'app, rejoint sur place ; une heure de Sieste dessus.
- [ ] **6.** App appairée sur le Wi-Fi de configuration : elle choisit un réseau, et refuse la Sieste.
- [ ] **7.** Réseau supprimé dans l'app : il n'est plus rejoint.
- [ ] **8.** Câble de la box branché : le Wi-Fi du Pi s'éteint. Internet coupé à la box : la page de configuration est là au bout de 5 à 7 min. Internet rétabli : le Wi-Fi s'éteint. Câble débranché : un Wi-Fi connu est rejoint tout de suite. Pi éteint avec le câble, rallumé sans : il retrouve un Wi-Fi connu.
- [ ] **9.** Bouton tenu 10 s, Pi en Wi-Fi : les appareils sont prévenus, puis le Wi-Fi de configuration s'ouvre.

## Vérification

- [ ] Partie A : chaque « Attendu » est obtenu, et le journal de `just web` n'a ni `ERROR` ni trace.
- [ ] Partie B : les points 0 à 9 sont cochés, et les résultats notés dans `docs/plans/resultats-tests-prealables.md`, **sans nom de réseau réel ni mot de passe**.

## Rollback / Annulation

- **PC** : Ctrl+C dans les deux terminaux ; étape 12 de la partie A ; retirer `MARMOTTE_SIMULATION` si besoin. Le nid effacé par le bouton ne se récupère pas.
- **Pi** : un réseau enregistré se supprime dans l'app. Les réseaux effacés par le bouton ne se récupèrent pas.

## Points d'attention

**Reprendre la main si le Pi ne répond plus en Wi-Fi** (non rejoué) :

1. **Brancher le câble sur la box** : le câble suffit à le joindre, et son Wi-Fi s'éteint après 1 min d'internet. `ssh` sur `marmotte-dev.local`.
2. **Sans box** : câble direct vers le PC (`docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`).
3. **Rejoindre le Wi-Fi de configuration** s'il est ouvert : le Pi y est à `10.42.0.1`, et le pare-feu ne bloque pas SSH.
4. **Arrêter le pilotage** : `systemctl stop marmotte-web` (sans `sudo`). Le Wi-Fi reste dans l'état où il était. `systemctl start marmotte-web` pour le relancer.
5. **Redémarrer le Pi** : une radio retirée à NetworkManager pour le câble lui est rendue (prévu avec `nmcli`).
6. **Le bouton** efface le nid et les réseaux enregistrés, puis rouvre le Wi-Fi de configuration : dernier recours.

Autres points :

- **Ports** : si 8000 ou 5173 est pris, `just web` ou `npm run dev` ne sert pas ce qu'on croit.
- **`curl`** sur les autres routes demande la clé d'un appareil : `docs/features/appairage.md`, « Appeler l'API à la main ».

## Références

- Issue : #11. `docs/features/reseau.md`, `docs/plans/2026-12-26-lot-9-reseau-design.md`.
- `docs/runbooks/depanner-le-wifi-du-pi.md`, `docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`.
