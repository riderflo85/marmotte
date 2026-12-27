# Procédure : dépanner le Wi-Fi du Pi (aide-mémoire nmcli)

Dernière vérification : 2026-12-25 · df52d1d

## Résumé

Les commandes `nmcli` à retenir, et la marche à suivre quand le Pi ne se reconnecte pas seul à un partage de connexion, ou le perd après une ou deux minutes. La cause de ces coupures n'est **pas connue** : les réglages ci-dessous visent les suspects habituels. Aucune commande de cette page n'a été rejouée sur le Pi. Pour un réseau jamais enregistré, voir `ajouter-un-reseau-wifi-au-pi-sans-ecran.md`.

*Amendé le 2026-12-26 (lot 9)* : le web pilote lui-même le Wi-Fi (`docs/features/reseau.md` ; essayé en partie sur le Pi) : faire `systemctl stop marmotte-web` avant d'agir à la main, sinon il peut défaire le réglage, et ne pas toucher au profil du Wi-Fi de configuration.

## Prérequis

- [ ] Une session SSH sur le Pi, de préférence **par le câble** : sinon couper le Wi-Fi coupe la session.
- [ ] Le nom du profil (`<profil>`), lu avec `nmcli connection show`.
- [ ] Pour un iPhone : « Autoriser d'autres utilisateurs » activé, écran « Partage de connexion » ouvert pendant que le Pi se connecte.

## Vue d'ensemble

```mermaid
flowchart TD
    PC[PC] -->|SSH par le câble| NM
    subgraph PI[Pi]
        NM[NetworkManager] --> WLAN[wlan0]
    end
    WLAN -->|Wi-Fi| TEL[Partage de connexion ou box]
```

*Le câble garde la main sur le Pi pendant qu'on touche au Wi-Fi.*

### Voir

| Commande | Effet |
|---|---|
| `nmcli device status` | état de `wlan0` et `eth0` |
| `nmcli device wifi list --rescan yes` | réseaux à portée, signal, canal, BSSID |
| `nmcli connection show` | profils enregistrés (`--active` : ceux en cours) |
| `nmcli connection show "<profil>"` | réglages d'un profil |
| `ip -br address show wlan0` | adresses du Pi |
| `iw dev wlan0 link` | fréquence, débit et signal du lien |
| `iw dev wlan0 get power_save` | économie d'énergie du Wi-Fi |

### Agir

| Commande | Effet |
|---|---|
| `sudo nmcli --ask device wifi connect "<nom>"` | rejoindre un nouveau réseau |
| `sudo nmcli connection up "<profil>"` | rejoindre un réseau connu |
| `sudo nmcli connection down "<profil>"` | se déconnecter, sans reconnexion automatique ensuite |
| `sudo nmcli device reapply wlan0` | réappliquer le profil |
| `sudo nmcli radio wifi off` / `on` | couper / rallumer la radio |
| `sudo nmcli connection delete "<profil>"` | oublier le réseau |
| `sudo nmcli connection modify "<profil>" <réglage> <valeur>` | changer un réglage |

## Étapes

```mermaid
flowchart TD
    A[1. Noter les réglages] --> B[2. Régler le profil]
    B --> C[3. Se reconnecter]
    C --> D{Coupure à nouveau ?}
    D -->|non| E[Terminé]
    D -->|oui| F[4. Lire les journaux]
```

*Les journaux servent seulement si les réglages ne suffisent pas.*

1. **Noter les valeurs actuelles**, pour pouvoir revenir en arrière :

   ```bash
   nmcli -f connection.autoconnect,connection.autoconnect-retries,connection.autoconnect-priority,802-11-wireless.powersave connection show "<profil>"
   ```

   Attendu : quatre lignes. Valeurs par défaut : `yes`, `-1`, `0`, `0 (default)`.

2. **Régler le profil** :

   ```bash
   sudo nmcli connection modify "<profil>" \
     connection.autoconnect yes \
     connection.autoconnect-retries 0 \
     connection.autoconnect-priority 10 \
     802-11-wireless.powersave 2
   ```

   Attendu : aucune sortie. `retries 0` = essayer sans fin (au lieu de 4 fois) ; `priority 10` = préférer ce réseau ; `powersave 2` = pas d'économie d'énergie.

3. **Se reconnecter**, écran du partage ouvert :

   ```bash
   sudo nmcli connection up "<profil>"
   ```

   Attendu : `Connection successfully activated`.

4. **Si ça coupe encore**, juste après la coupure :

   ```bash
   sudo journalctl -u NetworkManager -u wpa_supplicant --since "10 min ago" --no-pager
   sudo dmesg -T | grep -iE "brcmf|wlan0|voltage" | tail -20
   ```

   Attendu : la ligne qui précède la coupure. Pistes à y chercher : déconnexion demandée par le téléphone, expiration DHCP (possible avec un opérateur en IPv6 seul), erreur de la puce Wi-Fi (`brcmf`), sous-tension.

## Vérification

`nmcli device status` montre `wlan0` en `connected` ; 5 minutes plus tard, c'est toujours le cas, et `iw dev wlan0 get power_save` répond `Power save: off`. Couper puis réactiver le partage : le Pi revient seul.

## Rollback / Annulation

Tout est réversible : remettre les valeurs notées à l'étape 1 avec `nmcli connection modify`. Par défaut :

```bash
sudo nmcli connection modify "<profil>" connection.autoconnect-retries -1 connection.autoconnect-priority 0 802-11-wireless.powersave 0
```

## Points d'attention

- `down`, `delete` et `radio wifi off` coupent une session SSH qui passe par le Wi-Fi. Sans câble, poser d'abord le filet de `tester-le-nom-et-le-https.md`.
- En 2,4 GHz, la caméra se fige (constat du lot 7) : préférer le 5 GHz pour le live.
- Le mot de passe se tape à l'invite de `--ask`, jamais sur la ligne de commande.

## Références

- Voir aussi : `ajouter-un-reseau-wifi-au-pi-sans-ecran.md`, `tester-le-nom-et-le-https.md`.
- [Manuel de nmcli](https://networkmanager.dev/docs/api/latest/nmcli.html), [réglages d'un profil](https://networkmanager.dev/docs/api/latest/nm-settings-nmcli.html).
