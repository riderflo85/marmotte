#!/usr/bin/env bash
# Construit l'image de Marmotte et son fichier de mise à jour : Raspberry Pi OS Lite officiel, mis à jour, que
# mender-convert transforme en une carte à deux copies du système et une partition de données.
#
# À lancer avec les droits de root sur une machine ARM 64 bits qui a Docker (la CI : .github/workflows/image.yml) :
#   sudo system/image/build.sh --build-id <id> --kind trial|release [--defect none|panic|frozen|migration] [--minimal]
# --defect fabrique exprès une image qui ne démarre pas, pour essayer le retour arrière ; --minimal laisse Marmotte de
# côté. Écrit dans system/image/out/ : marmotte-<id>.img.xz, marmotte-<id>.mender et packages.txt.
set -euo pipefail
# Les classes de caractères de l'identifiant sans les lettres accentuées.
export LC_ALL=C

# Un fichier joint à une version GitHub fait moins de 2 Go.
MAX_FILE_BYTES=2000000000
# La place qu'il faut à la mise à jour des paquets, puis à l'installation du client Mender.
ROOTFS_IMAGE_SIZE="6G"

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
out_dir="${script_dir}/out"
# shellcheck source=/dev/null
source "${script_dir}/versions.env"

# Étape en cours, écrite devant chaque message.
step="démarrage"
# Dossier de travail, montages (dans l'ordre) et périphérique loop : défaits à la sortie.
work=""
mounts=()
loop=""

say() {
    printf '[%s] %s\n' "$step" "$*"
}

die() {
    printf '[%s] ERREUR : %s\n' "$step" "$*" >&2
    exit 1
}

usage="usage : build.sh --build-id <id> --kind trial|release [--defect none|panic|frozen|migration] [--minimal]"

build_id=""
kind=""
defect="none"
minimal=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-id | --kind | --defect)
            [ "$#" -ge 2 ] || die "$1 attend une valeur. ${usage}"
            case "$1" in
                --build-id) build_id="$2" ;;
                --kind) kind="$2" ;;
                --defect) defect="$2" ;;
            esac
            shift 2
            ;;
        --minimal)
            minimal=1
            shift
            ;;
        *) die "option inconnue : $1. ${usage}" ;;
    esac
done
[[ "$build_id" =~ ^[0-9A-Za-z.-]+$ ]] || die "--build-id manque ou contient autre chose que 0-9 A-Z a-z . - . ${usage}"
case "$kind" in
    trial) ;;
    release) die "--kind release n'existe pas encore : le fichier de mise à jour n'est pas signé" ;;
    *) die "--kind vaut trial ou release. ${usage}" ;;
esac
case "$defect" in
    none | panic | frozen) ;;
    migration) die "--defect migration n'existe pas encore : Marmotte n'est pas installé dans l'image" ;;
    *) die "--defect vaut none, panic, frozen ou migration. ${usage}" ;;
esac
[ "$minimal" -eq 1 ] || die "seule l'image minimale (--minimal) se construit pour l'instant"
[ "$(id -u)" -eq 0 ] || die "à lancer avec les droits de root (sudo)"
[ "$(uname -m)" = "aarch64" ] || die "à lancer sur une machine ARM 64 bits : l'image est préparée par chroot"

