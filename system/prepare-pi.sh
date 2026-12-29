#!/usr/bin/env bash
# Prépare le Pi pour le live : ffmpeg, go2rtc (utilisateur et service), micro partagé (ALSA dsnoop), lignes de
# /boot/firmware/config.txt ; puis pour le nom et le HTTPS (lot 7) : nginx, le pare-feu (nftables), un réglage du noyau,
# le dossier de l'app, certbot et sa minuterie ; puis nos trois services, leur dossier d'exécution et la règle polkit qui
# laisse `just deploy` les arrêter et les relancer (et donne au web ses droits : relancer go2rtc, redémarrer le Pi,
# piloter NetworkManager) ; puis pour le réseau
# (lot 9) : iw, dnsmasq, le pays du Wi-Fi, la radio et la redirection des noms du Wi-Fi de configuration. Le reste
# (l'utilisateur de Marmotte, le GPIO, l'image) viendra au lot 11.
#
# À lancer sur le Pi avec les droits de root, depuis le compte de l'utilisateur de Marmotte (celui de `just deploy`, pas
# root : certbot et le dossier de l'app sont à lui) : `sudo bash system/prepare-pi.sh` (du PC : `just prepare-pi`).
# Relançable sans risque : chaque étape vérifie avant d'agir et dit ce qu'elle a fait ; un second passage ne change rien,
# sauf si go2rtc a réécrit sa configuration entre-temps (le web change le préchargement) : le script la remet comme dans
# le dépôt et relance go2rtc.
# Aucune mise à jour du système (`apt upgrade`) : seul ce qui manque est installé (D71).
set -euo pipefail
# Bash 5.2 remplace un « & » du texte de remplacement (${texte//a/b&c}) par le texte trouvé : éteint, pour les noms et
# les chemins remplis dans les unités et dans nginx.conf.
shopt -u patsub_replacement 2>/dev/null || true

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
# Lignes à garder dans config.txt : le micro I2S ; GPIO 17 (filtre IR-Cut) relâché au démarrage, donc en mode jour ; et
# GPIO 27 (bouton de réinitialisation, broche 13, vers la masse) en entrée tirée vers le haut : relâché, il se lit haut ;
# le capteur SHT31-D (I2C, broches 3 et 5, adresse 0x44), lu par le pilote sht3x du noyau.
BOOT_LINES=("dtparam=i2s=on" "dtparam=i2c_arm=on" "dtoverlay=googlevoicehat-soundcard" "dtoverlay=i2c-sensor,sht3x"
    "gpio=17=ip,pn" "gpio=27=ip,pu")
# Le nom et le HTTPS : le dossier d'où nginx sert l'app (celui où `just deploy` l'envoie), les fichiers installés, et la
# version de certbot et de son extension Infomaniak (installés par uv : celle de Debian est trop ancienne).
APP_DIR="/srv/marmotte/frontend"
SYSCTL_CONF="/etc/sysctl.d/60-marmotte.conf"
NFTABLES_CONF="/etc/nftables.conf"
NGINX_CONF="/etc/nginx/nginx.conf"
CERTBOT_SERVICE="/etc/systemd/system/marmotte-certbot.service"
CERTBOT_TIMER="/etc/systemd/system/marmotte-certbot.timer"
CERTBOT_VERSION="5.10.0"
CERTBOT_INFOMANIAK_VERSION="0.3.3"
# Nos trois services, leur dossier d'exécution (/run/marmotte) et la règle polkit.
SERVICES=(marmotte-web marmotte-detection marmotte-notifications)
TMPFILES_CONF="/etc/tmpfiles.d/marmotte.conf"
POLKIT_RULES="/etc/polkit-1/rules.d/50-marmotte.rules"
# Le réseau : le pays du Wi-Fi et la redirection des noms du Wi-Fi de configuration.
WIFI_COUNTRY="FR"
DNSMASQ_CONF="/etc/NetworkManager/dnsmasq-shared.d/marmotte.conf"

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source_config="${script_dir}/go2rtc/go2rtc.yaml"
source_unit="${script_dir}/go2rtc/go2rtc.service"
source_asound="${script_dir}/alsa/asound.conf"
source_sysctl="${script_dir}/sysctl/60-marmotte.conf"
source_nftables="${script_dir}/nftables/nftables.conf"
source_certbot_service="${script_dir}/certbot/marmotte-certbot.service"
source_certbot_timer="${script_dir}/certbot/marmotte-certbot.timer"
source_nginx="${script_dir}/nginx/nginx.conf"
source_tmpfiles="${script_dir}/marmotte/marmotte.tmpfiles.conf"
source_polkit="${script_dir}/polkit/50-marmotte.rules"
source_dnsmasq="${script_dir}/networkmanager/marmotte-dnsmasq.conf"

