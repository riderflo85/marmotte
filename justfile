# Commandes du projet Marmotte (https://just.systems) : `just --list` pour les voir toutes.

set shell := ["bash", "-euo", "pipefail", "-c"]

# Liste les commandes
default:
    @just --list

# Style et types : ruff, pyright, ESLint, tsc, Prettier
lint:
    cd backend && uv run ruff check --config pyproject.toml . ../scripts && uv run ruff format --check --config pyproject.toml . ../scripts && uv run pyright . ../scripts
    cd frontend && npm run lint && npm run typecheck && npm run format:check

# Tests sans le matériel, le modèle ni le banc complet (comme la CI)
test:
    # Cinq processus, chacun avec sa base ; un test à la fois, pour répartir les plus longs. Pas de `--dist loadfile` : les tests qui vident la base doivent passer en dernier.
    cd backend && uv run pytest -n 5 --maxschedchunk 1 -m "not hardware and not model and not bench"
    cd backend && uv run pytest ../scripts
    cd frontend && npx vitest --run

# Lance le service web en développement (API, SSE, boucle du web), rechargé à chaque changement du code
web:
    cd backend && uv run uvicorn marmotte.asgi:application --reload --timeout-graceful-shutdown 3

# Exporte le schéma OpenAPI du back dans frontend/openapi.json, puis en génère le client typé de l'app (frontend/src/api/generated/)
api:
    cd backend && uv run python manage.py export_api_schema
    cd frontend && npm run api:generate

# Lance go2rtc 1.9.15 pour le live sur le PC, avec la fausse caméra et un bip (ffmpeg requis) ; le télécharge au premier lancement
go2rtc:
    #!/usr/bin/env bash
    set -euo pipefail
    shopt -u patsub_replacement 2>/dev/null || true
    root="{{justfile_directory()}}"
    bin="$root/backend/.data/bin/go2rtc"
    url="https://github.com/AlexxIT/go2rtc/releases/download/v1.9.15/go2rtc_linux_amd64"
    sha256="20b46c6910734cb05ecefb234066f36868ff19b42ba1418a7a32e13a3e035712"
    config="$root/backend/.data/go2rtc.yaml"
    # Téléchargé s'il manque ou si son empreinte diffère ; l'empreinte du téléchargement est vérifiée avant de le rendre exécutable.
    if ! { [ -x "$bin" ] && echo "$sha256  $bin" | sha256sum --check --status; }; then
        mkdir -p "$root/backend/.data/bin"
        curl --fail --silent --show-error --location --max-time 300 --output "$bin.part" "$url"
        if ! echo "$sha256  $bin.part" | sha256sum --check --status; then
            echo "Empreinte SHA-256 inattendue pour $url : $bin.part n'est pas utilisé (supprime-le)." >&2
            exit 1
        fi
        chmod +x "$bin.part"
        mv "$bin.part" "$bin"
    fi
    # Le dossier d'exécution est celui des réglages (le même que les services), qui y lisent le fichier de simulation. `-v 0` : sans lui, le shell écrit « N objects imported automatically » sur la sortie standard.
    run_dir="$(cd "$root/backend" && uv run python manage.py shell -v 0 -c "from django.conf import settings; print(settings.RUN_DIR)")"
    # go2rtc réécrit sa configuration quand le préchargement change : une copie neuve à chaque lancement, le fichier suivi par Git reste propre.
    template="$(<"$root/system/go2rtc/go2rtc.dev.yaml")"
    template="${template//@BACKEND_DIR@/$root/backend}"
    template="${template//@RUN_DIR@/$run_dir}"
    printf '%s\n' "$template" > "$config"
    exec "$bin" -config "$config"

