# Lot 11, partie 1 : l'image et le retour arrière — plan détaillé

**Goal:** une image à flasher et un fichier de mise à jour signé, fabriqués par la CI ; les données du babyphone à part ; une mise à jour ratée ou jamais validée rend l'ancienne version, nid intact (issue #13).

**Architecture:** la CI ouvre l'image officielle de Raspberry Pi OS, y lance `prepare-pi.sh --image`, installe Marmotte dans `/opt/marmotte`, puis mender-convert en fait une carte à deux copies du système et une partition `/data`. À chaque démarrage, `marmotte-prepare` (root, module Python `marmotte.prepare`, sans Django) range les fichiers déposés, prépare SSH, le mot de passe et nginx ; une unité à part donne sa propre base à chaque image. Le Pi de dev a le même rangement, sans A/B ni Mender.

**Tech Stack:** mender-convert 5.3.1 (conteneur Docker), client Mender 5.2.0, U-Boot, mender-artifact 4.4.2, Bash, systemd, Python 3.14 (bibliothèque standard et python-dotenv), uv 0.14.0, GitHub Actions (`ubuntu-24.04-arm`).

**Spec:** `docs/plans/2027-01-01-lot-11-partie-1-image-design.md`, validé par l'auteur le 2027-01-01. Le lire en entier avant une tâche.

## Global Constraints

- Voir `docs/plans/2026-11-19-plan-directeur-v1.md` (« Global Constraints ») et `CLAUDE.md` : typage complet, docstrings, un fichier par objet, tests en classes avec docstring et `# GIVEN / # WHEN / # THEN`, `noqa` et `ignore` jamais nus. Code et journal en anglais, scripts shell et documentation en français. Règles `tests.md` et `migrations.md`.
- Branche `feat/13-image-and-rollback`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit). Chaque push, pull request, secret ou environnement GitHub aussi.
- **Aucun secret, mot de passe, clé privée, domaine réel ni adresse** dans le dépôt, le journal de la CI ou l'image.
- **La partie lancée en root n'ouvre jamais une base et n'importe ni Django ni les réglages** (testé). Seul `marmotte-app` ouvre une base.
- **Aucun test ne lance `systemctl`, `fw_setenv`, `mender-update` ni `usermod`, et n'appelle internet** : commandes et dossiers injectés.
- Toute version téléchargée est fixée, avec son empreinte SHA-256, dans `system/image/versions.env` ou en tête de `prepare-pi.sh`. Exceptions : les paquets de Debian, de Raspberry Pi et de Mender, vérifiés par la signature de leur dépôt apt (ceux de Mender ont aussi une version fixée).
- **uv est toujours appelé par `/usr/local/bin/uv`** avec `UV_PYTHON_INSTALL_DIR=/opt/marmotte/python` (et, pour certbot, `UV_TOOL_DIR=/opt/marmotte/tools`, `UV_TOOL_BIN_DIR=/opt/marmotte/bin`) : un Python resté dans un dossier personnel serait invisible aux services.
- Une tâche est finie quand `just lint` et `just test` passent.
- **Ordre** : la tâche 1 d'abord, elle peut arrêter la partie. Les suivantes dans l'ordre.
- Valeurs :