# Étape en cours, écrite devant chaque message.
step="démarrage"
# Passent à 1 quand le redémarrage du Pi, ou celui de go2rtc, devient nécessaire.
reboot_needed=0
restart_needed=0
# Fichier de travail (unité ou nginx.conf rempli, vérifié avant d'être copié) : créé plus bas, effacé à la sortie.
scratch=""

say() {
    printf '[%s] %s\n' "$step" "$*"
}

die() {
    printf '[%s] ERREUR : %s\n' "$step" "$*" >&2
    exit 1
}

cleanup() {
    # Un téléchargement interrompu ou refusé ne reste pas là, ni le fichier de travail.
    rm -f -- "$GO2RTC_PART"
    if [ -n "$scratch" ]; then
        rm -f -- "$scratch"
    fi
}
trap cleanup EXIT

# Remplit les champs @…@ d'un fichier du dépôt et l'installe (root, 0644) s'il diffère ; met `installed` à 1 s'il l'a
# copié. Se sert du fichier de travail `scratch`.
install_filled() {
    local source="$1" target="$2" text
    text="$(<"$source")"
    text="${text//@USER@/$marmotte_user}"
    text="${text//@GROUP@/$marmotte_group}"
    text="${text//@HOME@/$marmotte_home}"
    printf '%s\n' "$text" >"$scratch"
    if cmp -s -- "$scratch" "$target"; then
        installed=0
        say "${target} déjà identique à celui du dépôt (rempli pour ${marmotte_user})"
    else
        install -o root -g root -m 0644 -- "$scratch" "$target"
        installed=1
        say "${target} installé (utilisateur ${marmotte_user})"
    fi
}

sha256_of() {
    sha256sum -- "$1" | cut -d ' ' -f 1
}

# --- Vérifications avant de toucher à quoi que ce soit ---

say "machine préparée : $(hostname)"
[ "$(id -u)" -eq 0 ] || die "droits de root requis : sudo bash ${BASH_SOURCE[0]}"
[ "$(uname -m)" = "aarch64" ] || die "ce script prépare un Raspberry Pi en 64 bits (aarch64), pas $(uname -m)"
for file in "$source_config" "$source_unit" "$source_asound" "$source_sysctl" "$source_nftables" \
    "$source_certbot_service" "$source_certbot_timer" "$source_nginx" "$source_tmpfiles" "$source_polkit" \
    "$source_dnsmasq" \
    "${script_dir}/marmotte/marmotte-web.service" "${script_dir}/marmotte/marmotte-detection.service" \
    "${script_dir}/marmotte/marmotte-notifications.service"; do
    [ -f "$file" ] || die "fichier introuvable : ${file} (le dossier system/ est-il complet ?)"
done
[ -f "$BOOT_CONFIG" ] || die "${BOOT_CONFIG} est introuvable : ce n'est pas un Raspberry Pi OS récent ?"
# L'utilisateur de Marmotte : celui qui a lancé sudo. Le certificat, le dossier de l'app et le back sont à lui.
marmotte_user="${SUDO_USER:-}"
if [ -z "$marmotte_user" ] || [ "$marmotte_user" = "root" ]; then
    die "lancer ce script par sudo depuis le compte de l'utilisateur de Marmotte (celui de just deploy), pas depuis root"