cleanup() {
    local status=$? i
    set +e
    # Du dernier au premier ; un montage occupé est détaché quand même, pour ne rien laisser sur la machine.
    for ((i = ${#mounts[@]} - 1; i >= 0; i--)); do
        umount "${mounts[i]}" || umount -l "${mounts[i]}"
    done
    if [ -n "$loop" ]; then
        losetup -d "$loop"
    fi
    if [ -n "$work" ]; then
        # --one-file-system : ne descend jamais dans un montage qui serait resté (/dev, /proc, l'image).
        rm -rf --one-file-system -- "$work"
    fi
    exit "$status"
}
trap cleanup EXIT

# mount_on <arguments de mount, le point de montage en dernier>
mount_on() {
    mount "$@"
    mounts+=("${!#}")
}

# En marche normale, un démontage qui échoue arrête la construction : l'image ne serait peut-être pas entière.
unmount_last() {
    umount "${mounts[-1]}"
    unset 'mounts[-1]'
}

# download <adresse> <empreinte SHA-256> <fichier>
download() {
    curl --fail --silent --show-error --location --retry 3 --output "$3" "$1"
    printf '%s  %s\n' "$2" "$3" | sha256sum --check --quiet - || die "empreinte SHA-256 inattendue pour $1"
}

in_root() {
    chroot "$root" /usr/bin/env DEBIAN_FRONTEND=noninteractive "$@"
}

# Sous /var/tmp et non /tmp, qui peut être en mémoire vive : il reçoit plusieurs Go.
work="$(mktemp -d /var/tmp/marmotte-image.XXXXXX)"
root="${work}/root"
image="${work}/input/raspios.img"
mkdir -p "$root" "${work}/input" "${work}/deploy" "${work}/assets" "${work}/logs" "$out_dir"

step="image"
say "construction ${build_id} (${kind}, défaut : ${defect})"
df -h "$work"
download "$RASPIOS_URL" "$RASPIOS_SHA256" "${image}.xz"
xz --decompress "${image}.xz"
truncate -s "$ROOTFS_IMAGE_SIZE" "$image"
parted -s "$image" resizepart 2 100%
loop="$(losetup --find --show --partscan "$image")"
udevadm settle
# resize2fs exige un système de fichiers vérifié ; e2fsck rend 1 quand il a corrigé.
e2fsck -f -p "${loop}p2" || [ "$?" -eq 1 ]
resize2fs "${loop}p2"

step="système"
mount_on "${loop}p2" "$root"
mount_on "${loop}p1" "${root}/boot/firmware"
mount_on --bind /dev "${root}/dev"
mount_on --bind /dev/pts "${root}/dev/pts"
mount_on -t proc proc "${root}/proc"
mount_on --bind /sys "${root}/sys"
# Le resolv.conf de la machine de construction, le temps d'apt ; celui de l'image, lien ou fichier, est mis de côté
# pour que le montage ne suive pas un lien hors de l'image.
resolv="${root}/etc/resolv.conf"
had_resolv=0
if [ -e "$resolv" ] || [ -L "$resolv" ]; then
    mv -- "$resolv" "${resolv}.marmotte"
    had_resolv=1
fi
touch "$resolv"
mount_on --bind /etc/resolv.conf "$resolv"
# Aucun service ne démarre pendant l'installation des paquets.
printf '#!/bin/sh\nexit 101\n' >"${root}/usr/sbin/policy-rc.d"
chmod 755 "${root}/usr/sbin/policy-rc.d"

say "mise à jour des paquets"
in_root apt-get update
# --with-new-pkgs : chaque noyau de Raspberry Pi OS est un paquet au nom neuf, sans lui le noyau resterait l'ancien.
in_root apt-get upgrade --with-new-pkgs -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold
# La mise à jour d'openssh-server crée une identité SSH : aucune ne doit se retrouver dans une image publiée.
rm -f -- "${root}/etc/ssh/"ssh_host_*_key*

if [ "$minimal" -eq 1 ]; then
    # machine-id vidé (mender-convert.config), plus rien ne crée l'identité SSH au premier démarrage.
    ssh_unit="${root}/usr/lib/systemd/system/ssh.service"
    grep -qE '^ExecStartPre=.*sshd -t' "$ssh_unit" || die "« sshd -t » introuvable dans ssh.service"
    sed -i '/^ExecStartPre=.*sshd -t/i ExecStartPre=/usr/bin/ssh-keygen -A' "$ssh_unit"
fi

rm -f -- "${root}/usr/sbin/policy-rc.d"
in_root apt-get clean

if [ "$defect" != "none" ]; then
    step="défaut"
    # Le noyau lance /sbin/init, un lien vers systemd : c'est le fichier au bout qu'il faut remplacer.
    [ "$(in_root readlink -f /sbin/init)" = "/usr/lib/systemd/systemd" ] || die "/sbin/init ne mène pas à systemd"
    case "$defect" in
        panic) printf '#!/bin/sh\nexit 1\n' >"${work}/defect-init" ;;
        frozen) printf '#!/bin/sh\nexec sleep infinity\n' >"${work}/defect-init" ;;
    esac
    install -m 755 "${work}/defect-init" "${root}/usr/lib/systemd/systemd"
    say "image cassée exprès : ${defect}"
fi

step="démontage"
unmount_last # resolv.conf
rm -f -- "$resolv"
if [ "$had_resolv" -eq 1 ]; then
    mv -- "${resolv}.marmotte" "$resolv"
fi
while [ "${#mounts[@]}" -gt 0 ]; do
    unmount_last
done
losetup -d "$loop"
loop=""
df -h "$work"

step="conversion"
download "$UBOOT_URL" "$UBOOT_SHA256" "${work}/assets/${UBOOT_URL##*/}"
# /dev et --privileged : mender-convert monte les partitions qu'il fabrique.
docker run --rm --privileged --cap-add=SYS_MODULE \
    -v /dev:/dev \
    -v /lib/modules:/lib/modules:ro \
    -v "${work}/input:/mender-convert/input" \
    -v "${work}/deploy:/mender-convert/deploy" \
    -v "${work}/assets:/mender-convert/assets:ro" \
    -v "${work}/logs:/mender-convert/logs" \
    -v "${script_dir}/mender-convert.config:/mender-convert/configs/marmotte_config:ro" \
    --env MENDER_ARTIFACT_NAME="$build_id" \
    --env MARMOTTE_MENDER_CLIENT_VERSION="$MENDER_CLIENT_VERSION" \
    --env MARMOTTE_MENDER_FLASH_VERSION="$MENDER_FLASH_VERSION" \
    --env MARMOTTE_MENDER_SETUP_VERSION="$MENDER_SETUP_VERSION" \
    --env MARMOTTE_MENDER_SNAPSHOT_VERSION="$MENDER_SNAPSHOT_VERSION" \
    --env MARMOTTE_MENDER_CLIENT_VERSION_INVENTORY_SCRIPT_VERSION="$MENDER_CLIENT_VERSION_INVENTORY_SCRIPT_VERSION" \
    --env MARMOTTE_MENDER_DATA_DIR_SERVICE_SHA256="$MENDER_DATA_DIR_SERVICE_SHA256" \
    "$MENDER_CONVERT_IMAGE" \
    --disk-image input/raspios.img \
    --config configs/raspberrypi/uboot/debian/raspberrypi4_trixie_64bit_config \
    --config configs/marmotte_config || {
    status=$?
    cat "${work}/logs/convert.log" >&2 || true # absent si le conteneur n'a pas démarré
    say "mender-convert a échoué (son journal est au-dessus)" >&2
    exit "$status"
}
rm -f -- "$image"
df -h "$work"

name="marmotte-${build_id}"
if [ "$defect" != "none" ]; then
    # mender-convert installe des paquets après nous : le défaut doit être encore là dans le système qu'il a produit.
    debugfs -R "cat /usr/lib/systemd/systemd" "${work}/deploy/${name}.ext4" | cmp -s - "${work}/defect-init" ||
        die "le défaut « ${defect} » n'est plus dans l'image convertie"
fi
# La copie du système seul, que mender-convert dépose aussi, ne sert pas.
rm -f -- "${work}/deploy/${name}.ext4"

step="fichiers"
xz -T0 --stdout "${work}/deploy/${name}.img" >"${out_dir}/${name}.img.xz"
rm -f -- "${work}/deploy/${name}.img"
mv -- "${work}/deploy/${name}.mender" "${out_dir}/${name}.mender"
mv -- "${work}/deploy/packages.txt" "${out_dir}/packages.txt"
# Lisibles par l'étape qui les dépose, qui n'est pas root.
chmod 644 "${out_dir}/${name}.img.xz" "${out_dir}/${name}.mender" "${out_dir}/packages.txt"
df -h "$work"
ls -l "$out_dir"
for file in "${out_dir}/${name}.img.xz" "${out_dir}/${name}.mender"; do
    [ "$(stat -c %s "$file")" -lt "$MAX_FILE_BYTES" ] || die "${file} atteint 2 Go : GitHub le refuserait"
done
say "terminé"
