#!/usr/bin/env bash
# Prépare le Pi pour le live : ffmpeg, go2rtc (utilisateur et service), micro partagé (ALSA dsnoop), lignes de
# /boot/firmware/config.txt. Le reste (nos trois services, l'utilisateur de Marmotte, le GPIO, NetworkManager, l'image)
# viendra au lot 11.
#
# À lancer sur le Pi avec les droits de root : `sudo bash system/prepare-pi.sh` (depuis le PC : `just prepare-pi`).
# Relançable sans risque : chaque étape vérifie avant d'agir et dit ce qu'elle a fait ; un second passage ne change rien,
# sauf si go2rtc a réécrit sa configuration entre-temps (le web change le préchargement) : le script la remet comme dans
# le dépôt et relance go2rtc.
# Aucune mise à jour du système (`apt upgrade`) : seul ce qui manque est installé (D71).
set -euo pipefail

GO2RTC_VERSION="1.9.15"
GO2RTC_URL="https://github.com/AlexxIT/go2rtc/releases/download/v${GO2RTC_VERSION}/go2rtc_linux_arm64"
# Empreinte SHA-256 du binaire arm64 que GitHub donne pour cette version.
GO2RTC_SHA256="af416f22b21a24ab83b8d78642190b4932ae695b4e386853f11d1b0319781763"
GO2RTC_BIN="/usr/local/bin/go2rtc"
GO2RTC_PART="/usr/local/bin/go2rtc.part"
GO2RTC_USER="go2rtc"
GO2RTC_HOME="/var/lib/go2rtc"
GO2RTC_CONFIG="${GO2RTC_HOME}/go2rtc.yaml"
GO2RTC_UNIT="/etc/systemd/system/go2rtc.service"
ASOUND_CONF="/etc/asound.conf"
BOOT_CONFIG="/boot/firmware/config.txt"
# Lignes à garder dans config.txt : le micro I2S, et GPIO 17 (filtre IR-Cut) relâché au démarrage, donc en mode jour.
BOOT_LINES=("dtparam=i2s=on" "dtoverlay=googlevoicehat-soundcard" "gpio=17=ip,pn")

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source_config="${script_dir}/go2rtc/go2rtc.yaml"
source_unit="${script_dir}/go2rtc/go2rtc.service"
source_asound="${script_dir}/alsa/asound.conf"

# Étape en cours, écrite devant chaque message.
step="démarrage"
# Passent à 1 quand le redémarrage du Pi, ou celui de go2rtc, devient nécessaire.
reboot_needed=0
restart_needed=0

say() {
    printf '[%s] %s\n' "$step" "$*"
}

die() {
    printf '[%s] ERREUR : %s\n' "$step" "$*" >&2
    exit 1
}

cleanup() {
    # Un téléchargement interrompu ou refusé ne reste pas là.
    rm -f -- "$GO2RTC_PART"
}
trap cleanup EXIT

sha256_of() {
    sha256sum -- "$1" | cut -d ' ' -f 1
}

# --- Vérifications avant de toucher à quoi que ce soit ---

say "machine préparée : $(hostname)"
[ "$(id -u)" -eq 0 ] || die "droits de root requis : sudo bash ${BASH_SOURCE[0]}"
[ "$(uname -m)" = "aarch64" ] || die "ce script prépare un Raspberry Pi en 64 bits (aarch64), pas $(uname -m)"
for file in "$source_config" "$source_unit" "$source_asound"; do
    [ -f "$file" ] || die "fichier introuvable : ${file} (le dossier system/ est-il complet ?)"
done
[ -f "$BOOT_CONFIG" ] || die "${BOOT_CONFIG} est introuvable : ce n'est pas un Raspberry Pi OS récent ?"

# --- 1. ffmpeg (la source du son de go2rtc) ---

step="ffmpeg"
if command -v ffmpeg >/dev/null 2>&1; then
    say "déjà installé"
else
    say "installation (sans mise à jour du reste du système)"
    if ! DEBIAN_FRONTEND=noninteractive apt-get install --no-upgrade -y ffmpeg; then
        die "l'installation a échoué ; si les listes de paquets sont périmées : sudo apt-get update, puis relancer"
    fi
    say "installé"