fi
# `|| true` : un utilisateur inconnu (getent sort en 2) doit arriver au die ci-dessous, pas arrêter le script sans un mot.
marmotte_home="$(getent passwd "$marmotte_user" | cut -d : -f 6 || true)"
[ -n "$marmotte_home" ] && [ -d "$marmotte_home" ] || die "le dossier personnel de ${marmotte_user} est introuvable"
marmotte_group="$(id -gn "$marmotte_user")"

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

# --- 6. Les lignes de config.txt (micro I2S, capteur I2C, GPIO 17 et 27) ---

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
        printf '[all]\n# Marmotte : micro I2S, capteur, filtre IR-Cut et bouton (system/prepare-pi.sh)\n' >>"$BOOT_CONFIG"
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

# --- 8. Les paquets nginx et nftables ---

step="paquets nginx et nftables"
missing_packages=()
for package in nginx nftables; do
    if [ "$(dpkg-query --show --showformat="\${Status}" "$package" 2>/dev/null)" = "install ok installed" ]; then
        say "${package} déjà installé"
    else
        missing_packages+=("$package")
    fi
done
if [ "${#missing_packages[@]}" -gt 0 ]; then
    say "installation de ${missing_packages[*]} (sans mise à jour du reste du système)"
    if ! DEBIAN_FRONTEND=noninteractive apt-get install --no-upgrade -y "${missing_packages[@]}"; then
        die "l'installation a échoué ; si les listes de paquets sont périmées : sudo apt-get update, puis relancer"
    fi
    say "installé : ${missing_packages[*]}"
    case " ${missing_packages[*]} " in
        *" nginx "*)
            say "nginx démarre aussitôt avec la page par défaut de Debian (port 80) ; la dernière étape y met la configuration"
            say "de Marmotte, une fois le certificat obtenu"
            ;;
        *) ;;
    esac
fi

# --- 9. Le dossier de l'app ---

step="dossier de l'app"
# Il est à l'utilisateur, et pas seulement modifiable par lui : `just deploy` l'envoie par rsync -a --chmod=D755,F644,
# qui change l'heure et les droits du dossier lui-même. nginx (www-data) y lit des dossiers 0755 et des fichiers 0644.
if [ "$(stat -c '%U:%G %a' "$APP_DIR" 2>/dev/null)" = "${marmotte_user}:${marmotte_group} 755" ]; then
    say "${APP_DIR} déjà à ${marmotte_user}, droits 0755"
else
    install -d -o root -g root -m 0755 "$(dirname -- "$APP_DIR")"
    install -d -o "$marmotte_user" -g "$marmotte_group" -m 0755 "$APP_DIR"
    say "${APP_DIR} prêt : à ${marmotte_user}, droits 0755 (just deploy y envoie l'app)"
fi

# --- 10. Le réglage du noyau (sysctl) ---

step="sysctl"
if cmp -s -- "$source_sysctl" "$SYSCTL_CONF"; then
    say "${SYSCTL_CONF} déjà identique à celui du dépôt"
else
    install -o root -g root -m 0644 -- "$source_sysctl" "$SYSCTL_CONF"
    sysctl --load="$SYSCTL_CONF" || die "sysctl refuse ${SYSCTL_CONF}"
    say "${SYSCTL_CONF} installé depuis le dépôt et appliqué"
fi

# --- 11. Le pare-feu (nftables) ---

step="pare-feu"
firewall_changed=0
firewall_loaded=0
if cmp -s -- "$source_nftables" "$NFTABLES_CONF"; then
    say "${NFTABLES_CONF} déjà identique à celui du dépôt"
else
    # Vérifié (par le noyau aussi) avant de remplacer l'ancien : un fichier refusé laisse le pare-feu comme il est.
    if ! nft_output="$(nft --check --file "$source_nftables" 2>&1)"; then
        printf '%s\n' "$nft_output" >&2
        die "nft refuse ${source_nftables} : ${NFTABLES_CONF} et le pare-feu sont inchangés"
    fi
    if [ -f "$NFTABLES_CONF" ]; then
        if [ -e "${NFTABLES_CONF}.bak" ]; then
            say "l'ancien ${NFTABLES_CONF} diffère, mais ${NFTABLES_CONF}.bak existe déjà : il n'est pas écrasé"
        else
            cp -p -- "$NFTABLES_CONF" "${NFTABLES_CONF}.bak"
            say "l'ancien ${NFTABLES_CONF} est gardé dans ${NFTABLES_CONF}.bak"
        fi
    fi
    install -o root -g root -m 0644 -- "$source_nftables" "$NFTABLES_CONF"
    firewall_changed=1
    say "${NFTABLES_CONF} installé depuis le dépôt (vérifié par nft --check avant la copie)"