# Arguments dans l'ordre : `just deploy <hôte> <clé ssh>`. Une clé absente est ignorée (avec un avertissement) : ssh essaie alors ses clés habituelles.
# Construit l'app et l'envoie, puis envoie le back sur le Pi de dev (sans le .env ni le modèle YAMNet du PC), services arrêtés, installe ses dépendances, applique les migrations, affiche la version et relance les services
deploy host="marmotte-dev.local" key="~/.ssh/id_ed25519_raspi":
    #!/usr/bin/env bash
    set -euo pipefail
    # nginx sert l'app depuis /srv/marmotte/frontend, un dossier de fichiers ordinaires (nginx refuse les liens symboliques), et les services tournent par systemd, les deux mis en place par `just prepare-pi` : on s'arrête avant de construire s'il manque l'un des deux ; si ssh échoue, son propre message est affiché au-dessus.
    if ! ssh -i "{{key}}" "{{host}}" 'test -w /srv/marmotte/frontend && test -e /etc/systemd/system/marmotte-web.service'; then
        echo "/srv/marmotte/frontend n'est pas modifiable ou les services manquent sur {{host}} : lancer d'abord \`just prepare-pi\`." >&2
        exit 1
    fi
    # L'app est construite sur le PC (le Pi n'a pas Node.js), puis envoyée à nginx.
    (cd frontend && npm ci && npm run build)
    rsync -a --delete --chmod=D755,F644 -e "ssh -i {{key}}" frontend/dist/ "{{host}}:/srv/marmotte/frontend/"
    # Les services sont arrêtés pendant l'envoi du back et les migrations, puis relancés à la sortie de la recette, échec compris. La règle polkit de `just prepare-pi` évite le mot de passe.
    restart_services() {
        status=$?
        # Un programme qui plante en boucle paraît actif entre deux relances : NRestarts le trahit.
        if ! ssh -i "{{key}}" "{{host}}" bash -s <<'EOF'
    # --no-block : avec Type=notify, systemctl attendrait que chaque programme soit prêt ; on attend ici, 90 s au plus.
    systemctl start --no-block marmotte-web marmotte-detection marmotte-notifications
    for _ in $(seq 90); do
        states=$(systemctl is-active marmotte-web marmotte-detection marmotte-notifications)
        grep -qvx active <<<"$states" || break
        sleep 1
    done
    # 20 s : plus que le chien de garde de la détection (15 s), qui a ainsi le temps d'agir ; pas celui du web (30 s).
    sleep 20
    for service in marmotte-web marmotte-detection marmotte-notifications; do
        if [ "$(systemctl is-active "$service")" != active ] || [ "$(systemctl show -p NRestarts --value "$service")" != 0 ]; then
            echo "ATTENTION : $service n'est pas actif ou a été relancé : journalctl -u $service -n 30 --no-pager" >&2
        fi
    done
    EOF
        then
            echo "Les services n'ont pas pu être relancés ni vérifiés sur {{host}}." >&2
            # Le code de sortie reste celui du premier échec.
            if [ "$status" -eq 0 ]; then status=1; fi
        fi
        exit "$status"
    }
    trap restart_services EXIT
    ssh -i "{{key}}" "{{host}}" 'systemctl stop marmotte-web marmotte-detection marmotte-notifications'
    # Les fichiers exclus ne sont ni envoyés ni effacés par --delete : le Pi garde son modèle téléchargé.
    rsync -a --delete --mkpath -e "ssh -i {{key}}" \
        --exclude .venv --exclude .data --exclude .env --exclude __pycache__ \
        --exclude .pytest_cache --exclude .ruff_cache \
        --exclude 'models/*.tflite' --exclude 'models/*.part' \
        backend/ "{{host}}:marmotte/backend/"
    # Shell de connexion (-l) : uv est dans ~/.local/bin, ajouté au PATH par ~/.profile.
    ssh -i "{{key}}" "{{host}}" bash -l -s <<'EOF'
    set -euo pipefail
    cd ~/marmotte/backend
    uv sync --locked
    uv run python manage.py migrate
    uv run python -c "from marmotte.__version__ import __version__; print(__version__)"
    EOF

# Arguments dans l'ordre : `just prepare-pi <hôte> <clé ssh>`. Le mot de passe de sudo, s'il est demandé, se tape dans ce terminal.
# Envoie system/ sur le Pi de dev et y lance le script de préparation (ffmpeg, go2rtc, micro partagé, config.txt, nginx, pare-feu, certbot et sa minuterie, dossier de l'app, nos trois services, réseau) ; relançable sans risque
prepare-pi host="marmotte-dev.local" key="~/.ssh/id_ed25519_raspi":
    #!/usr/bin/env bash
    set -euo pipefail
    rsync -a --delete --mkpath -e "ssh -i {{key}}" system/ "{{host}}:marmotte/system/"
    # -t : un terminal pour sudo et pour la sortie du script.
    ssh -t -i "{{key}}" "{{host}}" "sudo bash marmotte/system/prepare-pi.sh"

# Arguments dans l'ordre : `just setup-wifi <hôte> <clé ssh> [--replace]` (--replace : un nouveau mot de passe s'il est perdu).
# Node dans le shell, comme pour `just deploy`. À lancer par le câble ou le réseau de la maison, jamais par le Wi-Fi du Pi
# lui-même : la session serait coupée avant l'affichage du mot de passe.
# Crée le Wi-Fi de configuration sur le Pi de dev et affiche une seule fois son mot de passe et son QR code
setup-wifi host="marmotte-dev.local" key="~/.ssh/id_ed25519_raspi" replace="":
    #!/usr/bin/env bash
    set -euo pipefail
    # La valeur finit dans une commande lancée sur le Pi : rien d'autre que --replace.
    case {{quote(replace)}} in
        "" | --replace) ;;
        *)
            echo "Troisième argument inconnu : seul --replace est accepté." >&2
            exit 1
            ;;
    esac
    # Vérifié avant de créer quoi que ce soit : sans Node ni uqr, le mot de passe serait perdu à peine tiré.
    if ! (cd frontend && node -e 'import("uqr")'); then
        echo "Node ou le paquet uqr manque : \`nvm use\` puis \`npm ci\` dans frontend/." >&2
        exit 1
    fi
    # Le mot de passe ne passe que par ce tube. Un échec sur le Pi écrit son message et arrête la recette (pipefail).
    ssh -i "{{key}}" "{{host}}" 'cd marmotte/backend && .venv/bin/python manage.py create_setup_wifi --json {{replace}}' \
        | node frontend/scripts/wifiQr.mjs