| Sujet | Valeurs |
|---|---|
| Comptes | `marmotte` (la personne, image seulement), `marmotte-app` (services, UID et GID **850**, groupes `audio` et `gpio`, sans dossier personnel, `/usr/sbin/nologin`) |
| Programme | `/opt/marmotte/backend` (avec `.venv`), `/opt/marmotte/python` (Python de uv), `/opt/marmotte/tools` et `/opt/marmotte/bin` (certbot), `/usr/local/bin/uv`, `/srv/marmotte/frontend` ; à root dans l'image, au développeur sur le Pi de dev |
| Chemins donnés aux programmes | `/etc/marmotte/paths.env` : `MARMOTTE_ENV_FILE`, `MARMOTTE_DATA_DIR`, `MARMOTTE_RUN_DIR`, `MARMOTTE_DNS_CREDENTIALS` ; **dans l'image seulement** : `MARMOTTE_BUILD_ID`, `MARMOTTE_DATABASE_PATH` |
| `/data/marmotte` | `marmotte-app`, 0700 : `label_code`, clé VAPID, `databases/<identifiant>/marmotte.sqlite3`, `last_database` (sur le Pi de dev : `marmotte.sqlite3`) |
| `/data/settings` | `root:marmotte-app` 0750 : `marmotte.env` (`root:marmotte-app` 0640), `infomaniak.ini` (`marmotte-app` 0600, sinon certbot avertit) |
| `/data/certbot` | `marmotte-app` 0700 : `letsencrypt`, `letsencrypt-work`, `letsencrypt-logs` |
| `/data/networkmanager`, `/data/account` | root 0700 |
| `/data/ssh` | root 0755 : `ssh_host_ed25519_key` (0600), `authorized_keys` (0644) |
| Dépôt | `/boot/firmware/marmotte/` : `settings.env`, `infomaniak.ini`, `authorized_keys`, `password.txt` (empreinte `$y$` ou `$6$`) |
| Identifiant de construction | `<version>-<GITHUB_RUN_ID>.<GITHUB_RUN_ATTEMPT>` ; aussi le nom donné à Mender ; seuls `[0-9A-Za-z.-]` sont admis |
| Carte | copies de **5 120 Mio**, donc `MENDER_STORAGE_TOTAL_SIZE_MB=10904` (2 × 5 120 + démarrage 512 + données 128 + 24 d'alignement) |
| Démarrage bloqué | `panic=10` dans `cmdline.txt` ; `kernel_watchdog_timeout=60` dans `config.txt` (valeur à confirmer en tâche 1) |
| Limites | `marmotte-prepare` 120 s, `marmotte-database` 300 s ; fichier joint à une version : moins de 2 000 000 000 octets |
| Signature | ECDSA P-256 ; clés publiques `system/image/keys/release.pem` et `trial.pem` |

**Trouvé en préparant ce plan, et qui complète le design :**

- L'image officielle contient `uninitialized` dans `/etc/machine-id` : systemd prend alors chaque copie neuve pour un premier démarrage et **rejoue ses réglages d'usine** (services réactivés, identité SSH). Le fichier est vidé : un fichier vide n'est pas un premier démarrage (page `machine-id(5)`).
- La ligne `auto_initramfs=1` charge l'`initramfs` de la partition de démarrage, figé au flashage, et le mot `resize` de `cmdline.txt` sert à agrandir le système. Les deux sont retirés ; la tâche 1 vérifie que le Pi démarre sans eux.
- Un workflow lancé à la main doit exister sur `main` pour être proposé : **une toute petite pull request le pose d'abord** (tâche 1).
- Les services ne pourront plus écrire dans le dossier du code : le modèle YAMNet est téléchargé par `just deploy` et par la construction de l'image, et non plus par la détection au premier lancement.

## Review Focus

1. **Un fichier du dépôt écrit sous Windows** (fins de ligne CRLF, marque BOM) est accepté ; `settings.env.txt`, nom inconnu, reste en place et le journal le nomme (tâche 4, `test_a_file_written_on_windows_is_taken`, `test_an_unknown_name_is_left_and_said`).
2. **La carte ne reçoit qu'un nouveau mot de passe** : réglages, jeton et clé SSH restent (tâche 4, `test_a_lone_password_changes_nothing_else`).
3. **La partition des données ne se monte pas** : rien n'est écrit dans un `/data` du système, qui serait perdu à la mise à jour suivante, et nos services ne démarrent pas (tâche 4, `test_nothing_is_written_when_data_is_not_mounted`).
4. **Le courant est coupé pendant le déplacement des données du Pi de dev** : relancer `just prepare-pi` le finit, et les anciens dossiers sont intacts (tâche 7, `test_an_interrupted_move_starts_again`).
5. **Le brouillon du mois précédent n'a pas été publié** : la reconstruction s'arrête en le disant, sans l'écraser (tâche 9, `test_monthly_stops_on_a_waiting_draft`).

---

### Task 1: Une image minimale par la CI, et les essais sur le Pi (avec l'auteur)

**Files:**
- Create: `.github/workflows/image.yml`, `system/image/versions.env`, `system/image/build.sh`, `system/image/mender-convert.config`
- Modify: `docs/plans/resultats-tests-prealables.md` (section « Lot 11, partie 1 »)

**Interfaces:**
- Produces :
  - `system/image/build.sh --build-id <id> --kind trial|release [--defect none|panic|frozen|migration] [--minimal]`, lancé en root sur une machine ARM 64 bits ; il écrit dans `system/image/out/` (ignoré par Git) `marmotte-<id>.img.xz`, `marmotte-<id>.mender`, `packages.txt`.
  - `versions.env` : `RASPIOS_URL` (`…/raspios_lite_arm64-2026-12-24/2026-12-24-raspios-trixie-arm64-lite.img.xz`), `RASPIOS_SHA256=32c714792587ada27dc9fb56fce9fe6f5232705d2321635ee6866078427e8e34`, `MENDER_CONVERT_IMAGE=mendersoftware/mender-convert:5.3.1@sha256:2e5742e7bd5792ffc7893e9d6ae205be1534b31f926faac0ad4c3fa85cc7d658`, `MENDER_CLIENT_VERSION=5.2.0`, `MENDER_FLASH_VERSION=1.1.0`, `MENDER_SETUP_VERSION=1.0.4`, `MENDER_SNAPSHOT_VERSION=1.0.1`, `MENDER_CLIENT_VERSION_INVENTORY_SCRIPT_VERSION=6.1.0`, `MENDER_DATA_DIR_SERVICE_SHA256=953df6d284615168e208c706259ca4c34c634ef52db4610ffa54a8bce2f6071a`, `UBOOT_URL` (`https://downloads.mender.io/mender-convert/uboot/raspberrypi64/raspberrypi_arm64-2024.04.tar.gz`), `UBOOT_SHA256=b11bbd0822345bd1c9b4636a6f6b174f739c79342d3bb1ad5b960c22d836281d`, `MENDER_ARTIFACT_URL` (paquet `mender-artifact_4.4.2-1+ubuntu+noble_arm64.deb`), `MENDER_ARTIFACT_SHA256=4cfe7e6df1a68fee5ba832b407984eeaf49d662a4763dd0a1a16bea281f7052f`.

- [ ] **Step 1: Poser le workflow sur `main`** (branche `ci/image-workflow`, sa propre petite PR, **accord de l'auteur**) : `workflow_dispatch` avec les entrées `defect` (liste de choix) et `minimal` (booléen), `permissions: contents: read`, un seul job sur `ubuntu-24.04-arm` qui lance `sudo system/image/build.sh …` et dépose `out/` (`actions/upload-artifact@v7`, 7 jours). Commit : `ci: add the image workflow, started by hand`. Les étapes suivantes se lancent par `gh workflow run image.yml --ref feat/13-image-and-rollback`.
- [ ] **Step 2: Écrire `build.sh`**, dans cet ordre, `set -euo pipefail`, avec un `trap` qui démonte tout :
  1. télécharger l'image, vérifier son empreinte, la décompresser ; l'agrandir à 6 Gio (`truncate`, `parted resizepart`, `resize2fs`) ;
  2. monter les deux partitions, `/dev`, `/proc`, `/sys` et `resolv.conf` ; poser un `/usr/sbin/policy-rc.d` qui rend 101 (aucun service ne démarre) ; `apt-get update` et `apt-get upgrade --with-new-pkgs -y` (noyau compris) par `chroot`, puis effacer les clés SSH du système (`/etc/ssh/ssh_host_*_key*`) ;
  3. (tâche 8 : Marmotte) ; retirer `policy-rc.d` et le cache d'apt ;
  4. appliquer le défaut demandé ; démonter ;
  5. poser l'archive de U-Boot, vérifiée, dans le dossier `assets/` de mender-convert (il ne la télécharge alors plus) et lancer son conteneur avec `--config configs/raspberrypi/uboot/debian/raspberrypi4_trixie_64bit_config` puis `--config` du nôtre, `MENDER_ARTIFACT_NAME` valant l'identifiant, son dossier `logs/` monté et affiché s'il échoue ;
  6. compresser l'image (`xz -T0`) ; afficher `df -h` et les tailles ; échouer à 2 000 000 000 octets ou plus.

  `--kind release` est refusé tant que la signature n'existe pas (tâche 9).
- [ ] **Step 3: Écrire `mender-convert.config`** : versions du client et de `mender-flash` fixées, `MENDER_SETUP_INSTALL=y` et `MENDER_SETUP_VERSION=1.0.4`, `MENDER_SNAPSHOT_INSTALL=y` et `MENDER_SNAPSHOT_VERSION=1.0.1` (`mender-client4` dépend des deux : à `n`, apt prendrait leur dernière version), `MENDER_CLIENT_VERSION_INVENTORY_SCRIPT_INSTALL=y` en 6.1.0 (`mender-update` le recommande), `IMAGE_OVERHEAD_FACTOR=1.2` (à 1,5, sa valeur par défaut, un système de plus de 3 400 Mio environ serait refusé ; `x-systemd.growfs` rend la place au démarrage), `MENDER_STORAGE_TOTAL_SIZE_MB=10904`, `MENDER_BOOT_PART_SIZE_MB=512`, `MENDER_SPARSE_IMAGE=y`, `MENDER_COMPRESS_DISK_IMAGE=none`, `DEPLOY_IMAGE_NAME`, `MENDER_ROOT_PART_FSTAB_OPTS="defaults,x-systemd.growfs"` ; puis une fonction `user_local_modify` (crochet de mender-convert) qui met le contrôle de `/data` à 2 dans `fstab`, vide `/etc/machine-id`, passe `auto_initramfs` à 0, retire ` resize`, ajoute `panic=10` et `kernel_watchdog_timeout=60`, masque `mender-authd` et `mender-updated`, vérifie l'empreinte de `mender-data-dir.service`, écrit `packages.txt` depuis le système converti et vide les listes et caches d'apt. `platform_package` affiche `df -h`. Chaque remplacement échoue si le texte cherché n'est pas là.
- [ ] **Step 4: Écrire les défauts** : `panic` remplace `/usr/lib/systemd/systemd` par un script qui s'arrête aussitôt ; `frozen`, par un script qui dort sans fin ; `migration` n'existe qu'à partir de la tâche 8.
- [ ] **Step 5: Construire trois images** : sans défaut, `panic`, `frozen`. Expected : trois runs verts ; noter la durée, l'espace disque restant, la taille du système et des fichiers.
- [ ] **Step 6: Flasher la carte de 16 Go et répondre aux questions**, réponses notées, **par le câble**. L'image minimale garde les moyens de Raspberry Pi OS : fichiers `ssh` et `userconf.txt` posés sur la partition de démarrage. Deux pièges :
  - `machine-id` vidé, plus rien ne crée l'identité SSH : avec `--minimal`, `build.sh` ajoute à `ssh.service` un `ssh-keygen -A` lancé avant `sshd -t` ;
  - le premier démarrage efface ces deux fichiers : **les reposer dans `/boot/firmware` avant chaque redémarrage sur une copie neuve**, sinon personne ne peut s'y connecter pour valider.

| # | Question | Essai | Si non |
|---|---|---|---|
| 1 | L'image démarre-t-elle, caméra et micro compris ? | `rpicam-still`, puis `arecord` après les lignes `BOOT_LINES` de `prepare-pi.sh` | Chercher la cause avant la suite |
| 2 | Démarre-t-elle sans `initramfs` ? Le système et `/data` prennent-ils leur place ? | `dmesg \| grep -i initrd`, `df -h / /data`, après deux démarrages | Remettre `auto_initramfs=1`, noter l'écart de noyau qu'il ajoute |
| 3 | Le Wi-Fi est-il allumé une fois `WirelessEnabled=true` écrit ? | `nmcli radio` | `rfkill list`, puis l'état gardé par `systemd-rfkill` |
| 4 | Où NetworkManager écrit-il un nouveau réseau ? | `nmcli connection add …`, puis chercher dans `/etc/NetworkManager` et `/etc/netplan` ; refaire avec `[keyfile] path=/data/networkmanager` | Monter `/data/networkmanager` (et un dossier pour netplan) par-dessus les dossiers d'origine (`bind`) |
| 5 | Une mise à jour **validée** tient-elle ? | `mender-update install`, redémarrer, `mender-update commit`, redémarrer deux fois | **Arrêt : retour vers l'auteur** |
| 6 | Une mise à jour **jamais validée** revient-elle ? Une autre s'installe-t-elle ensuite ? | Installer, redémarrer deux fois ; `mender-update rollback` (codes 0 ou 2), puis installer | **Arrêt : retour vers l'auteur** |
| 7 | `panic` revient-elle **seule**, sans toucher au Pi ? | Installer le fichier `panic`, redémarrer, attendre 5 min | **Arrêt : retour vers l'auteur** |
| 8 | `frozen` revient-elle seule ? | Pareil ; puis `kill -SEGV 1` sur une image saine : systemd se fige, le chien de garde doit agir en 1 min | Essayer 15, puis documenter qu'il faut débrancher |
| 9 | Un clavier USB ou des parasites sur le port série arrêtent-ils U-Boot ? | Dix démarrages, clavier branché, touches enfoncées au démarrage | Retour vers l'auteur |
| 10 | Que valent `fw_printenv upgrade_available mender_boot_part` et `/sys/dev/block/<majeur>:<mineur>/partition` pour `/` ? | Avant et après une mise à jour | Adapter la lecture de la tâche 3 |

- [ ] **Step 7: Corriger les valeurs** du tableau ci-dessus et les points « Si non » retenus.
- [ ] **Step 8: Commit** : `feat(system): build a minimal A/B image and record its trials`

---

### Task 2: La base choisie par un réglage, et une base trop récente refusée

**Files:**
- Create: `backend/marmotte/base/management/commands/upgrade_database.py`, `backend/marmotte/base/tests/test_upgrade_database.py`
- Modify: `settings/django/databases.py`, `settings/project/runtime.py`, `base/utils/migrations.py`, `backend/pyproject.toml` (`env` de pytest : `MARMOTTE_DATABASE_PATH=`), `backend/.env.example`
- Test: `base/tests/test_database.py`, `test_migrations.py`, `test_runtime_settings.py`

**Interfaces:**
- Produces : `MARMOTTE_DATABASE_PATH` (par défaut `DATA_DIR / "marmotte.sqlite3"` ; seul `DATA_DIR` est créé par les réglages : **un dossier absent sous `MARMOTTE_DATABASE_PATH` est une erreur**, sinon une commande d'administration créerait une base vide que l'étape « base » prendrait pour la bonne) ; `unknown_migrations() -> list[str]`, les `app.name` appliqués dans la base et absents du code, sauf ceux des applications de `REMOVED_APPLICATIONS` ; `manage.py upgrade_database` : code 1 et rien de changé si la base est plus récente, sinon `migrate`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `test_a_missing_database_folder_is_refused_not_made`, `test_database_path_comes_from_the_environment`, `test_database_path_defaults_to_the_data_folder`.
  - `test_unknown_migration_is_reported` : une ligne `("preferences", "9999_future")` ajoutée par `MigrationRecorder` → `["preferences.9999_future"]`. `test_squashed_migration_is_known` (citée dans un `replaces`). `test_unknown_application_is_reported`. `test_application_removed_from_the_code_is_ignored` (étiquette mise dans `REMOVED_APPLICATIONS`).
  - `test_newer_database_is_refused_and_left_as_it_is` : `CommandError`, `django_migrations` inchangée. `test_missing_migrations_are_applied` (base migrée jusqu'à `phones`). `test_unknown_application_is_refused_on_a_database_file`.
  - `test_system_run_dir_is_skipped_when_not_writable` : les tests du vrai matériel, lancés par le développeur, ne peuvent plus écrire dans le `/run/marmotte` de `marmotte-app`.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/base`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** `unknown_migrations` compare `loader.applied_migrations` à `loader.disk_migrations` et à leurs `replaces`, hors des applications de `REMOVED_APPLICATIONS` (vide).
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(backend): choose the database file and refuse a newer one`

---

### Task 3: Une base par image

**Files:**
- Create: `backend/marmotte/prepare/__init__.py`, `__main__.py`, `boot_state.py`, `databases.py`, `tests/` (`test_boot_state.py`, `test_databases.py`, `test_imports.py`), `system/marmotte/marmotte-database.service`, `system/image/require-database.conf`
- Modify: `common/files.py` (`_fsync_directory` devient `fsync_directory`), `.github/workflows/ci.yml` (l'unité passe dans `systemd-analyze verify`)
- Test: `base/tests/test_systemd_units.py`

**Interfaces:**
- Consumes : `manage.py upgrade_database`, `MARMOTTE_DATABASE_PATH` (tâche 2).
- Produces :
  - `type Run = Callable[[Sequence[str], str | None], subprocess.CompletedProcess[str]]` (commande, entrée standard).
  - `BootState(upgrade_available: bool, designated: int, running: int)`, gelée ; propriétés `awaiting` (`upgrade_available` et `designated == running`) et `settled` (pas `upgrade_available` et `designated == running`). `read_boot_state(run: Run, running: Callable[[], int]) -> BootState`, lève `BootStateError`.
  - `class Action(Enum)` : `COPY`, `MIGRATE`, `CREATE`. `decide(build: str, last: str | None, builds: Collection[str], *, awaiting: bool | None) -> Action`, lève `DatabaseNotReady`.
  - `prepare_database(data_dir: Path, build: str, *, awaiting: bool | None, upgrade: Callable[[Path], None]) -> None` ; `clean_databases(data_dir: Path, build: str, state: BootState) -> list[str]`.
  - `python -m marmotte.prepare boot-state` (root, efface puis écrit `/run/marmotte-prepare/boot-state.json`, 0644 ; fichier absent : `awaiting` inconnu), `database` (`marmotte-app`), `clean-databases` (root).

**Une image « a sa base »** si le fichier `databases/<id>/marmotte.sqlite3` existe ; un dossier sans ce fichier ne compte pas, et il est effacé avant le renommage.

Règles de `decide`. D'abord, un `last` qui désigne une base absente, ou des bases sans aucun `last` ni base pour `build` : `DatabaseNotReady`. Ensuite :

| `last` | `build` a sa base | `awaiting` | Résultat |
|---|---|---|---|
| une autre image | oui | vrai | `COPY` |
| une autre image | oui | inconnu | `DatabaseNotReady` : copier effacerait peut-être la bonne base |
| une autre image | non | peu importe | `COPY` |
| elle-même, ou aucune ; ou une autre image, `awaiting` faux | oui | peu importe | `MIGRATE` |
| aucune, et aucune base n'existe | non | peu importe | `CREATE` |

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestDecide` : chaque ligne du tableau et les deux refus d'abord, paramétré.
  - `TestPrepareDatabase`, avec de vraies bases SQLite et un `upgrade` factice :
    - `test_copy_holds_what_is_still_in_the_wal` (connexion source encore ouverte, rien de reporté) et `test_source_is_left_as_it_was` ;
    - `test_stale_database_is_erased_before_anything_else` : `upgrade` lève, l'ancienne base de `build` a disparu, `last_database` n'a pas changé ;
    - `test_power_cut_at_each_step`, paramétré (pendant la copie, pendant `upgrade`, avant le renommage, entre le renommage et `last_database`) : la base de l'ancienne image est identique, et un second passage réussit ;
    - `test_an_empty_folder_is_not_a_database` : dossier vide pour `build`, `last` sur une autre image, `awaiting` faux → `COPY`, la bonne base est gardée ;
    - `test_newer_database_is_not_ready_and_last_is_kept` ; `test_first_boot_without_settings_then_with`.
  - `TestScenarios` : chaque suite de démarrages de la partie « Tests automatiques » du design, jouée en entier avec un faux U-Boot : validée puis redémarrée ; jamais validée ; ancienne version réinstallée sans redémarrage ; même image réinstallée ; validée sans base prête ; `rollback` lancé pendant la copie. À la fin de chacune : la base utilisée, `last_database` et les bases restantes.
  - `TestCleanDatabases` : rien n'est effacé si `settled` est faux ; une copie inachevée (`<id>.new`) l'est si `settled` est vrai ; un nom hors `[0-9A-Za-z.-]` et un lien symbolique sont laissés.
  - `test_a_failed_reading_leaves_no_old_state` ; `TestReadBootState` : sortie normale ; variable absente, code 1, valeur non numérique → `BootStateError`.
  - `test_root_part_imports_neither_django_nor_settings` : un sous-processus importe `marmotte.prepare.__main__` et regarde `sys.modules`.
  - Unité : `EnvironmentFile=/etc/marmotte/paths.env`, `User=marmotte-app`, `RemainAfterExit=yes`, `TimeoutStartSec=300`, `RequiresMountsFor=/data`, `ExecStartPre=-+…boot-state`, `ExecStart=…database`, `ExecStartPost=-+…clean-databases`. `require-database.conf` : `Requires=` et `After=marmotte-database.service`.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/prepare marmotte/base`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** Copie : `sqlite3.Connection.backup` depuis une source ouverte en `mode=ro`, vers `databases/<id>.new/` ; `upgrade` ; `fsync` du fichier et des dossiers ; renommage du dossier ; `last_database` par `write_private_file(…, replace=True)`. `upgrade` lance `manage.py upgrade_database` avec `MARMOTTE_DATABASE_PATH` sur la copie. La copie en marche se lit par le périphérique de `/` dans `/sys/dev/block` : sans `initramfs`, `/proc` n'affiche que `/dev/root`. `clean-databases` relit U-Boot juste avant d'effacer.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(system): give each image its own database`

---

### Task 4: `marmotte-prepare` : les données, le dépôt et les accès

**Files:**
- Create: `prepare/layout.py`, `prepare/deposit.py`, `prepare/env_file.py`, `prepare/access.py`, `prepare/steps.py`, leurs tests, `system/marmotte/marmotte-prepare.service`, `system/image/sshd.conf`, `system/image/ssh-service.conf`
- Modify: `prepare/__main__.py`, `.github/workflows/ci.yml`

**Interfaces:**
- Produces :
  - `Layout(data: Path, deposit: Path, run: Path, build: str | None)`, gelée ; `build` vaut `None` sur le Pi de dev. `Layout.from_environment() -> Self`.
  - `run_steps(steps: Mapping[str, Callable[[], None]]) -> list[str]` : les noms en échec ; chaque erreur est journalisée, aucune n'arrête les suivantes.
  - `take_deposit(layout: Layout) -> None` ; `merge_settings(new: str, old: str | None, draw_key: Callable[[], str]) -> str`, lève `ValueError`.
  - `make_folders(layout: Layout, owner: int, group: int) -> None` ; `ensure_host_key(ssh: Path, run: Run) -> None` ; `apply_password(account: Path, user: str, run: Run) -> None`.
  - `python -m marmotte.prepare boot` : code 1 si une étape a échoué (visible dans `systemctl status`).

Dans l'image, `boot` vérifie **d'abord** que `/data` est monté, et s'arrête sinon sans rien écrire. Puis ses étapes : `folders`, `deposit`, `ssh`, `password`, et celles de la tâche 5. Sur le Pi de dev : `folders`, puis `nginx`.

| Fichier déposé | Accepté si |
|---|---|
| `settings.env` | `MARMOTTE_APP_URL` vaut `https://<nom>` sans port ni chemin, et `DJANGO_ALLOWED_HOSTS` n'est pas vide. Sans `DJANGO_SECRET_KEY`, la clé d'avant est reprise, sinon tirée (`secrets.token_urlsafe(50)`) |
| `infomaniak.ini` | une seule ligne utile, `dns_infomaniak_token = <jeton>`, sans guillemets ni commentaire |
| `authorized_keys` | `ssh-keygen -l -f` l'accepte |
| `password.txt` | une seule ligne, `$y$…` ou `$6$…`, sans `:` ni espace |

- [ ] **Step 1: Écrire les tests qui échouent**
  - Dépôt : les trois tests des « Review Focus » 1 et 2 ; `test_a_taken_file_is_on_disk_before_it_leaves_the_card` ; `test_a_bad_file_is_left_and_the_old_one_kept`, paramétré sur les quatre fichiers ; `test_the_log_never_holds_a_secret` (jeton, clé et empreinte absents du journal, même en erreur).
  - `merge_settings` : `test_the_secret_key_survives_new_settings`, `test_a_key_is_drawn_once`.
  - Données : `test_nothing_is_written_when_data_is_not_mounted` (image : `/data` n'est pas un point de montage) ; `test_dev_pi_does_not_need_a_mount` ; droits et propriétaires du tableau des « Global Constraints ».
  - Accès : `test_no_password_locks_the_account`, `test_ordinary_boot_changes_nothing` (aucun `usermod` si `getent shadow` donne déjà la bonne valeur, aucun fichier réécrit), `test_an_empty_host_key_is_drawn_again`, `test_a_key_without_password_is_said`.
  - `test_a_failed_step_does_not_stop_the_others` ; `test_dev_pi_runs_only_folders` (la tâche 5 y ajoute `nginx`).
  - Unité : `EnvironmentFile=/etc/marmotte/paths.env` (sans lui, l'image se prendrait pour le Pi de dev), `Type=oneshot`, `RemainAfterExit=yes`, `WantedBy=multi-user.target`, `TimeoutStartSec=120`, `RequiresMountsFor=/data`, `ConditionPathExists=/opt/marmotte/backend/.venv/bin/python` (back pas encore déployé), `After=boot-firmware.mount`, `Before=` NetworkManager, ssh, nginx, `marmotte-database` et nos trois services ; aucun `network-online`.
  - `sshd.conf` : `HostKey /data/ssh/ssh_host_ed25519_key`, `AuthorizedKeysFile /data/ssh/authorized_keys`, `AllowUsers marmotte`, `PasswordAuthentication no`, `KbdInteractiveAuthentication no`, `PermitRootLogin no`. `ssh-service.conf` : `ConditionPathExists=/data/ssh/authorized_keys`, `After=marmotte-prepare.service`.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/prepare marmotte/base`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** Les fichiers s'écrivent par `write_private_file`, puis prennent leur propriétaire et leurs droits **avant** d'être retirés du dépôt. L'empreinte du mot de passe va à `chpasswd --encrypted` par l'entrée standard, jamais en argument.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(system): prepare the data and the access at each boot`

---

### Task 5: `marmotte-prepare` : nginx, et la trace de Mender

**Files:**
- Create: `prepare/nginx.py`, `prepare/mender.py`, leurs tests, `system/nginx/nginx-service.conf`
- Modify: `prepare/__main__.py`, `system/nginx/nginx.conf` (commentaire de tête)

**Interfaces:**
- Consumes : `Layout`, `run_steps` (tâche 4), `BootState`, `Run` (tâche 3).
- Produces : `server_name(app_url: str) -> str`, lève `ValueError` ; `write_nginx(layout: Layout, template: Path, run: Run) -> None`, qui écrit `/run/marmotte-prepare/nginx.conf` ; `close_update(run: Run, read_state: Callable[[], BootState]) -> None`. Étapes `mender` (image seulement, avant `folders`) et `nginx` (à la fin) ajoutées à `boot`.

`/etc/nginx/nginx.conf` devient un lien vers `/run/marmotte-prepare/nginx.conf`, et l'unité de nginx reçoit `ConditionPathExists=` sur ce fichier : sans nom ou sans certificat, nginx ne démarre pas, et rien n'est écrit dans la partie système.

- [ ] **Step 1: Écrire les tests qui échouent**
  - Étapes : `test_dev_pi_runs_only_folders` (tâche 4) devient `test_dev_pi_runs_only_folders_and_nginx` ; dans l'image, `mender` passe avant `folders` et `nginx` en dernier.
  - nginx : les noms acceptés et refusés aujourd'hui par `prepare-pi.sh` (port, chemin, `http`, tiret final) ; `test_no_certificate_leaves_no_file_and_says_why` ; `test_a_file_refused_by_nginx_does_not_replace_the_one_in_use` ; les deux champs `@SERVER_NAME@` et `@CERT_DIR@` remplis partout.
  - Mender, avec un faux `mender-update` et un faux U-Boot :

| Cas | Attendu |
|---|---|
| Validation attendue | rien n'est lancé |
| Copie désignée autre que celle qui tourne, avant tout (retour arrière demandé à la main) | rien n'est lancé |
| `rollback` rend 2 (rien en cours) | rien d'autre |
| `rollback` rend 0, copie désignée inchangée | rien d'autre |
| `rollback` rend 0 et désigne l'autre copie | `fw_setenv -s -` remet `mender_boot_part` et `mender_boot_part_hex` sur celle qui tourne |
| `rollback` rend 1 | `resume`, puis même contrôle de la copie désignée |
| `resume` échoue aussi | l'étape échoue, les autres continuent |

- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/prepare`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** `nginx -t -c` sur un fichier provisoire du même dossier, puis renommage.
- [ ] **Step 4: Vérifier** : `just lint`, `just test` ; les tests de `naming/tests/test_nginx.py` passent toujours dans la CI.
- [ ] **Step 5: Commit** : `feat(system): fill nginx and close a stale update at each boot`

---

### Task 6: Le compte des services, leurs droits et leurs chemins

**Files:**
- Create: `system/marmotte/marmotte-manage`, `system/polkit/51-marmotte-dev.rules`, `system/sudoers/50-marmotte-dev`
- Modify: les trois unités de `system/marmotte/`, `marmotte.tmpfiles.conf`, `system/polkit/50-marmotte.rules`, `system/certbot/marmotte-certbot.service`, `.github/workflows/ci.yml` (lien `/opt/marmotte` vers le dépôt), `settings/project/naming.py` (docstring)
- Test: `base/tests/test_systemd_units.py`

**Interfaces:**
- Produces : `marmotte-manage <commande>` (installé dans `/usr/local/bin`) : lance `manage.py` sous `marmotte-app`, avec `/etc/marmotte/paths.env`, depuis root (`sudo marmotte-manage` dans l'image) comme depuis le compte du développeur, sans terminal. Les unités n'ont plus de champ à remplir ; `51-marmotte-dev.rules` et `50-marmotte-dev` ont `@DEV_USER@`.

- [ ] **Step 1: Écrire les tests qui échouent** (`TestUnits`, `TestPolkitRule`, à réécrire)
  - Les trois unités et certbot : `User=marmotte-app`, `EnvironmentFile=/etc/marmotte/paths.env`, `WorkingDirectory=/opt/marmotte/backend` (sauf certbot), plus aucun `@`.
  - Restrictions, sur les mêmes : `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectControlGroups=yes`, `RestrictSUIDSGID=yes` ; `ReadWritePaths=/data/marmotte /run/marmotte` (certbot : `/data/certbot`). Ni `PrivateIPC` ni `PrivateDevices` : le micro partagé et les GPIO en ont besoin.
  - `50-marmotte.rules` : trois règles pour `marmotte-app` (relancer go2rtc, redémarrer, les quatre droits de NetworkManager), plus aucune sur nos services. `51-marmotte-dev.rules` : démarrer, arrêter et relancer nos trois services, relancer `marmotte-prepare`, `reload-or-restart` de nginx, et rien d'autre.
  - `test_manage_gives_its_arguments_unchanged` : le script, avec un faux `sudo` dans le `PATH`, garde un argument avec des espaces et `--replace`.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/base/tests/test_systemd_units.py`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** : `just lint`, `just test`, et `systemd-analyze verify` dans la CI.
- [ ] **Step 5: Commit** : `feat(system): run the services under their own locked-down user`

---

### Task 7: Un seul script de préparation, et le Pi de dev au même rangement

**Files:**
- Create: `system/move-data.sh`, `backend/marmotte/base/tests/test_move_data.py`, `system/networkmanager/marmotte.conf`
- Modify: `system/prepare-pi.sh`, `justfile` (`deploy`, `prepare-pi`, `setup-wifi`)

**Interfaces:**
- Consumes : ce que les tâches 3 à 6 ont créé dans `system/`, sauf `marmotte-database.service` et les fichiers de `system/image/`, posés par `customize.sh` (tâche 8).
- Produces : `prepare-pi.sh [--image]` ; `move-data.sh <dossier personnel> <données>`, sans option propre à GNU (testé aussi sur un Mac).

- [ ] **Step 1: Écrire les tests qui échouent** de `move-data.sh`, dans des dossiers temporaires :
  - `test_everything_is_moved_and_the_old_folders_stay` : `.data/` vers `marmotte/`, `.env` vers `settings/marmotte.env`, `infomaniak.ini` vers `settings/`, les trois dossiers de certbot vers `certbot/`, comparés fichier par fichier.
  - `test_renewal_files_hold_the_new_paths` : plus aucune ligne de `renewal/*.conf` avec l'ancien dossier ; `dns_infomaniak_credentials` vaut `<données>/settings/infomaniak.ini` (et non un fichier de `certbot/`) ; chaque chemin cité existe ; les liens de `live/` mènent toujours au bon certificat.
  - `test_an_empty_data_folder_is_not_a_finished_move` : `/data/marmotte` déjà créé, vide, sans marque → le déplacement se fait. `test_an_unknown_file_in_the_way_stops_the_move` : une base déjà là, sans marque ni `.moving/` → arrêt, rien d'écrasé.
  - `test_an_interrupted_move_starts_again`, paramétré sur chaque étape ; `test_a_second_run_changes_nothing` ; `test_a_new_pi_has_nothing_to_move` : aucun ancien dossier → la marque est écrite quand même, et un second passage, une base créée entre-temps, ne s'arrête pas.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/base/tests/test_move_data.py`. Expected : FAIL.
- [ ] **Step 3: Écrire `move-data.sh`** : copie dans `<données>/.moving/`, comparaison, `sync`, renommages, `sync`, puis la marque `<données>/.moved`, écrite en dernier. **Elle seule** veut dire « déjà fait » : le dossier `marmotte/` peut avoir été créé vide par `marmotte-prepare`. `.moving/` reste, même vide, jusqu'à la marque : il dit qu'une base déjà à sa place vient d'un déplacement interrompu, donc à refaire ; sans lui ni la marque, c'est une base inconnue.
- [ ] **Step 4: Adapter `prepare-pi.sh`.**
  - Nouveau dans les deux modes : uv 0.14.0 dans `/usr/local/bin` (archive `uv-aarch64-unknown-linux-gnu.tar.gz`, SHA-256 `8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef`) ; le compte `marmotte-app` (arrêt si le numéro 850 est pris par un autre) ; `/opt/marmotte`, `/etc/marmotte/paths.env`, `marmotte-manage`, l'unité `marmotte-prepare`, **activée au démarrage**, le lien `/etc/nginx/nginx.conf` vers `/run/marmotte-prepare/nginx.conf` avec `nginx-service.conf`, et la configuration de NetworkManager (sur le Pi de dev, à l'étape 4 ci-dessous) ; certbot dans `/opt/marmotte/tools`. Le remplissage de nginx et la lecture du `.env` en sortent.
  - **Pi de dev, dans cet ordre**, pour qu'un échec ou une coupure laisse un Pi qui marche, ou qu'une relance finit :
    1. tout ce qui se télécharge : paquets, uv, go2rtc, certbot ;
    2. tant que la marque `.moved` manque : nos services, la minuterie **et le service** de certbot arrêtés **et désactivés**, pour ceux dont l'unité existe déjà (sur un Pi neuf, `systemctl` rendrait une erreur et arrêterait le script ; un essai en cours, ou sa relance automatique, écrirait dans l'ancien dossier), puis `move-data.sh` ; **à chaque passage**, les propriétaires et droits du tableau des « Global Constraints », fichiers compris ;
    3. les connexions de NetworkManager, **une seule fois**, tant que `/etc/NetworkManager/conf.d/marmotte.conf` n'est pas installé : chemins donnés par `nmcli -g FILENAME connection show`, copiés en root 0600, puis `sync`. Un profil qui manque dans la copie arrête le script avant l'étape 4. La réponse à la question 4 de la tâche 1 vaut aussi ici ;
    4. règles du développeur (`visudo -cf` avant la copie), unités, lien et condition de nginx, `paths.env` ; puis, **à chaque passage**, nos services et la minuterie de certbot activés et démarrés, ou relancés si leur unité a changé (sans back déployé, systemd les passe sans erreur) ; et **la configuration de NetworkManager en dernier**.

    Il ne relance pas NetworkManager, qui peut porter la session SSH : il demande un redémarrage, et pose `/run/marmotte-reboot-needed` (en mémoire vive, effacé par ce redémarrage) juste avant d'installer la configuration de NetworkManager. Il dit quels anciens dossiers restent et, s'il s'arrête après l'étape 2, que le babyphone reste éteint jusqu'à une nouvelle relance.
  - **`--image`** : ni `sudo`, ni `.env`, ni systemd en marche, ni `nmcli`, ni `nft --check`, ni `sysctl --load` ; `systemctl enable` seulement ; `WirelessEnabled=true` écrit dans l'état de NetworkManager ; `paths.env` reçoit les deux lignes de l'image.
- [ ] **Step 5: Adapter le `justfile`.** `deploy` vérifie que `/opt/marmotte`, `/srv/marmotte/frontend` et `/etc/NetworkManager/conf.d/marmotte.conf` (installé en dernier : il prouve que la préparation est allée au bout) sont là (sinon : « lancer d'abord `just prepare-pi` »), et s'arrête si `/run/marmotte-reboot-needed` existe (« redémarrer d'abord le Pi ») ; `setup-wifi` fait le même contrôle : un réseau ajouté avant le redémarrage irait dans l'ancien dossier et serait perdu. Ensuite, `deploy` arrête les services, envoie le back dans `/opt/marmotte/backend` (`--chmod=go+rX`), lance `uv sync --locked --compile-bytecode`, vérifie que `.venv/bin/python` mène sous `/opt/marmotte`, télécharge le modèle YAMNet, lance `marmotte-manage migrate` (jamais à la main dans l'image, où seule l'unité de la base migre), relance `marmotte-prepare`, nos services et nginx. `setup-wifi` passe par `marmotte-manage`. Arguments inchangés.
- [ ] **Step 6: Vérifier** : `just lint`, `just test`, `shellcheck`, `just --dry-run deploy`, `just --dry-run setup-wifi`. **Le Pi de dev n'est pas touché ici** : tâche 11.
- [ ] **Step 7: Commit** : `feat(system): share one layout between the image and the dev Pi`

---

### Task 8: Marmotte dans l'image, et la vérification de l'image

**Files:**
- Create: `system/image/customize.sh`, `scripts/image/__init__.py`, `scripts/image/check_image.py`, `scripts/image/test_check_image.py`, `system/image/keys/trial.pem`
- Modify: `system/image/build.sh`, `system/image/mender-convert.config`

**Interfaces:**
- Consumes : `prepare-pi.sh --image` (tâche 7).
- Produces : `find_problems(root: Path, boot: Path, data: Path, public_key: Path) -> list[str]`, vide si l'image est bonne ; en ligne de commande, code 1 et la liste sinon.

- [ ] **Step 1: Créer la paire de clés d'essai** (l'auteur, avec la commande donnée) : `openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out trial.key`, puis `openssl pkey -in trial.key -pubout -out system/image/keys/trial.pem`. La clé privée ne va jamais dans le dépôt.
- [ ] **Step 2: Écrire les tests qui échouent** : une fausse image correcte donne `[]` ; puis un problème par cas : un `.env`, une base, un `.nmconnection`, une clé privée (première ligne `-----BEGIN … PRIVATE KEY-----`), une identité SSH, un `authorized_keys`, une empreinte dans `/etc/shadow`, `NOPASSWD` dans `sudoers.d`, `machine-id` non vide, une unité pas masquée, `/data` sans contrôle dans `fstab`, `WirelessEnabled=false`, `marmotte-app` à un autre numéro que 850, un compte `pi`, `getty@tty1` éteint, une autre clé publique que celle demandée.
- [ ] **Step 3: Lancer** `cd backend && uv run pytest ../scripts`. Expected : FAIL.
- [ ] **Step 4: Écrire `check_image.py`** (lancé avec le Python du back, jamais celui de la machine, plus ancien), puis `customize.sh`, lancé dans l'image après `prepare-pi.sh --image` :
  - nom `marmotte` (`/etc/hostname`, `/etc/hosts`) ; compte `pi` et `/etc/ssh/sshd_config.d/rename_user.conf` supprimés ; compte `marmotte`, groupe `sudo`, verrouillé ; `getty@tty1` activé, que l'assistant de premier démarrage laisse éteint ; `marmotte-database.service`, `require-database.conf`, `sshd.conf` et `ssh-service.conf` en place, SSH activé (sa condition le retient sans clé) ;
  - back copié sans ses dossiers `tests/`, `uv sync --locked --no-dev --compile-bytecode`, modèle YAMNet téléchargé, app construite copiée ; tout à root ;
  - `cloud-init`, `rpi-cloud-init-mods` et `rpi-connect-lite` (accès à distance par un tiers) retirés ; `userconfig`, `regenerate_ssh_host_keys`, `sshswitch`, `sshd-keygen`, `rpi-resize`, `rpi-eeprom-update`, `apt-daily.timer` et `apt-daily-upgrade.timer` masqués ;
  - la clé publique de `--kind` dans `/etc/mender/artifact-verify-key.pem`, et `ArtifactVerifyKeys` dans `/etc/mender/mender.conf`.
- [ ] **Step 5: Brancher** : `build.sh` construit l'app avant (`npm ci`, `npm run build`), lance `customize.sh` sauf avec `--minimal`, ajoute le défaut `migration` (`manage.py makemigrations preferences --empty --name trial_defect` dans l'image, sans `paths.env`, avec les variables de l'étape « Les migrations suivent les modèles » de `ci.yml`, dont un `MARMOTTE_DATA_DIR` jetable), puis monte l'image **convertie** en lecture seule et lance `check_image.py`.
- [ ] **Step 6: Construire** (`gh workflow run`, accord de l'auteur pour le push). Expected : vert, `no problem found`, et les deux fichiers sous la limite.
- [ ] **Step 7: Commit** : `feat(system): put Marmotte in the image and check it holds no secret`

---

### Task 9: Signer, déposer un brouillon, reconstruire chaque mois

**Files:**
- Create: `scripts/image/release.py`, `scripts/image/test_release.py`, `system/image/keys/release.pem`
- Modify: `.github/workflows/image.yml`, `backend/marmotte/base/tests/tests_views/test_health.py` (lit `__version__` au lieu de `"0.1.0"`)

**Interfaces:**
- Consumes : `build.sh`, `check_image.py` (tâche 8).
- Produces : `Release(tag: str, draft: bool)`, gelée ; `check_tag(tag: str, version: str) -> None`, lève `ValueError` ; `next_monthly_version(releases: Sequence[Release]) -> str | None`, lève `WaitingDraftError` ; `write_version(repository: Path, version: str) -> None` (`__version__.py` seulement ; `openapi.json` par `export_api_schema`).

Jobs de `image.yml` :

| Job | Fait | Droits |
|---|---|---|
| `plan` | Choisit `trial`, `release`, `monthly` ou rien ; pour `monthly`, pousse la branche `release/vX.Y.Z`, un commit posé sur l'étiquette de la dernière version publiée. Une branche de ce nom restée d'un essai raté, sans version ni brouillon, est supprimée puis reposée | `contents: write` |
| `build` | `build.sh` et `check_image.py` ; **ne voit aucun secret** | `contents: read` |
| `sign` | `mender-artifact sign`, puis `mender-artifact validate -k` avec **la clé publique du dépôt** ; environnement GitHub `image-trial` ou `image-release` | `contents: read` |
| `draft` | Pas pour `trial` : `SHA256SUMS`, `packages.txt` et l'adresse des sources, `gh release create --draft --target <commit>` ; pour `monthly`, sans l'image à flasher | `contents: write` |

- [ ] **Step 1: Écrire les tests qui échouent**
  - `check_tag`, pour la version `1.2.0` : l'étiquette `v1.2.0` passe ; `v1.2.1`, `1.2.0`, `v1.2` et `v1.2.0-rc1` sont refusées.
  - `next_monthly_version` : `v1.2.0` → `1.2.1` ; `v1.9.0` et `v1.10.3` → `1.10.4` (ordre des nombres, pas des lettres) ; aucune version publiée → `None` ; `test_monthly_stops_on_a_waiting_draft` : `v1.2.0` publiée et `v1.2.1` en brouillon → `WaitingDraftError`, qui nomme le brouillon.
  - `write_version` ne change qu'une ligne, et échoue si elle n'est pas trouvée.
- [ ] **Step 2: Lancer** `cd backend && uv run pytest ../scripts`. Expected : FAIL. Puis implémenter, et relancer : PASS.
- [ ] **Step 3: Compléter le workflow** : `push` sur les étiquettes `v*.*.*`, `schedule` une fois par mois, `workflow_dispatch` (toujours `trial`). Une étiquette dont la version GitHub existe déjà ne construit rien : c'est celle que crée la publication d'un brouillon mensuel.
- [ ] **Step 4: L'auteur crée** la clé de version (même commande qu'en tâche 8), la garde chez lui, puis, sur GitHub, l'environnement `image-release` limité à `main` et aux étiquettes `v*`, l'environnement `image-trial`, et le secret `MENDER_SIGNING_KEY` dans chacun.
- [ ] **Step 5: Vérifier** : un essai signé par la clé d'essai ; `mender-artifact validate` avec `release.pem` le refuse. Depuis une branche jetable dont le workflow demande `image-release`, GitHub refuse le job : le montrer, puis supprimer la branche. Enfin, dans un dépôt d'essai, `monthly` depuis une étiquette plus ancienne qu'un changement de workflow sur `main` : des utilisateurs disent ce push refusé au jeton de GitHub Actions. S'il l'est, le commit mensuel prend aussi `.github/workflows/` de `main`, qui n'entre pas dans l'image.
- [ ] **Step 6: Commit** : `ci: sign the update and draft the releases`

---

### Task 10: Documentation

**Files:**
- Create: `docs/features/image-et-mises-a-jour.md`, `docs/runbooks/preparer-une-carte-a-la-main.md`, `creer-la-cle-de-signature.md`, `essayer-et-publier-une-version.md`, `essayer-une-mise-a-jour.md`
- Modify: la liste « Documentation à mettre à jour » du design ; `.claude/rules/migrations.md` (le moment des migrations sur le Pi) ; les runbooks et docs qui citent `~/marmotte/backend`, `~/.config/marmotte` ou `~/.local/bin`

- [ ] **Step 1: Écrire** la doc de fonction et les quatre runbooks (skill `write-doc`). `preparer-une-carte-a-la-main.md` donne les quatre fichiers du dépôt, la commande de l'empreinte (`openssl passwd -6`, mot de passe tapé, jamais en argument), et demande **la clé et le mot de passe** ; puis, une fois la carte démarrée et dans cet ordre : le premier certificat (`certbot certonly` sous `marmotte-app`, dans `/data/certbot`), la relance de `marmotte-prepare` puis de nginx, `sudo marmotte-manage create_label_code` et `create_setup_wifi`. `essayer-et-publier-une-version.md` : la carte d'essai jamais reflashée, la première publication, le workflow suspendu après 60 jours, et la version mensuelle ramenée sur `main` par une PR de la branche `release/vX.Y.Z`.
- [ ] **Step 2: Corriger les chemins.** Expected : `grep -rnE "~/marmotte/backend|~/\.config/marmotte|~/\.local/bin" docs/features docs/runbooks CLAUDE.md backend/README.md` ne rend plus que les phrases qui parlent de l'ancien rangement.
- [ ] **Step 3: `CLAUDE.md`** : commandes, réglages (`MARMOTTE_DATABASE_PATH`, `MARMOTTE_BUILD_ID`), chemins, règle de version, et les pièges trouvés en chemin. L'ordre « `just deploy` puis `just prepare-pi` » y est inversé pour le passage au nouveau rangement.
- [ ] **Step 4: Commit** : `docs(docs): describe the image, its card and its releases`

---

### Task 11: Livrable sur le vrai matériel (avec l'auteur)

**Files:**
- Modify: `docs/plans/resultats-tests-prealables.md` (« Lot 11, partie 1 », « Livrable »), `docs/plans/2026-11-19-plan-directeur-v1.md` (découpage du lot 11)

- [ ] **Step 1: Construire** quatre essais signés : sain, `panic`, `migration`, et un fichier non signé.
- [ ] **Step 2: Les points 1 à 7** du livrable du design, dans l'ordre, sur la carte de 16 Go avec un nid d'essai. Pour le point 6, couper l'alimentation à la main, une fois pendant `mender-update install`, une fois pendant l'étape « base ». Expected : chaque point passe ; un échec aux points 3 à 6 revient vers l'auteur.
- [ ] **Step 3: Les restrictions des services**, sur la même carte : micro partagé (live et détection ensemble), Jour / Nuit, bouton de réinitialisation, température, changement de Wi-Fi, redémarrage depuis l'app. Une restriction qui casse quelque chose est retirée de toutes les unités, avec la raison en commentaire.
- [ ] **Step 4: Le Pi de dev** (point 8), **avec l'accord de l'auteur, d'abord une copie de ses données sur le PC, et le câble à portée** (ses connexions Wi-Fi changent de dossier) : `just prepare-pi`, redémarrer, `just deploy`, puis les essais habituels et `certbot renew --dry-run` sous `marmotte-app`. Expected : même nid, mêmes téléphones, même certificat ; `uv run pytest -m hardware` passe sur le Pi.
- [ ] **Step 5: Commit** : `docs(docs): record the deliverable of the system image`
- [ ] **Step 6: Relecture finale** de toute la branche, puis skills `pre-push` et `pr-create`. La PR cite #13 sans la fermer : les parties 2 et 3 restent.