fi
if systemctl is-enabled --quiet nftables.service; then was_enabled=1; else was_enabled=0; fi
if systemctl is-active --quiet nftables.service; then was_active=1; else was_active=0; fi
systemctl enable --now nftables.service || die "nftables ne démarre pas : journalctl -u nftables -n 30 --no-pager"
if [ "$was_enabled" -eq 0 ]; then
    say "activé au démarrage du Pi"
fi
if [ "$was_active" -eq 0 ]; then
    firewall_loaded=1
    say "démarré : les règles de Marmotte sont chargées"
else
    # Le fichier a changé, ou une relance précédente a copié le fichier sans que le rechargement ait réussi (ou nftables
    # tournait déjà avec le fichier de Debian) : la table n'est alors pas dans le noyau.
    firewall_reload=""
    if [ "$firewall_changed" -eq 1 ]; then
        firewall_reload="le fichier a changé"
    elif ! nft list table inet marmotte >/dev/null 2>&1; then
        firewall_reload="la table inet marmotte n'est pas chargée dans le noyau"
    fi
    if [ -n "$firewall_reload" ]; then
        # reload relit le fichier d'un seul bloc (jamais sans règles) ; restart viderait aussi celles de NetworkManager.
        systemctl reload nftables.service || die "nftables ne se recharge pas : journalctl -u nftables -n 30 --no-pager"
        firewall_loaded=1
        say "rechargé (${firewall_reload}) : les règles de Marmotte sont en place"
    else
        say "déjà actif, rien à changer"
    fi
fi
if [ "$firewall_loaded" -eq 1 ]; then
    say "ATTENTION : avant de fermer cette session SSH, en ouvrir une seconde : le pare-feu doit la laisser entrer"
fi

# --- 12. certbot (installé par uv, comme l'utilisateur) ---

step="certbot"
uv_bin="${marmotte_home}/.local/bin/uv"
[ -x "$uv_bin" ] || die "uv est absent de ${uv_bin} : l'installer pour ${marmotte_user} (just deploy s'en sert aussi)"
certbot_wanted="certbot v${CERTBOT_VERSION} [with: certbot-dns-infomaniak==${CERTBOT_INFOMANIAK_VERSION}]"
tool_list="$(sudo -u "$marmotte_user" -H -- "$uv_bin" tool list --show-with 2>/dev/null || true)"
if grep -qxF -- "$certbot_wanted" <<<"$tool_list"; then
    say "${certbot_wanted} déjà installé"
else
    say "installation de certbot ${CERTBOT_VERSION} et de son extension Infomaniak ${CERTBOT_INFOMANIAK_VERSION}"
    say "par uv, pour ${marmotte_user}"
    if ! sudo -u "$marmotte_user" -H -- "$uv_bin" tool install "certbot==${CERTBOT_VERSION}" \
        --with "certbot-dns-infomaniak==${CERTBOT_INFOMANIAK_VERSION}"; then
        die "l'installation a échoué (réseau ?), relancer pour un nouvel essai"
    fi
    say "installé dans ${marmotte_home}/.local/bin/certbot"
fi

# --- 13. La minuterie du renouvellement ---

step="minuterie du certificat"
units_changed=0
timer_changed=0
# L'unité du dépôt a deux champs : l'utilisateur et son dossier.
unit_text="$(<"$source_certbot_service")"
unit_text="${unit_text//@USER@/$marmotte_user}"
unit_text="${unit_text//@HOME@/$marmotte_home}"
scratch="$(mktemp)"
printf '%s\n' "$unit_text" >"$scratch"
if cmp -s -- "$scratch" "$CERTBOT_SERVICE"; then
    say "${CERTBOT_SERVICE} déjà identique à celle du dépôt (remplie pour ${marmotte_user})"