fi

# --- 2. Le binaire de go2rtc ---

step="binaire go2rtc"
current_sha256=""
if [ -f "$GO2RTC_BIN" ]; then
    current_sha256="$(sha256_of "$GO2RTC_BIN")"
fi
if [ "$current_sha256" = "$GO2RTC_SHA256" ]; then
    say "go2rtc ${GO2RTC_VERSION} déjà en place"
else
    command -v curl >/dev/null 2>&1 || die "curl est absent : sudo apt-get install curl"
    say "téléchargement de go2rtc ${GO2RTC_VERSION} (arm64)"
    if ! curl --fail --silent --show-error --location --max-time 300 --output "$GO2RTC_PART" "$GO2RTC_URL"; then
        die "le téléchargement de ${GO2RTC_URL} a échoué (réseau ?) : binaire inchangé"
    fi
    downloaded_sha256="$(sha256_of "$GO2RTC_PART")"
    if [ "$downloaded_sha256" != "$GO2RTC_SHA256" ]; then
        die "empreinte SHA-256 inattendue pour ${GO2RTC_URL} (${downloaded_sha256}) : téléchargement jeté, binaire inchangé"
    fi
    chmod 0755 "$GO2RTC_PART"
    # Un renommage remplace le binaire d'un seul coup, même si go2rtc tourne : l'ancien processus garde l'ancien fichier.
    mv -f -- "$GO2RTC_PART" "$GO2RTC_BIN"
    restart_needed=1
    say "go2rtc ${GO2RTC_VERSION} installé dans ${GO2RTC_BIN}"
fi

# --- 3. L'utilisateur système de go2rtc ---

step="utilisateur ${GO2RTC_USER}"
if id "$GO2RTC_USER" >/dev/null 2>&1; then
    say "existe déjà"
    # video : la caméra (rpicam-vid) ; audio : le micro partagé (dsnoop).
    user_groups=" $(id -nG "$GO2RTC_USER") "
    for group in video audio; do
        case "$user_groups" in
            *" ${group} "*) ;;
            *)
                usermod --append --groups "$group" "$GO2RTC_USER"
                say "ajouté au groupe ${group}"
                restart_needed=1
                ;;
        esac
    done
else
    useradd --system --user-group --no-create-home --home-dir "$GO2RTC_HOME" --shell /usr/sbin/nologin \
        --groups video,audio "$GO2RTC_USER"
    say "créé (utilisateur système sans connexion, groupes video et audio)"
fi

# --- 4. La configuration de go2rtc ---

step="configuration go2rtc"
# go2rtc réécrit ce fichier quand le web change le préchargement : le dossier lui appartient.
home_existed=1
if [ ! -d "$GO2RTC_HOME" ]; then
    home_existed=0
fi
install -d -o "$GO2RTC_USER" -g "$GO2RTC_USER" -m 0750 "$GO2RTC_HOME"
if [ "$home_existed" -eq 0 ]; then
    say "dossier ${GO2RTC_HOME} créé"
fi
if cmp -s -- "$source_config" "$GO2RTC_CONFIG"; then
    say "${GO2RTC_CONFIG} déjà identique à celle du dépôt"
else
    install -o "$GO2RTC_USER" -g "$GO2RTC_USER" -m 0640 -- "$source_config" "$GO2RTC_CONFIG"
    restart_needed=1
    say "${GO2RTC_CONFIG} copiée depuis le dépôt"
fi

# --- 5. Le micro partagé (ALSA) ---

step="micro partagé"
if cmp -s -- "$source_asound" "$ASOUND_CONF"; then
    say "${ASOUND_CONF} déjà identique à celui du dépôt"
