# Procédure : ajouter un réseau Wi-Fi au Pi sans écran

Dernière vérification : 2026-12-20 · 2c6eaf8

## Résumé

Cette procédure apprend un nouveau réseau Wi-Fi au Pi quand il n'a ni écran ni clavier, et qu'aucun réseau qu'il connaît n'est à portée : partage de connexion d'un téléphone, box d'un autre lieu. Un câble Ethernet branché directement entre l'ordinateur (Mac ou Linux) et le Pi donne une session SSH sans box ni internet ; depuis elle, NetworkManager enregistre le réseau. Le profil reste ensuite sur le Pi, qui s'y reconnecte seul. Elle part d'un Pi qui n'a **jamais** été connecté au Wi-Fi ; sur un Pi déjà réglé, les étapes 4 et 5 ne trouvent rien à faire.

Suivie le 2026-12-20 depuis un Mac, vers le partage de connexion d'un iPhone dont l'opérateur est en IPv6 seul : les étapes 4 à 10 (le Wi-Fi) ont été suivies ce jour-là, mais leurs sorties n'ont pas été relevées, donc leurs résultats « Attendu » viennent de la documentation des outils. Ce qui a été constaté sur la session SSH est dit dans la Vue d'ensemble (par le câble) et à l'étape 11 (par le Wi-Fi). Une commande marquée « non rejouée ici » n'a pas été lancée (secours, voie stable, Linux, retour arrière, redémarrage, priorité des réseaux).

## Prérequis