else
    install -o root -g root -m 0644 -- "$scratch" "$CERTBOT_SERVICE"
    units_changed=1
    say "${CERTBOT_SERVICE} installée (utilisateur ${marmotte_user}, dossier ${marmotte_home})"
fi
if cmp -s -- "$source_certbot_timer" "$CERTBOT_TIMER"; then
    say "${CERTBOT_TIMER} déjà identique à celle du dépôt"
else
    install -o root -g root -m 0644 -- "$source_certbot_timer" "$CERTBOT_TIMER"
    units_changed=1
    timer_changed=1
    say "${CERTBOT_TIMER} installée"
fi
if [ "$units_changed" -eq 1 ]; then
    systemctl daemon-reload
    say "systemd relu"
fi
if systemctl is-enabled --quiet marmotte-certbot.timer; then was_enabled=1; else was_enabled=0; fi
if systemctl is-active --quiet marmotte-certbot.timer; then was_active=1; else was_active=0; fi
systemctl enable --now marmotte-certbot.timer
if [ "$was_enabled" -eq 0 ]; then
    say "activée au démarrage du Pi"
fi
if [ "$was_active" -eq 0 ]; then
    say "démarrée"
elif [ "$timer_changed" -eq 1 ]; then
    # Un daemon-reload ne change pas le calendrier d'une minuterie qui tourne.
    systemctl restart marmotte-certbot.timer
    say "relancée (son calendrier a changé)"
else
    say "déjà active, rien à changer"
fi

# --- 14. Nos trois services ---

step="services"
# Le dossier d'exécution d'abord : les services y écrivent dès leur lancement.
install_filled "$source_tmpfiles" "$TMPFILES_CONF"
systemd-tmpfiles --create "$TMPFILES_CONF" || die "systemd-tmpfiles refuse ${TMPFILES_CONF}"
say "/run/marmotte est en place"
[ -d "$(dirname -- "$POLKIT_RULES")" ] || die "polkit est absent : sudo apt-get install polkitd, puis relancer"
install_filled "$source_polkit" "$POLKIT_RULES"
changed_services=()
for service in "${SERVICES[@]}"; do
    install_filled "${script_dir}/marmotte/${service}.service" "/etc/systemd/system/${service}.service"
    if [ "$installed" -eq 1 ]; then
        changed_services+=("$service")
    fi
done
if [ "${#changed_services[@]}" -gt 0 ]; then
    systemctl daemon-reload
    say "systemd relu"
fi
for service in "${SERVICES[@]}"; do
    if systemctl is-enabled --quiet "${service}.service"; then was_enabled=1; else was_enabled=0; fi
    # « activating » compte : avec Type=notify, tout le démarrage, pendant lequel une unité changée doit aussi être relancée.
    state=$(systemctl is-active "${service}.service" || true)
    if [ "$state" = active ] || [ "$state" = activating ]; then was_active=1; else was_active=0; fi
    systemctl enable "${service}.service"
    # --no-block : avec Type=notify, systemctl attendrait que le programme soit prêt.
    systemctl start --no-block "${service}.service"
    if [ "$was_enabled" -eq 0 ]; then
        say "${service} activé au démarrage du Pi"
    fi
    if [ ! -x "${marmotte_home}/marmotte/backend/.venv/bin/python" ]; then
        say "${service} pas encore démarré : le back n'est pas déployé (just deploy le lancera)"
    elif [ "$was_active" -eq 0 ]; then
        say "${service} : démarrage demandé (s'il ne devient pas actif : journalctl -u ${service} -n 30 --no-pager)"
    elif [[ " ${changed_services[*]-} " == *" ${service} "* ]]; then
        systemctl restart --no-block "${service}.service"
        say "${service} : relance demandée (son unité a changé)"
    else
        say "${service} déjà actif ou en train de démarrer, rien à changer"
    fi
done

# --- 15. Le réseau ---