else
    if [ -f "$ASOUND_CONF" ]; then
        if [ -e "${ASOUND_CONF}.bak" ]; then
            say "l'ancien ${ASOUND_CONF} diffère, mais ${ASOUND_CONF}.bak existe déjà : il n'est pas écrasé"
        else
            cp -p -- "$ASOUND_CONF" "${ASOUND_CONF}.bak"
            say "l'ancien ${ASOUND_CONF} est gardé dans ${ASOUND_CONF}.bak"
        fi
    fi
    install -o root -g root -m 0644 -- "$source_asound" "$ASOUND_CONF"
    # go2rtc rouvre le micro avec le nouveau fichier à sa relance (ci-dessous).
    restart_needed=1
    say "${ASOUND_CONF} installé depuis le dépôt (remplace l'ancien)"
    say "ATTENTION : un programme qui tient déjà l'ancien dsnoop (la détection, un go2rtc lancé à la main) garde un"
    say "segment de mémoire partagée sans ipc_gid, que l'utilisateur ${GO2RTC_USER} ne peut pas ouvrir : l'arrêter, ou"
    say "redémarrer le Pi, avant de partager le micro"
fi

# --- 6. Les lignes de config.txt (micro I2S, GPIO 17) ---

step="config.txt"
comment_written=0
for line in "${BOOT_LINES[@]}"; do
    if grep -qxF -- "$line" "$BOOT_CONFIG"; then
        say "${line} déjà présente"
        continue
    fi
    if [ "$comment_written" -eq 0 ]; then
        # Une dernière ligne sans fin de ligne collerait la première ligne ajoutée à elle.
        if [ -n "$(tail -c 1 "$BOOT_CONFIG")" ]; then
            printf '\n' >>"$BOOT_CONFIG"
        fi
        # Un fichier qui finit par un filtre de modèle (`[cm5]`, `[pi5]`…) réserverait à ce modèle les lignes ajoutées
        # derrière lui : `[all]` les rend valables pour tous, le Pi 4 compris. Écrit une seule fois, et seulement
        # quand une ligne est ajoutée : un second passage, qui n'ajoute rien, ne touche pas au fichier.
        printf '[all]\n# Marmotte : micro I2S et filtre IR-Cut (system/prepare-pi.sh)\n' >>"$BOOT_CONFIG"
        say "[all] écrite avant les lignes de Marmotte : elles valent pour tous les modèles"
        comment_written=1
    fi
    printf '%s\n' "$line" >>"$BOOT_CONFIG"
    reboot_needed=1
    say "${line} ajoutée à ${BOOT_CONFIG}"
done
if [ "$reboot_needed" -eq 1 ]; then
    say "redémarrage nécessaire : le Pi ne lit config.txt qu'au démarrage"
fi

# --- 7. Le service systemd de go2rtc ---

step="service go2rtc"
if cmp -s -- "$source_unit" "$GO2RTC_UNIT"; then
    say "${GO2RTC_UNIT} déjà identique à celle du dépôt"
else
    install -o root -g root -m 0644 -- "$source_unit" "$GO2RTC_UNIT"
    systemctl daemon-reload
    restart_needed=1
    say "${GO2RTC_UNIT} installée, systemd relu"
fi

if systemctl is-enabled --quiet go2rtc.service; then was_enabled=1; else was_enabled=0; fi
if systemctl is-active --quiet go2rtc.service; then was_active=1; else was_active=0; fi
# `enable --now` active le service au démarrage et le lance s'il ne tourne pas.
systemctl enable --now go2rtc.service
if [ "$was_enabled" -eq 0 ]; then
    say "activé au démarrage du Pi"
fi
if [ "$was_active" -eq 0 ]; then
    say "démarré"
elif [ "$restart_needed" -eq 1 ]; then
    systemctl restart go2rtc.service
    say "relancé (le binaire, la configuration, l'unité, les groupes ou le micro ont changé)"
else
    say "déjà actif, rien à changer"
fi
# Restart=always relance un go2rtc qui s'arrête : laisser passer RestartSec avant de conclure.
sleep 3
systemctl is-active --quiet go2rtc.service || die "go2rtc ne reste pas actif : journalctl -u go2rtc -n 30 --no-pager"
say "actif"

step="fin"
if [ "$reboot_needed" -eq 1 ]; then
    say "TERMINÉ, mais le redémarrage est nécessaire : sudo reboot"
else
    say "terminé, rien d'autre à faire"
fi