- [ ] Le Pi tourne sous Raspberry Pi OS avec NetworkManager (le gestionnaire de réseau par défaut depuis Bookworm), SSH activé, et il se nomme `marmotte-dev` (donc `marmotte-dev.local`).
- [ ] L'ordinateur a une clé SSH dont la partie publique est dans `~/.ssh/authorized_keys` du Pi : ici `~/.ssh/id_ed25519_raspi` ; si le nom d'utilisateur du Pi n'est pas celui de l'ordinateur, une entrée `Host marmotte-dev.local` avec `User <utilisateur>` dans `~/.ssh/config`. Clé absente du Pi : voir « Si SSH ne répond jamais ».
- [ ] Sous Linux, `avahi-daemon` et `libnss-mdns` pour résoudre `marmotte-dev.local` (présents sur les bureaux Ubuntu et Debian ; limite sur le câble seul : Vue d'ensemble) ; un Mac n'a rien à ajouter.
- [ ] Pour la voie stable sous Linux seulement : NetworkManager sur le PC (c'est lui qui gère le port du câble et sert les adresses, avec le paquet `dnsmasq-base`).
- [ ] Un câble Ethernet, et sur l'ordinateur un port Ethernet ou un adaptateur USB vers Ethernet.
- [ ] Le nom du réseau Wi-Fi et son mot de passe : le mot de passe se tape à l'invite `Password:` de la session SSH (le Pi n'a pas de clavier), jamais dans une commande, un fichier ou le dépôt.
- [ ] Pour le partage de connexion d'un iPhone : dans Réglages > Partage de connexion, « Autoriser d'autres utilisateurs » activé, « Optimiser la compatibilité » activé (Wi-Fi 2,4 GHz, le plus simple pour une première connexion), et cet écran **laissé ouvert** pendant les étapes 6 à 8.
- [ ] Le Pi alimenté par son alimentation, pas par l'ordinateur.

## Vue d'ensemble

Sur un câble direct, il n'y a pas de box pour distribuer des adresses IPv4. Chaque côté se donne pourtant tout seul une adresse IPv6 « locale au lien » (`fe80::…`), valable sur ce câble seulement, et le Pi annonce son nom par mDNS (avahi-daemon sur le Pi, Bonjour sur un Mac, avahi et libnss-mdns sous Linux) : `marmotte-dev.local` se résout sans annuaire, et SSH passe. Réserve sous Linux (non vérifiée ici) : la ligne `mdns4_minimal` que `libnss-mdns` pose par défaut dans `/etc/nsswitch.conf` ne résout que l'IPv4, donc, sur le câble seul où il n'y a pas d'IPv4, le nom ne passera probablement pas : prendre le secours `fe80` (étape 2) ou la voie stable (`10.43.0.x`). Deux façons de tenir cette session :

| | Rapide | Stable |
|---|---|---|
| Principe | le câble seul | l'ordinateur distribue une adresse sur le câble |
| Réglage | aucun, SSH répond en moins d'une minute | Partage Internet (Mac) ou profil `shared` de NetworkManager (Linux), étape 3 |
| Défaut | la session peut tomber au bout de quelques minutes | un réglage à défaire ensuite |
| Quand | suffit pour ajouter un réseau | si la session retombe sans cesse, ou si SSH ne répond pas |

Constaté le 2026-12-20 avec la voie rapide : SSH par le nom a répondu tout de suite, sans Partage Internet ; puis la session est tombée après environ 5 minutes, sans raison visible, et débrancher puis rebrancher le câble l'a rétablie. Pendant la session, `eth0` était en attente d'une adresse (état `connecting` dans `nmcli device status`). Cause probable, non vérifiée dans le journal : sans personne pour lui donner une adresse sur le câble, NetworkManager du Pi abandonne la connexion filaire après quelques essais, et l'adresse `fe80::…` part avec elle. La voie stable n'a pas été essayée (non rejouée ici) : elle donne au Pi une adresse à recevoir.

```mermaid
flowchart TD
    PC["PC Mac ou Linux<br/>SSH vers marmotte-dev.local"]
    subgraph PI["Pi"]
        ETH["eth0<br/>adresse fe80 sur le câble"]
        NM["NetworkManager<br/>profil Wi-Fi enregistré"]
        WLAN["wlan0"]
    end
    NET["Box ou partage<br/>de connexion du téléphone"]
    WEB["internet"]
    PC -->|câble Ethernet direct| ETH
    PC -.->|voie stable, le PC distribue une adresse| ETH
    ETH --> NM
    NM --> WLAN
    WLAN -->|Wi-Fi| NET
    NET --> WEB
```

*Le câble sert seulement à joindre le Pi, seul ou avec une adresse distribuée par le PC (trait pointillé) ; une fois le profil enregistré, le Pi passe par le Wi-Fi et le câble se retire.*

## Étapes

```mermaid
flowchart TD
    A["1. Câble branché, Pi allumé"] --> B{"2. SSH par marmotte-dev.local ?"}
    B -->|non| C["3. Voie stable, le PC distribue une adresse"]
    C --> B
    B -->|toujours non| X["Hors procédure, voir Si SSH ne répond jamais"]
    B -->|oui| D{"4. Wi-Fi bloqué ?"}
    D -->|oui| E["5. Régler le pays du Wi-Fi"]
    D -->|non| F["6. Écran du partage ouvert"]
    E --> F
    F --> G{"7. Le réseau est dans la liste ?"}
    G -->|non| H["Nouvelle recherche, écran du partage ouvert"]
    H --> G
    G -->|oui| I["8. Se connecter, mot de passe dans la session SSH"]
    I --> J["9 et 10. Vérifier, relever l'adresse"]
    J --> K["11. Retirer le câble, SSH par le Wi-Fi"]
```

*Les deux boucles de retour sont les seuls endroits où la procédure peut tourner en rond : la première sort par « Si SSH ne répond jamais » (Points d'attention), la seconde par les remèdes de l'étape 7.*

Commandes qui changent selon l'ordinateur, que les étapes désignent par la ligne du tableau (non rejouées ici) :

| | Mac | Linux |
|---|---|---|
| Interface du câble (`<interface>`) | `networksetup -listallhardwareports`, ligne `Device:` sous le nom de l'adaptateur (`enX`) | `ip -br link` (`enp3s0`, ou `enx…` pour un adaptateur USB) |
| Résoudre `.local` | Bonjour, déjà là | `avahi-daemon` et `libnss-mdns` (`sudo apt install avahi-daemon libnss-mdns` s'ils manquent) |
| Appareils du lien | `ping6 -c 2 ff02::1%<interface>` puis `ndp -an` | `ping -6 -c 2 ff02::1%<interface>` puis `ip -6 neigh show dev <interface>` |
| Adresse `fe80` de l'ordinateur | `ifconfig <interface>` | `ip -6 addr show dev <interface>` |
| Distribuer une adresse (étape 3) | Partage Internet | `nmcli connection add type ethernet ifname <interface> con-name cable-pi ipv4.method shared ipv4.addresses 10.43.0.1/24 ipv6.method link-local`, puis `nmcli connection up cable-pi` (`sudo` si le système le demande ; `<interface>` = le câble vers le Pi seulement, voir l'étape 3) |
| Défaire la voie stable | couper le partage | `nmcli connection delete cable-pi` |

1. **Brancher le câble** entre l'ordinateur et le port Ethernet du Pi, puis allumer le Pi et attendre une minute. Relever le nom de l'interface du câble (tableau, ligne « Interface du câble »).
   Attendu : les voyants du port Ethernet du Pi s'allument ; sur un Mac, l'adaptateur affiche une adresse auto-assignée `169.254.x.x` (Réglages Système > Réseau).

2. **Ouvrir une session SSH** depuis l'ordinateur :

   ```bash
   ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local
   ```

   Attendu : l'invite de commande du Pi. Au premier contact depuis cet ordinateur, ssh affiche l'empreinte du Pi : répondre `yes`. Session tombée (voir Vue d'ensemble) : débrancher et rebrancher le câble, attendre une minute, rouvrir.
   Si ssh répond `Could not resolve hostname`, chercher le Pi par son adresse locale au lien (non rejouée ici) : lister les appareils du lien (tableau, ligne « Appareils du lien »), puis

   ```bash
   ssh -i ~/.ssh/id_ed25519_raspi <utilisateur>@fe80::…%<interface>
   ```

   `ff02::1` est l'adresse « tous les appareils du lien » : chaque appareil branché répond, et la première réponse est l'ordinateur lui-même. Le Pi est l'adresse qui n'est pas la sienne (celle de la ligne « Adresse `fe80` de l'ordinateur » ; sur un Mac, la ligne `permanent` de `ndp -an`) ; en cas de doute, l'adresse MAC du Pi commence par `d8:3a:dd`, `dc:a6:32`, `e4:5f:01` ou `2c:cf:67`. Si rien ne répond non plus, passer à l'étape 3.

3. **Voie stable : faire distribuer une adresse par l'ordinateur** (non rejouée ici), si SSH ne répond pas ou si la session retombe sans cesse :
   - Mac : Réglages Système > Général > Partage > Partage Internet ; partager la connexion internet du Mac (Wi-Fi ou « iPhone USB ») avec l'adaptateur Ethernet, puis activer. Le lien passe alors sur `bridge100` : c'est son nom qu'il faut donner aux commandes `fe80` de l'étape 2.
   - Linux : la commande du tableau (ligne « Distribuer une adresse »). `<interface>` est le câble vers le Pi, **jamais** la liaison du PC vers sa box : sinon le PC perd sa connexion et distribue des adresses sur le réseau de la maison. NetworkManager sert l'adresse avec dnsmasq. Un PC dont NetworkManager lance lui-même un client DHCP sur ce port peut renoncer comme le Pi ; le profil `shared` l'évite.

   Attendre une minute et revenir à l'étape 2.
   Attendu : le Pi reçoit une adresse (`192.168.2.x` avec le Partage Internet d'un Mac, `10.43.0.x` avec la commande NetworkManager du tableau : sa plage par défaut, `10.42.0.0/24`, est celle du Wi-Fi de configuration du babyphone), SSH répond par le nom, et la session devrait tenir. À défaire à la fin (Rollback).

4. **Regarder l'état du Wi-Fi** sur le Pi :

   ```bash
   sudo rfkill list
   nmcli device status
   ```

   Attendu sur un Pi jamais réglé : `Soft blocked: yes` sous `Wireless LAN`, et `wlan0` en `unavailable`. Raspberry Pi OS bloque le Wi-Fi tant que le **pays** n'est pas réglé : les canaux et la puissance permis changent d'un pays à l'autre. Si `Soft blocked: no` et `wlan0` en `disconnected`, sauter l'étape 5.

5. **Régler le pays du Wi-Fi**, ce qui le débloque :

   ```bash
   sudo raspi-config nonint do_wifi_country FR
   sudo rfkill list
   nmcli radio wifi
   nmcli device status
   ```

   Attendu : `rfkill list` montre `Soft blocked: no`, `nmcli radio wifi` répond `enabled`, et `wlan0` passe à `disconnected` dans `nmcli device status`. Le réglage est gardé au redémarrage.
   Sans `raspi-config` (non rejouée ici) : `sudo rfkill unblock wifi`, `sudo iw reg set FR`, puis `sudo nmcli radio wifi on`. `iw reg set` seul ne survit pas à un redémarrage : ce secours sert à finir la procédure, pas à la vérification de bout en bout.

6. **Préparer le réseau** : pour un iPhone, ouvrir Réglages > Partage de connexion (Prérequis) ; pour une box, rien à faire.
   Attendu : l'écran du partage est affiché, avec « Autoriser d'autres utilisateurs » activé, et reste ouvert jusqu'à l'étape 8.

7. **Chercher le réseau** :

   ```bash
   nmcli device wifi list --rescan yes
   ```

   Attendu : le nom du réseau dans la colonne `SSID`, avec son `BSSID` (l'identifiant de la borne, `AA:BB:CC:DD:EE:FF`) et un `SIGNAL`. Absent : vérifier que l'écran du partage est ouvert, attendre quelques secondes et relancer. Toujours absent : un réseau masqué se connecte par son nom (étape 8), et un pays non réglé (étape 4) vide la liste.

8. **Se connecter** :

   ```bash
   sudo nmcli --ask device wifi connect "<nom du réseau>"
   ```

   `--ask` demande le mot de passe à l'invite `Password:`, sans l'afficher : il se tape dans la session SSH, il n'entre ni dans l'historique du shell ni dans la liste des processus, ce qui arriverait avec `password <mot de passe>` sur la ligne de commande.
   Attendu : `Device 'wlan0' successfully activated with '<uuid>'.` NetworkManager enregistre un profil du même nom que le réseau, avec la reconnexion automatique, dans `/etc/NetworkManager/system-connections/` (lisible par root seulement).
   Un nom difficile à taper, comme l'apostrophe typographique (’) des noms d'iPhone : mettre à sa place le `BSSID` de l'étape 7 (non rejouée ici), `sudo nmcli --ask device wifi connect AA:BB:CC:DD:EE:FF`. Un réseau masqué (non rejouée ici) : ajouter `hidden yes` à la fin. Un mot de passe mal tapé (non rejouée ici) : supprimer le profil créé avec `sudo nmcli connection delete "<nom du réseau>"`, puis recommencer.

9. **Vérifier la connexion** :

   ```bash
   nmcli device status
   ip -br address show wlan0
   curl -sI --max-time 10 --interface wlan0 https://deb.debian.org | head -1
   ```

   La ligne `curl --interface wlan0` : non rejouée ici ; `--interface wlan0` force le test par le Wi-Fi (voir « Câble et Wi-Fi ensemble »).
   Attendu : `wlan0` en `connected` ; des adresses sur `wlan0` ; une ligne `HTTP/… 200` (ou une redirection `30x`), preuve qu'internet passe par le Wi-Fi. Sur une box, une adresse IPv4 `192.168.…` ; sur un partage d'iPhone ordinaire, `172.20.10.x` ; sur un partage dont l'opérateur est en IPv6 seul, il **peut** n'y avoir aucune adresse IPv4 (voir « Un opérateur en IPv6 seul »), seulement des adresses IPv6 globales (pas `fe80::`).

10. **Relever l'adresse du Pi sur ce réseau** dans la sortie de `ip -br address show wlan0` : elle sert à l'étape 11 si le nom `.local` ne passe pas.
    Attendu : une ligne `wlan0` à l'état `UP`, avec au moins une adresse autre que `fe80::` ; la noter (IPv4 si elle existe, sinon l'IPv6 globale).

11. **Retirer le câble et revenir par le Wi-Fi** : défaire la voie stable si elle a servi (Rollback), débrancher le câble, mettre l'ordinateur sur le même réseau (Wi-Fi, ou USB pour le partage d'un iPhone), puis (le nom à travers un partage : non rejouée ici) :

    ```bash
    ssh -i ~/.ssh/id_ed25519_raspi marmotte-dev.local
    ```

    Attendu : l'invite du Pi. Si le nom ne répond pas, utiliser l'adresse de l'étape 10 (non rejouée ici avec `HostKeyAlias`) :

    ```bash
    ssh -i ~/.ssh/id_ed25519_raspi -o HostKeyAlias=marmotte-dev.local <utilisateur>@<adresse>
    ```

    `HostKeyAlias` réutilise l'empreinte déjà acceptée pour le nom ; sans lui, ssh demande de confirmer l'empreinte, parce que l'adresse est nouvelle pour lui : c'est le même Pi, répondre `yes`. Constaté le 2026-12-20 : SSH par l'adresse IPv6 du Pi a répondu du premier coup, le Mac relié à l'iPhone en USB et le Pi sur le Wi-Fi du partage ; pour le nom, voir « Le nom `.local` à travers un partage ».

## Vérification

- `nmcli connection show` liste le profil du réseau, de type `wifi` ; `nmcli -f connection.autoconnect connection show "<nom du profil>"` répond `yes` (non rejouées ici).
- De bout en bout (non rejouée ici) : sans câble, `sudo reboot` ; une minute plus tard, le Pi est revenu sur ce réseau tout seul et répond en SSH comme à l'étape 11. Pour un partage d'iPhone, garder l'écran du partage ouvert pendant le redémarrage.

## Rollback / Annulation

Tout est réversible.

- **Oublier le réseau** (non rejouée ici) : `sudo nmcli connection delete "<nom du profil>"`, depuis une session qui ne passe pas par ce réseau (par le câble, ou un autre réseau), sinon la session tombe avec lui.
- **Le pays du Wi-Fi** : le laisser, il ne gêne rien ; ou en régler un autre avec `sudo raspi-config nonint do_wifi_country <code du pays>` (non rejouée ici).
- **La voie stable** (non rejouée ici) : sur un Mac, couper le Partage Internet dans Réglages Système > Général > Partage ; sous Linux, `nmcli connection delete cable-pi`.

## Points d'attention

- **Si SSH ne répond jamais** (étape 2, aussi après l'étape 3) :
  - le câble est enfoncé aux deux bouts, les voyants du port du Pi sont allumés, le Pi est alimenté ; attendre 2 minutes après l'allumage ;
  - `ssh -v -i ~/.ssh/id_ed25519_raspi marmotte-dev.local` (non rejouée ici) montre où ça s'arrête : `Could not resolve hostname` = le nom ne passe pas (secours `fe80`, étape 2) ; `Operation timed out` (Mac) / `Connection timed out` (Linux) ou `No route to host` = pas de lien ou pas d'adresse (câble, étape 3) ; `Permission denied (publickey)` = la clé n'est pas sur le Pi ;
  - clé absente du Pi : l'y installer depuis un ordinateur qui y a déjà accès, en ajoutant sa clé publique à `~/.ssh/authorized_keys` ; `ssh-copy-id` depuis le nouvel ordinateur ne marche que si le Pi accepte le mot de passe ;
  - un profil `eth0` laissé sur une adresse manuelle par un essai précédent empêche le lien de se faire tout seul : le remettre en automatique depuis un autre accès au Pi, `sudo nmcli connection modify "<profil eth0>" ipv4.method auto` (non rejouée ici).
- **Le mot de passe** : jamais sur la ligne de commande, dans un fichier du dépôt ou un message. NetworkManager le garde dans le profil, lisible par root seulement.
- **L'iPhone cache son partage** aux appareils qui ne sont pas d'Apple tant que l'écran Partage de connexion n'est pas ouvert ; il peut aussi couper un partage resté sans appareil. Si le Pi ne retrouve pas le partage plus tard, rouvrir cet écran.
- **Un opérateur en IPv6 seul** : le partage **peut** ne donner aucune adresse IPv4 (le 2026-12-20, le Mac relié à ce partage n'avait que `192.0.0.2`, une adresse technique, et l'IPv4 du Pi n'a pas été relevée) ; un partage d'iPhone ordinaire donne `172.20.10.x`. Les sites se joignent quand même par leur nom, en principe, l'annuaire de l'opérateur traduisant pour eux (DNS64, selon le réseau : `docs/runbooks/tester-le-nom-et-le-https.md`), mais pas par une adresse IPv4 écrite en chiffres. Effet sur le nom du babyphone : `docs/features/nom-et-https.md`.
- **Le nom `.local` à travers un partage** : non essayé le 2026-12-20 ; rien ne garantit qu'il passe d'un appareil en USB à un appareil en Wi-Fi. L'adresse de l'étape 10 marche, mais elle peut changer quand l'iPhone relance son partage : la relire sur le Pi, ou rebrancher le câble.
- **Câble et Wi-Fi ensemble** : NetworkManager préfère l'Ethernet pour sortir (métrique 100 contre 600 pour le Wi-Fi). Tant que le câble porte une adresse distribuée par l'ordinateur, le Pi passe donc par lui, d'où `--interface wlan0` à l'étape 9. La voie stable se défait à la fin et **ne reste jamais active** si le câble va ensuite sur une box : deux serveurs DHCP sur un même réseau le perturbent.
- **Plusieurs réseaux connus** : NetworkManager se connecte seul à l'un de ceux qui sont à portée. Pour en préférer un, `sudo nmcli connection modify "<nom du profil>" connection.autoconnect-priority 10` (0 par défaut, le plus grand gagne ; non rejouée ici).
- **Changer de réseau par SSH sans câble** : la session passe par le réseau qu'on coupe. Poser d'abord le filet de `docs/runbooks/tester-le-nom-et-le-https.md` (une minuterie qui ramène le Pi sur un réseau connu) ; avec le câble branché, il n'est pas utile.
- **Depuis le lot 9** : un réseau s'ajoute depuis l'app ou la page de configuration (`docs/features/reseau.md` ; sur le Pi, à venir avec `nmcli`). Cette procédure reste le recours sans app. Le Pi prendra alors la main sur son Wi-Fi : `systemctl stop marmotte-web` avant d'agir à la main.

## Références

- `docs/runbooks/tester-le-nom-et-le-https.md` : essais sur un partage de connexion, filet SSH avant un changement de réseau.
- `docs/features/nom-et-https.md` : partage de connexion, IPv6 seul, DNS64.
- `docs/plans/resultats-tests-prealables.md` : le Pi de dev.
- Plan directeur, lot 9 : `docs/plans/2026-11-19-plan-directeur-v1.md`.
- Voir aussi : le manuel de `nmcli` (https://networkmanager.dev/docs/api/latest/nmcli.html) et la configuration de Raspberry Pi OS (https://www.raspberrypi.com/documentation/computers/configuration.html).