# Rien ici ne change la connexion en cours ni ne relance NetworkManager : la session SSH peut passer par lui. Les droits
# du web sur le réseau sont dans la règle polkit de l'étape 14.
step="réseau"
missing_packages=()
for package in iw dnsmasq-base; do
    if [ "$(dpkg-query --show --showformat="\${Status}" "$package" 2>/dev/null)" = "install ok installed" ]; then
        say "${package} déjà installé"
    else
        missing_packages+=("$package")
    fi
done
if [ "${#missing_packages[@]}" -gt 0 ]; then
    say "installation de ${missing_packages[*]} (sans mise à jour du reste du système)"
    if ! DEBIAN_FRONTEND=noninteractive apt-get install --no-upgrade -y "${missing_packages[@]}"; then
        die "l'installation a échoué ; si les listes de paquets sont périmées : sudo apt-get update, puis relancer"
    fi
    say "installé : ${missing_packages[*]}"
fi
if [ "$(raspi-config nonint get_wifi_country 2>/dev/null || true)" = "$WIFI_COUNTRY" ]; then
    say "pays du Wi-Fi déjà réglé sur ${WIFI_COUNTRY}"
else
    raspi-config nonint do_wifi_country "$WIFI_COUNTRY" || die "raspi-config refuse le pays ${WIFI_COUNTRY}"
    say "pays du Wi-Fi réglé sur ${WIFI_COUNTRY}"
fi
# Une radio coupée à la main le reste au redémarrage, et le web n'a pas le droit de la rallumer.
if [ "$(LC_ALL=C nmcli radio wifi)" = "enabled" ]; then
    say "radio Wi-Fi déjà allumée"
else
    nmcli radio wifi on || die "la radio Wi-Fi ne s'allume pas : nmcli radio"
    say "radio Wi-Fi allumée"
fi
# Lu par dnsmasq à chaque ouverture du Wi-Fi de configuration : rien à recharger.
if cmp -s -- "$source_dnsmasq" "$DNSMASQ_CONF"; then
    say "${DNSMASQ_CONF} déjà identique à celui du dépôt"
else
    install -d -o root -g root -m 0755 "$(dirname -- "$DNSMASQ_CONF")"
    install -o root -g root -m 0644 -- "$source_dnsmasq" "$DNSMASQ_CONF"
    say "${DNSMASQ_CONF} installé depuis le dépôt"
fi
setup_wifi_missing=0
profile_names="$(nmcli -g NAME connection show)" || die "NetworkManager ne répond pas : nmcli connection show"
if grep -qxF -- "marmotte-setup" <<<"$profile_names"; then
    say "Wi-Fi de configuration déjà créé (profil marmotte-setup)"
else
    setup_wifi_missing=1
    say "pas encore de Wi-Fi de configuration : après just deploy, lancer just setup-wifi depuis le PC"
fi

# --- 16. nginx ---

step="nginx"
# Le nom du site est celui de MARMOTTE_APP_URL, dans le .env du back que `just deploy` envoie sur le Pi : cette seule
# ligne est lue, la dernière si elle y est deux fois (comme python-dotenv).
env_file="${marmotte_home}/marmotte/backend/.env"
app_url=""
if [ -f "$env_file" ]; then
    app_url="$(sed -n -E "s/^(export[[:space:]]+)?MARMOTTE_APP_URL[[:space:]]*=[[:space:]]*[\"']?([^\"'#[:space:]]*).*/\2/p" "$env_file" | tail -n 1)"
fi
server_name="${app_url#https://}"
server_name="${server_name%/}"
cert_dir="${marmotte_home}/.config/marmotte/letsencrypt/live/${server_name}"
nginx_skip=""
if [ -z "$app_url" ]; then
    nginx_skip="MARMOTTE_APP_URL manque dans ${env_file} : y écrire MARMOTTE_APP_URL=https://<nom>, sans port"
elif [ "$server_name" = "$app_url" ] || ! [[ "$server_name" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]]; then
    nginx_skip="MARMOTTE_APP_URL vaut ${app_url} : y écrire https://<nom>, sans port (nginx sert sur 443) ni chemin"
