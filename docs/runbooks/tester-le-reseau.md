# Procédure : essayer le réseau autonome (sur le PC, puis sur le Pi)

Dernière vérification : 2026-12-27 · 9910ac5

> **Partie A (PC)** : suivie le 2026-12-26 sur un Mac, étapes 1 à 12 dans l'ordre, les écrans dans Chromium. Entre les étapes 10 et 11, `just web` a été relancé ; l'attendu de l'étape 11 a été constaté par l'API, pas à l'écran. La recherche sans fermer le Wi-Fi de configuration est venue après : l'attendu de l'étape 3 qui en parle est écrit d'après le code, **pas rejoué**.
>
> **Partie B (Pi) : essayée en partie** le 2026-12-27, avec un iPhone, sans Android. Étapes 1 et 3 à 6 faites. Cases cochées : réussi en entier. Résultats : `docs/plans/resultats-tests-prealables.md`, « Lot 9 », « Livrable ».

## Résumé

La partie A essaie le Wi-Fi de configuration, sa page, les réseaux de l'app et le câble avec des réseaux fictifs, sans toucher au réseau du PC. La partie B est le livrable sur le vrai matériel. Fonctionnement : `docs/features/reseau.md`.

## Prérequis

- [ ] `backend/.env` avec `MARMOTTE_SIMULATION=true`, `MARMOTTE_APP_URL=http://localhost:4173` et `MARMOTTE_VAPID_SUBJECT=https://marmotte.example` (sans lui, le web, qui remplace le service des notifications arrêté, écrit une erreur chaque minute) (le web ne lit ce fichier qu'à son lancement).
- [ ] `uv sync`, `uv run python manage.py migrate` (dans `backend/`) ; `npm ci` (dans `frontend/`, après `nvm use`).
- [ ] Partie B : un Pi branché à la box par **un câble Ethernet**, l'accès à la box, Node et `npm ci` sur le PC, un iPhone et un Android.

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

   Après `simulate reboot`, l'app reste sur « Démarrage… » jusqu'à 2 min. Ensuite : le bandeau avec « Choisir un réseau » ; dans « Mise en place », la Sieste est grisée. Le Wi-Fi de configuration reste ouvert, car les recherches ne voient aucun réseau enregistré. Si un réseau enregistré est à portée, il se ferme 60 s toutes les 5 min ; avec un téléphone connecté (`setup-phone on`), seulement après 10 min sans geste sur l'écran.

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

11. **Internet perdu par le câble** (long) : `uv run python manage.py simulate cable online`, attendre 1 min 30, puis `uv run python manage.py simulate cable offline` (`home-wifi` toujours `off`). Attendu : le Wi-Fi de configuration s'ouvre après environ 6 à 7 min (5 min, puis une recherche de 60 s), aucun réseau enregistré ne donnant internet. Avant cela, 60 à 90 s après la coupure, l'app dit « Aucune alerte ne peut partir » / « Le babyphone n'a pas internet. » (lot 10, non rejoué ici).

12. **Remettre en état**, avec `uv run python manage.py` devant chacune : `simulate cable online`, `simulate home-wifi on`, `simulate setup-phone off`, `simulate reboot`. Pour retrouver `saved wifi: Maison`, supprimer `simulation.json` dans le dossier d'exécution (`backend/.data/run/` sur un Mac).

### Partie B : sur le Pi

**Garder le câble branché** pour les étapes 1 à 4.

**Le Wi-Fi du Pi s'éteint 1 à 2 minutes après `just setup-wifi`**, parce que le câble a internet. `nmcli device` montre alors `wlan0` `unmanaged` (non géré) : c'est normal. Une session SSH qui passe par ce Wi-Fi est coupée. **Avant l'étape 1**, vérifier qu'elle passe par le câble :

```bash
ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local
echo "$SSH_CONNECTION"          # la 3e valeur est l'adresse du Pi utilisée
ip -br address show eth0        # les adresses du câble
```

Attendu : la 3e valeur est une des adresses d'`eth0`, IPv4 ou IPv6 « lien local » (`fe80::…%eth0`, qui ne vaut que sur le réseau branché). Sinon, donner l'IPv4 d'`eth0` comme hôte aux commandes `just`.

Dans cet ordre :

1. **Préparer** : `just prepare-pi` (sur un Pi qui fait déjà tourner un code d'avant le lot 10, `just deploy` d'abord). Attendu : la session SSH tient, l'étape « réseau » va au bout, et le script dit que le Wi-Fi de configuration reste à créer. Session perdue : rebrancher le câble (« Reprendre la main », plus bas).
2. **Relancer** `just prepare-pi`. Attendu : à l'étape « réseau », tout dit « déjà » (le pays surtout), sauf la dernière ligne (pas encore de Wi-Fi de configuration).
3. **Déployer, essayer le matériel, puis créer le Wi-Fi** :

   ```bash
   just deploy        # Node dans le shell
   ```

   Attendu : aucune ligne `ATTENTION`. Puis, sur le Pi, **avant** `just setup-wifi` (après, le Wi-Fi est éteint et la recherche, vide, ne prouve rien) :

   ```bash
   cd ~/marmotte/backend && uv run pytest -m hardware marmotte/network
   ```

   Enfin, du PC :

   ```bash
   just setup-wifi
   ```

   Attendu : un QR code (lisible sur un terminal à fond sombre), puis le nom `Marmotte`, le mot de passe et `http://10.42.0.1`. **Garder ce terminal ouvert** : le QR code et le mot de passe ne sont affichés qu'une fois. Le noter sur l'étiquette, **jamais dans le dépôt**.
4. **Vérifier sur le Pi** :

   ```bash
   nmcli connection show marmotte-setup
   ls /run/marmotte
   journalctl -u marmotte-web -n 50 --no-pager
   ```

   Attendu : un seul profil `marmotte-setup` ; mode `ap`, bande `bg`, canal 6, `rsn` et `ccmp`, `ipv4.method: shared`, `10.42.0.1/24`, `autoconnect: no` ; aucun dossier `setup-wifi-*` ou `nmcli-edit` qui reste ; pas de nouvelle erreur au journal.
5. **Rejoindre**, depuis un lieu inconnu :
   1. Avoir sous la main le mot de passe de chaque réseau enregistré à portée : le supprimer dans l'app l'efface. Avant de supprimer, vérifier sur le Pi son type : `nmcli -g 802-11-wireless-security.key-mgmt connection show "<profil>"`. `nmcli connection show` donne les noms des profils. `wpa-eap` (réseau d'entreprise) : ne pas le supprimer, l'app ne pourrait pas le rajouter ; faire alors l'essai hors de sa portée.
   2. Câble branché et Wi-Fi du Pi éteint (le réseau utilisé ne se supprime pas), supprimer dans l'app (Réglages, « Réseaux du babyphone ») **tous** les réseaux enregistrés à portée, sauf un réseau `wpa-eap`.
   3. Au choix : débrancher le câble et attendre **environ 5 minutes** ; ou lancer `sudo reboot` par SSH et débrancher aussitôt, **environ 1 minute** (le Wi-Fi s'ouvre 45 s après l'allumage).
   4. Lire le QR code (terminal de l'étape 3) avec l'iPhone puis l'Android. Attendu : le téléphone rejoint `Marmotte` et la page s'ouvre seule.
   5. Sur la page, rejoindre un réseau.

   Le Wi-Fi n'apparaît pas : rebrancher le câble, lire `journalctl -u marmotte-web -n 50 --no-pager`, et voir « Reprendre la main ».
6. **Refaire le mot de passe**. Câble branché, le Wi-Fi de configuration est fermé : il faut retourner au lieu inconnu pour essayer.
   1. Rebrancher le câble, attendre 2 minutes, puis lancer par le câble (noter l'ancien mot de passe avant) :

      ```bash
      just setup-wifi marmotte-dev.local ~/.ssh/id_ed25519_raspi --replace
      ```

      Garder ce terminal ouvert. Attendu : un seul profil `marmotte-setup` (`nmcli connection show`).
   2. Revenir au lieu inconnu (étape 5, points 1 à 3 : le réseau rejoint à l'étape 5 est à supprimer aussi).
   3. Sur le téléphone, **oublier** `Marmotte`, essayer l'ancien mot de passe (attendu : refusé), puis le nouveau (attendu : accepté).
   4. Rebrancher le câble, puis rajouter le réseau local dans l'app.

   En cas d'échec : rebrancher le câble, lire le journal du web, et relancer la même commande.
7. **Redémarrer** le Pi, câble branché. Attendu : `nmcli radio wifi` dit `enabled`, `raspi-config nonint get_wifi_country` dit `FR`, et, après 1 à 2 minutes, `nmcli device` montre `wlan0` `unmanaged` (normal avec le câble). Le Wi-Fi de configuration ne s'ouvre qu'en lieu inconnu.

**Les points du livrable**, câble à portée de main :

- [ ] **0.** Pi redémarré : les trois services tournent sans SSH ; un service tué revient seul ; `just deploy` les relance.
- [x] **1.** Sans réseau connu ni câble : le Wi-Fi apparaît, le QR code le fait rejoindre, la page s'ouvre, un mot de passe faux est expliqué, le bon marche, puis l'app s'ouvre par son nom.
- [x] **2.** Redémarrage au même endroit : il se connecte seul.
- [ ] **3.** Sieste en service, box et Pi coupés ensemble, box rallumée après le Pi : il la retrouve et une alerte arrive. Refaire avec un iPhone resté sur le Wi-Fi du babyphone.
- [ ] **4.** Box relancée pendant une Sieste : le Wi-Fi de configuration ne s'ouvre pas, le babyphone revient.
- [ ] **5.** Partage de connexion ajouté à l'avance depuis l'app, rejoint sur place ; une heure de Sieste dessus.
- [ ] **6.** App appairée sur le Wi-Fi de configuration : elle choisit un réseau, et refuse la Sieste.
- [x] **7.** Réseau supprimé dans l'app : il n'est plus rejoint.
- [ ] **8.** Câble de la box branché : le Wi-Fi du Pi s'éteint. Internet coupé à la box : la page de configuration est là au bout de 5 à 7 min. Internet rétabli : le Wi-Fi s'éteint. Câble débranché : un Wi-Fi connu est rejoint tout de suite. Pi éteint avec le câble, rallumé sans : il retrouve un Wi-Fi connu. Internet impossible à couper à la box : voir ci-dessous.
- [ ] **9.** Bouton tenu 10 s, Pi en Wi-Fi : les appareils sont prévenus, puis le Wi-Fi de configuration s'ouvre.

**Point 8 sans couper la box** (essayé le 2026-12-27) : imiter la coupure sur le Pi, par une table nftables temporaire qui jette ce qui sort par `eth0`, sauf vers le réseau local. SSH par le câble doit continuer à marcher : avant de la poser, vérifier que l'adresse du PC (1re valeur de `$SSH_CONNECTION`) est privée (`10.…`, `172.16` à `172.31`, `192.168.…`) ou de lien local (`fe80::…`), et sur le même sous-réseau que `eth0`.

```bash
sudo nft -f - <<'EOF'
table inet coupure {
    chain sortie {
        type filter hook output priority 0; policy accept;
        oifname "eth0" ip daddr != { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, 224.0.0.0/4, 255.255.255.255 } drop
        oifname "eth0" ip6 daddr != { fe80::/10, fc00::/7, ff00::/8 } drop
    }
}
EOF
```

Depuis le lot 10, l'app dit d'abord, après 60 à 90 s, « Le babyphone n'a pas internet. » (non rejoué ici). Attendu après environ 5 min : le Pi rallume son Wi-Fi et cherche les réseaux enregistrés. Si l'un d'eux donne internet, il le rejoint et la page de configuration **ne s'ouvre pas**. Sinon (aucun qui donne internet), elle s'ouvre environ 6 à 7 minutes après la coupure. Pour rétablir (le Wi-Fi s'éteint après 1 à 2 minutes) :

```bash
sudo nft delete table inet coupure
```

Un redémarrage du Pi retire aussi la table. Session perdue : rebrancher le câble, redémarrer le Pi, voir « Reprendre la main ».

**À regarder en plus** (case vide : pas vu, ou vu en partie) :

- [ ] Wi-Fi de configuration ouvert, une box enregistrée rallumée : le Pi la voit et la rejoint (après 5 min sans téléphone).
- [ ] Le même, un téléphone resté connecté : après 10 min sans toucher l'écran, le Pi la rejoint. Vu avec le partage de l'iPhone. Le Pi le voit, ferme son Wi-Fi à l'heure et essaie de le rejoindre. La connexion elle-même n'a pas été vue, très probablement parce que l'iPhone l'a refusée.
- [ ] Box en 5 GHz : départ sur le profil 5 GHz, puis relais par le profil toutes bandes (question 11 du « Lot 9 »). Seul le départ en 5 GHz est vu.
- [x] Un mot de passe de 63 octets est bien enregistré (`nmcli` ne le répète pas tel quel).
- [ ] Un réseau dont le nom a des espaces au début ou à la fin ; un profil au nom non UTF-8.
- [x] Câble sans internet : le test par `eth0` et par `wlan0` répond ce qu'il faut (coupure imitée).
- [ ] Une connexion abandonnée après notre délai ne bloque pas le profil.
- [ ] Wi-Fi lâché puis repris : la liste se lit, le réseau connu est rejoint. Vu : le réseau connu est rejoint ; Wi-Fi lâché, une recherche demandée depuis l'app s'est faite sans erreur, puis un réseau a été ajouté. Le contenu de la liste n'a pas été relevé.
- [ ] Un réseau WPA3 seul, s'il y en a un.
- [ ] Les deux règles du pare-feu et la page servie par nginx sur `10.42.0.1`.
- [ ] Sur l'iPhone : retour des Réglages Wi-Fi vers la page, défilement vers la section, message de réussite, réseau en 2,4 GHz.
- [ ] La charge des commandes lancées toutes les 5 s.

## Vérification

- [ ] Partie A : chaque « Attendu » est obtenu, et le journal de `just web` n'a ni `ERROR` ni trace.
- [ ] Partie B : les étapes 1 à 7 et les points 0 à 9 sont faits, et les résultats notés dans `docs/plans/resultats-tests-prealables.md`, **sans nom de réseau réel ni mot de passe**.

## Rollback / Annulation

- **PC** : Ctrl+C dans les deux terminaux ; étape 12 de la partie A ; retirer `MARMOTTE_SIMULATION` si besoin. Le nid effacé par le bouton ne se récupère pas.
- **Pi** : un réseau enregistré se supprime dans l'app. Les réseaux effacés par le bouton ne se récupèrent pas.
- **Pi, couper le pilotage du réseau** : sans le profil du Wi-Fi de configuration, le web ne change plus rien. Puis rendre `wlan0` à NetworkManager. `just setup-wifi` recrée le profil.

  ```bash
  sudo nmcli connection delete marmotte-setup
  sudo nmcli device set wlan0 managed yes
  ```

## Points d'attention

**Reprendre la main si le Pi ne répond plus en Wi-Fi** (non rejoué) :

1. **Brancher le câble sur la box** : le câble suffit à le joindre, et son Wi-Fi s'éteint après 1 min d'internet. `ssh` sur `marmotte-dev.local`.
2. **Sans box** : câble direct vers le PC (`docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`).
3. **Rejoindre le Wi-Fi de configuration** s'il est ouvert : le Pi y est à `10.42.0.1`, et le pare-feu ne bloque pas SSH.
4. **Arrêter le pilotage** : `systemctl stop marmotte-web` (sans `sudo`). Le Wi-Fi reste dans l'état où il était (s'il était lâché : `sudo nmcli device set wlan0 managed yes`). `systemctl start marmotte-web` pour le relancer.
5. **Redémarrer le Pi** : une interface que le web avait lâchée pour le câble est reprise par NetworkManager.
6. **Le bouton** efface le nid et les réseaux enregistrés, puis rouvre le Wi-Fi de configuration : dernier recours.

Autres points :

- **Le Pi ne rejoint pas le partage de l'iPhone**, alors que « Marmotte » s'est fermé puis rouvert : éteindre et rallumer le partage sur l'iPhone, puis rester sur son écran. Le Pi réessaie à la fermeture suivante de « Marmotte », environ 6 minutes après la précédente si aucun téléphone n'y revient. Le journal de `wpa_supplicant` montre alors des `CTRL-EVENT-ASSOC-REJECT` (`journalctl -b -u wpa_supplicant`). Vu sur un iPhone qui était sur « Marmotte » en allumant son partage, cause inconnue.
- **« Connexion impossible » sur `Marmotte` avec le bon mot de passe** : éteindre et rallumer le téléphone. Vu une fois, sur un iPhone, cause inconnue ; un Mac se connectait.
- **Ports** : si 8000 ou 5173 est pris, `just web` ou `npm run dev` ne sert pas ce qu'on croit.
- **`curl`** sur les autres routes demande la clé d'un appareil : `docs/features/appairage.md`, « Appeler l'API à la main ».

## Références

- Issue : #11. `docs/features/reseau.md`, `docs/plans/2026-12-26-lot-9-reseau-design.md`.
- `docs/runbooks/depanner-le-wifi-du-pi.md`, `docs/runbooks/ajouter-un-reseau-wifi-au-pi-sans-ecran.md`.