elif [ ! -f "${cert_dir}/fullchain.pem" ] || [ ! -f "${cert_dir}/privkey.pem" ]; then
    nginx_skip="pas de certificat dans ${cert_dir} : l'obtenir à la main une première fois (voir le runbook du lot 7,"
    nginx_skip+=" docs/runbooks/tester-le-nom-et-le-https.md)"
fi
if [ -n "$nginx_skip" ]; then
    say "étape sautée : ${nginx_skip}"
    say "nginx garde sa configuration actuelle"
else
    nginx_text="$(<"$source_nginx")"
    nginx_text="${nginx_text//@SERVER_NAME@/$server_name}"
    nginx_text="${nginx_text//@CERT_DIR@/$cert_dir}"
    printf '%s\n' "$nginx_text" >"$scratch"
    nginx_changed=0
    if cmp -s -- "$scratch" "$NGINX_CONF"; then
        say "${NGINX_CONF} déjà identique à celle du dépôt (remplie pour ${server_name})"
    else
        # Vérifiée avant de remplacer l'ancienne : un fichier refusé laisse nginx sur celle qu'il sert déjà.
        if ! nginx_output="$(nginx -t -c "$scratch" 2>&1)"; then
            printf '%s\n' "$nginx_output" >&2
            die "nginx refuse la configuration pour ${server_name} : ${NGINX_CONF} est inchangée, nginx garde l'ancienne"
        fi
        if [ -f "$NGINX_CONF" ]; then
            if [ -e "${NGINX_CONF}.bak" ]; then
                say "l'ancienne ${NGINX_CONF} diffère, mais ${NGINX_CONF}.bak existe déjà : elle n'est pas écrasée"
            else
                cp -p -- "$NGINX_CONF" "${NGINX_CONF}.bak"
                say "l'ancienne ${NGINX_CONF} est gardée dans ${NGINX_CONF}.bak"
            fi
        fi
        install -o root -g root -m 0644 -- "$scratch" "$NGINX_CONF"
        nginx_changed=1
        say "${NGINX_CONF} installée pour ${server_name} (vérifiée par nginx -t avant la copie)"
    fi
    if systemctl is-enabled --quiet nginx.service; then was_enabled=1; else was_enabled=0; fi
    if systemctl is-active --quiet nginx.service; then was_active=1; else was_active=0; fi
    systemctl enable --now nginx.service || die "nginx ne démarre pas : journalctl -u nginx -n 30 --no-pager"
    if [ "$was_enabled" -eq 0 ]; then
        say "activé au démarrage du Pi"
    fi
    if [ "$was_active" -eq 0 ]; then
        say "démarré"
    else
        # Le fichier a changé, ou une relance précédente l'a copié sans que le rechargement ait réussi : nginx sert alors
        # encore l'ancienne configuration, et rien n'écoute sur 443.
        nginx_reload=""
        if [ "$nginx_changed" -eq 1 ]; then
            nginx_reload="le fichier a changé"
        elif [ -z "$(ss -Hltn 'sport = :443')" ]; then
            nginx_reload="rien n'écoute sur le port 443"
        fi
        if [ -n "$nginx_reload" ]; then
            # Un rechargement garde les connexions en cours (un live ouvert).
            systemctl reload nginx.service || die "nginx ne se recharge pas : journalctl -u nginx -n 30 --no-pager"
            say "rechargé (${nginx_reload})"
        else
            say "déjà actif, rien à changer"
        fi
    fi
fi

step="fin"
if [ "$reboot_needed" -eq 1 ]; then
    say "TERMINÉ, mais le redémarrage est nécessaire : sudo reboot"
fi
if [ -n "$nginx_skip" ]; then
    say "TERMINÉ, mais nginx reste à configurer : ${nginx_skip}"
    say "à faire, puis relancer just prepare-pi"
fi
if [ "$setup_wifi_missing" -eq 1 ]; then
    say "TERMINÉ, mais le Wi-Fi de configuration reste à créer : just setup-wifi, après just deploy"
fi
if [ "$reboot_needed" -eq 0 ] && [ -z "$nginx_skip" ] && [ "$setup_wifi_missing" -eq 0 ]; then
    say "terminé, rien d'autre à faire"
fi
