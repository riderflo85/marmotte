# Lot 4 : service web socle — plan détaillé

**Goal:** le babyphone démarre, attend la mise en place ou reprend seul son mode, et se pilote par l'API (Sieste avec compte à rebours, Surveillance silencieuse, « Terminer », tests du micro, panne de caméra acceptée, réglages, destinataires) ; la détection suit le vrai mode et les réglages ; l'état complet arrive à l'app par SSE ; le tout fonctionne en simulation sur le PC (issue #6).

**Architecture:** la base garde le mode (`modes.ModeState`, une ligne) et les réglages (`preferences.Preferences`, une ligne) ; seul le web les écrit. Chaque service calcule le mode avec la même fonction pure `effective_mode`, à partir de cette ligne, de l'identifiant du démarrage et du temps écoulé depuis l'allumage (`CLOCK_BOOTTIME`). La détection réécrit à chaque tranche un fichier d'état en mémoire vive (`RUN_DIR/detection.json`) que le web lit. Une boucle `asyncio` du web (0,5 s), lancée par le cycle de vie ASGI, fait le démarrage, suit le micro, termine les tests et reconstruit l'état servi en SSE.

**Tech Stack:** Python 3.14, Django 6, django-ninja 1.8 (`ninja.streaming.SSE`), Uvicorn, asgiref (`sync_to_async`), SQLite (WAL), pytest, pytest-django. Aucune dépendance nouvelle.

**Spec:** `docs/plans/2026-11-30-lot-4-web-socle-design.md` (validé par l'auteur le 2026-11-30) ; `docs/fonctionnel/specs-fonctionnelles.md` F-08, F-11 à F-16, F-32 à F-35, F-56 à F-60, § 12, § 15 ; `docs/technique/choix-techniques-et-architecture.md` § 9 ; journal D100 à D108, P74, D88 complété.

## Global Constraints

- Voir `docs/plans/2026-11-19-plan-directeur-v1.md` (« Global Constraints ») et `CLAUDE.md` : typage complet, ruff, docstrings sous les constantes et les champs de dataclass, `help_text` en anglais sur les champs de modèle, un fichier par objet, tests en classes avec docstring et `# GIVEN / # WHEN / # THEN`, `# noqa: <code>` et `# pyright: ignore[<règle>]` jamais nus.
- Branche `feat/6-web-core`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit).
- Délais et seuils (design) : attente au démarrage **`STARTUP_MAX_S = 120.0`** ; boucle du web **0,5 s** ; lecture de la détection **1 s** ; fichier en direct écrit à chaque tranche, **frais ≤ 3 s**, historique **6 s** ; micro `ok` = au moins **2 s** d'écoute et toutes les tranches des **2 dernières secondes au-dessus de −100 dBFS** ; retour du micro après **5 s** `ok` ; test avec un bruit de **5 s**, réussi à **+12 dB** au-dessus du bruit de fond du début ; SSE : envoi au changement, signe de vie **15 s** ; verrou de la boucle retenté toutes les **5 s** ; une même erreur journalisée **au plus une fois par minute**.
- Réglages (design) : `countdown_s` **30** (5 à 300) ; `anti_burst_pause_s` **60** (30 à 600) ; `sensitivity` **medium** ; `camera_on_demand` **faux** ; `temperature_offset_c` **0,0** (−5,0 à +5,0).
- Délais mesurés avec `CLOCK_BOOTTIME` et l'identifiant du démarrage, **jamais avec l'heure du jour** ; l'heure du jour sert seulement aux textes (`HH:MM`).
- Restent **sans Django** : la chaîne de détection (`pipeline`, `decision`, `level`, `classifier`, `audio`, banc), `marmotte/common/` et `marmotte/modes/utils/machine.py`. `marmotte/modes/utils/__init__.py` reste vide.
- Rien de ce qui change sans arrêt (niveau du micro, signes de vie) n'est écrit dans la base.
- Les tests ne touchent jamais le vrai `RUN_DIR` : une fixture automatique le place dans `tmp_path` (tâche 1). Aucun test n'attend pour de vrai 2 min, 5 s ou 15 s : horloges injectées.
- Code asynchrone testé sans greffon : `asyncio.run(...)` dans un test synchrone (pas de pytest-asyncio).
- Textes des notifications : tâche 6, recopiés de la spec (§ 15), à l'identique.

## Review Focus

1. **Le web redémarre en pleine Sieste (même démarrage du Pi)** : ni nouveau compte à rebours, ni notification (tâche 11, `test_web_restart_in_same_boot_changes_nothing`).
2. **Le web démarre après le repli de la détection** (temps depuis l'allumage > 150 s) : la Sieste reste `sieste`, pas de retour en compte à rebours (tâche 9, `test_late_boot_keeps_sieste`).
3. **La détection redémarre avec le micro débranché** : le micro n'est jamais `ok` pendant les premières secondes, et aucun « Micro rétabli » ne part (tâche 7, `test_fresh_detection_with_dead_micro_is_not_ok` ; tâche 11, `test_detection_restart_with_dead_micro_sends_no_restored`).
4. **Les deux téléphones se retirent l'un l'autre en même temps, en service** : un seul retrait passe, il reste un destinataire (tâche 8, `test_concurrent_removals_keep_one_recipient`).
5. **La base est illisible quand la détection démarre** : elle écoute en mode `sieste` (le cas sûr) et garde le dernier état lu si la base tombe ensuite (tâche 5, `test_mode_is_sieste_without_any_read`, `test_keeps_last_inputs_when_the_database_fails`).

---

### Task 1: Réglages d'exécution, simulation et horloge du démarrage

**Files:**
- Create: `backend/marmotte/settings/project/runtime.py`, `backend/marmotte/common/files.py`, `backend/marmotte/common/log_limit.py`, `backend/marmotte/common/simulation.py`, `backend/marmotte/common/boot.py`, `backend/marmotte/base/management/__init__.py`, `backend/marmotte/base/management/commands/__init__.py`, `backend/marmotte/base/management/commands/simulate.py`, `backend/marmotte/conftest.py` ; tests `backend/marmotte/base/tests/test_runtime_settings.py`, `test_files.py`, `test_log_limit.py`, `test_simulation.py`, `test_boot.py`, `test_simulate_command.py`
- Modify: `backend/marmotte/settings/base.py` (import de `runtime`), `backend/marmotte/common/enums.py` (`ComponentStatus`), `backend/.env.example` (`MARMOTTE_SIMULATION=true` pour le PC, commenté)

**Interfaces:**
- Produces :
  - `RUN_DIR: Path` (`MARMOTTE_RUN_DIR` ; défaut `$XDG_RUNTIME_DIR/marmotte` si `XDG_RUNTIME_DIR` n'est pas vide, sinon `DATA_DIR / "run"`), `SIMULATION: bool` (`MARMOTTE_SIMULATION`, défaut `false`, `to_bool`). Lus au moment de l'usage (`settings.RUN_DIR`), jamais à l'import d'un module.
  - `ComponentStatus(StrEnum)` : `OK = "ok"`, `FAILED = "failed"`, `UNKNOWN = "unknown"`.
  - `write_json_atomic(path: Path, data: Mapping[str, object]) -> None` : crée le dossier parent, écrit `path.with_name(f".{path.name}.{os.getpid()}.tmp")` (un nom par processus : deux écrivains ne se mélangent pas) puis `os.replace`.
  - `LogLimiter(every_s: float = 60.0, clock: Callable[[], float] = time.monotonic)`, `.allow(key: str) -> bool` : vrai à la première fois et après `every_s` pour la même clé.
  - `SIMULATION_FILE_NAME = "simulation.json"` ; `SimulationState(boot_id: str, boot_monotonic_s: float, camera: ComponentStatus, network: ComponentStatus)` (figée) ; `read_simulation(run_dir: Path) -> SimulationState` (fichier absent ou illisible : en crée un, nouveau démarrage maintenant, `ok`, `ok`) ; `write_simulation(run_dir: Path, state: SimulationState) -> None` ; `new_boot(state: SimulationState) -> SimulationState`.
  - `BootReading(boot_id: str, uptime_s: float)` (figée) ; `BootClock` (Protocol, `read() -> BootReading`) ; `SystemBootClock(boot_id_path: Path = Path("/proc/sys/kernel/random/boot_id"))` (identifiant lu une fois, `time.clock_gettime(time.CLOCK_BOOTTIME)`) ; `SimulatedBootClock(run_dir: Path, monotonic: Callable[[], float] = time.monotonic)` (relit le fichier à chaque `read()`, `uptime_s = monotonic() - boot_monotonic_s`) ; `make_boot_clock(simulation: bool, run_dir: Path) -> BootClock`.
  - Commande `manage.py simulate reboot | camera ok|failed | network ok|failed | show` ; avertit si `SIMULATION` est faux.
  - Fixture automatique `_isolated_runtime(settings, tmp_path)` dans `backend/marmotte/conftest.py` : `settings.RUN_DIR = tmp_path / "run"`, `settings.SIMULATION = False`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestRuntimeSettings` (sous-processus comme `test_settings.py`) : `test_run_dir_defaults_to_xdg_runtime_dir` (`XDG_RUNTIME_DIR=/x` → `/x/marmotte`), `test_run_dir_falls_back_to_data_dir` (sans `XDG_RUNTIME_DIR` → `DATA_DIR/run`), `test_simulation_is_off_by_default`.
  - `TestWriteJsonAtomic` : `test_writes_and_replaces` ; `test_creates_parent_folder` ; `test_leaves_no_temporary_file`.
  - `TestLogLimiter` : `test_allows_once_per_period_and_key` (horloge 0 → vrai ; 30 → faux ; 60 → vrai ; autre clé à 30 → vrai).
  - `TestSimulation` : `test_creates_a_default_state` (`ok`, `ok`, identifiant de 32 caractères) ; `test_round_trip` ; `test_new_boot_changes_id_and_instant` ; `test_unreadable_file_is_replaced`.
  - `TestSystemBootClock` : `test_reads_boot_id_from_file` (fichier de `tmp_path`), `test_uptime_increases`.
  - `TestSimulatedBootClock` : `test_uptime_counts_from_simulated_boot` (monotonic factice 100 → 105 : `uptime_s == 5`) ; `test_reboot_is_seen_at_next_read`.
  - `TestSimulateCommand` (`call_command`) : `test_reboot_changes_boot_id`, `test_camera_failed`, `test_warns_when_simulation_is_off`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/base/tests -v` ; Expected: FAIL (modules absents).
- [ ] **Step 3: Implémenter** les fichiers ci-dessus, avec les signatures des Interfaces.
- [ ] **Step 4: Lancer les tests et les contrôles** — Run: `cd backend && uv run pytest -m "not hardware and not model and not bench" && uv run ruff check && uv run ruff format --check && uv run pyright` ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(backend): add the run folder, the simulation file and the boot clock`

---

### Task 2: État en direct de la détection et lecture au rythme réel

**Files:**
- Create: `backend/marmotte/common/live_status.py`, `backend/marmotte/detection/live_writer.py` ; tests `backend/marmotte/base/tests/test_live_status.py`, `backend/marmotte/detection/tests/test_live_writer.py`, `backend/marmotte/detection/tests/test_paced_source.py`
- Modify: `backend/marmotte/detection/service.py` (`run`), `backend/marmotte/detection/audio.py` (`PacedSource`), `backend/marmotte/detection/__main__.py` (`--realtime`), `backend/marmotte/detection/tests/test_service.py`

**Interfaces:**
- Consumes: `write_json_atomic`, `LogLimiter`, `BootClock`, `BootReading` (tâche 1) ; `PipelineStats` (lot 2).
- Produces :
  - `LIVE_STATUS_FILE_NAME = "detection.json"`, `LIVE_STATUS_MAX_AGE_S = 3.0` ; `LiveStatus(pid: int, boot_id: str, uptime_s: float, listening_s: float, level_db: float, floor_db: float, mic_silent: bool, recent: tuple[tuple[float, float], ...])` (figée ; `recent` = `(uptime_s, level_db)` des tranches des 6 dernières secondes) ; `write_live_status(path: Path, status: LiveStatus) -> None` ; `read_live_status(path: Path) -> LiveStatus | None` (absent, JSON abîmé ou clés manquantes : `None`) ; `fresh_live_status(status: LiveStatus | None, boot: BootReading) -> LiveStatus | None` (même `boot_id` et `boot.uptime_s - status.uptime_s <= 3.0`, sinon `None`).
  - `RECENT_S = 6.0` ; `LiveStatusWriter(path: Path, boot_clock: BootClock, pid: int | None = None)`, `.on_hop(stats: PipelineStats) -> None` (ajoute la tranche, oublie celles de plus de 6 s, `listening_s` = temps depuis le premier appel, écrit ; une erreur d'écriture est journalisée par `LogLimiter` et n'interrompt rien).
  - `run(source, pipeline, sink, stats_every_s=None, *, before_chunk: Callable[[], None] | None = None, on_hop: Callable[[PipelineStats], None] | None = None) -> None` : `before_chunk` avant chaque lecture, `on_hop` après chaque `pipeline.feed`.
  - `PacedSource(source: AudioSource, monotonic: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep)` : rend chaque morceau quand le temps réel a rattrapé le son déjà rendu (`échantillons / SAMPLE_RATE`).
  - `python -m marmotte.detection --wav F --loop --realtime` (`--realtime` sans `--wav` : erreur d'argparse).

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestLiveStatus` : `test_round_trip` ; `test_missing_file_is_none` ; `test_broken_json_is_none` ; `test_missing_key_is_none` ; `test_fresh_requires_same_boot` ; `test_older_than_three_seconds_is_not_fresh` (3,0 frais, 3,1 non).
  - `TestLiveStatusWriter` : `test_writes_level_floor_and_silence` ; `test_keeps_six_seconds_of_history` (14 tranches de 0,5 s : seules celles de moins de 6 s restent) ; `test_listening_counts_from_first_hop` ; `test_write_error_does_not_raise` (dossier en lecture seule : pas d'exception, un seul message par minute).
  - `TestRun` : `test_calls_before_chunk_and_on_hop_for_each_chunk` (source de 3 morceaux : 3 + 1 appels de `before_chunk`, 3 de `on_hop`).
  - `TestPacedSource` : `test_sleeps_to_match_real_time` (horloge et sommeil factices : après 2 morceaux de `HOP`, sommeil cumulé ≈ `HOP / SAMPLE_RATE`) ; `test_end_of_source_is_none`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/base/tests/test_live_status.py marmotte/detection -m "not model and not bench" -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter** (`run` garde son comportement sans les nouveaux paramètres ; le banc et `--print` ne changent pas).
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(detection): write the live status of the micro to the run folder`

---

### Task 3: Module `modes` : énumérations, `ModeState`, calcul du mode

**Files:**
- Create: `backend/marmotte/modes/__init__.py`, `apps.py`, `models/__init__.py`, `models/mode_state.py`, `migrations/__init__.py`, `migrations/0001_initial.py` (générée), `migrations/0002_create_mode_state.py`, `utils/__init__.py` (vide), `utils/machine.py`, `tests/__init__.py`, `tests/tests_models/__init__.py`, `tests/tests_models/test_mode_state.py`, `tests/test_machine.py`
- Modify: `backend/marmotte/common/enums.py` (`Mode.SETUP`, `Service`), `backend/marmotte/settings/django/apps.py` (`"marmotte.modes"`)

**Interfaces:**
- Consumes: `BootReading` (tâche 1).
- Produces :
  - `Mode.SETUP = "setup"` ; `Service(StrEnum)` : `NONE = "none"`, `SIESTE = "sieste"`, `SILENT = "silent"`.
  - `ModeState` (champs et `help_text` du design : `service` (choix `Service`, défaut `none`), `boot_id` (`max_length=64`, vide), `countdown_ends_at_s` (réel, nul), `countdown_s` (entier positif, 30), `maintenance`, `mic_test_failed`, `mic_failure_notified`, `camera_failure_accepted` (booléens, faux), `updated_at` (`auto_now`)) ; `SINGLETON_PK = 1` ; `ModeState.load() -> ModeState` (classmethod, `objects.get_or_create(pk=SINGLETON_PK)[0]` : la migration crée la ligne, `get_or_create` couvre les tests transactionnels qui vident les tables) ; `ModeState.snapshot() -> ModeSnapshot`. Ligne créée par `0002_create_mode_state` (`RunPython`, retour arrière qui la supprime).
  - `STARTUP_MAX_S = 120.0` ; `ModeSnapshot(service: Service, boot_id: str, countdown_ends_at_s: float | None, countdown_s: int, maintenance: bool)` (figée) ; `effective_mode(state: ModeSnapshot, boot: BootReading) -> Mode` (algorithme du design, § « Le calcul du mode ») ; `countdown_remaining_s(state, boot) -> float | None` (seulement en `countdown`) ; `startup_remaining_s(state, boot) -> float | None` (seulement en `starting` : `max(0.0, STARTUP_MAX_S - boot.uptime_s)`) ; `in_service(state: ModeSnapshot) -> bool` (`service != NONE`).

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestEffectiveMode.test_cases` (`pytest.mark.parametrize`, démarrage courant `"b2"`) :
    - `maintenance=True` → `maintenance`, quel que soit le service ;
    - démarrage pas fait (`boot_id="b1"`) : `silent` → `silent` ; `sieste`, uptime 10 → `starting` ; `sieste`, `countdown_s=30`, uptime 149,9 → `starting` ; uptime 150,0 → `sieste` ; `none`, uptime 500 → `starting` ;
    - démarrage fait (`boot_id="b2"`) : `none` → `setup` ; `silent` → `silent` ; `sieste`, fin 100, uptime 99,9 → `countdown` ; uptime 100,0 → `sieste` ; `sieste` sans fin → `sieste`.
  - `TestRemaining` : `test_countdown_remaining` (fin 100, uptime 75,5 → 24,5 ; en `sieste` → `None`) ; `test_startup_remaining` (uptime 30 → 90 ; uptime 130 → 0 ; hors `starting` → `None`).
  - `TestModeState` (`django_db`) : `test_row_exists_after_migrations` (`load()` : `service == "none"`, `countdown_s == 30`) ; `test_snapshot_copies_fields`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/modes -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter**, puis `uv run python manage.py makemigrations modes` et écrire `0002_create_mode_state` à la main (relire les deux).
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1, plus `uv run python manage.py makemigrations --check --dry-run`) ; Expected: tout passe, « No changes detected ».
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(modes): add the mode state and the mode computation`

---

### Task 4: Module `preferences` : réglages et leur API

**Files:**
- Create: `backend/marmotte/preferences/__init__.py`, `apps.py`, `models/__init__.py`, `models/preferences.py`, `migrations/__init__.py`, `migrations/0001_initial.py` (générée), `migrations/0002_create_preferences.py`, `schemas/__init__.py`, `schemas/preferences.py`, `views/__init__.py`, `views/preferences.py`, `api_urls.py`, `tests/__init__.py`, `tests/tests_models/__init__.py`, `tests/tests_models/test_preferences.py`, `tests/tests_views/__init__.py`, `tests/tests_views/test_preferences.py`
- Modify: `backend/marmotte/settings/django/apps.py` (`"marmotte.preferences"`), `backend/marmotte/api.py` (`/preferences`)

**Interfaces:**
- Produces :
  - `Preferences` : `sensitivity` (choix `Sensitivity`, défaut `medium`), `anti_burst_pause_s` (entier, 60, validateurs 30 à 600), `camera_on_demand` (faux), `temperature_offset_c` (réel, 0,0, validateurs −5,0 à 5,0), `countdown_s` (entier, 30, validateurs 5 à 300), `updated_at` ; `Preferences.load() -> Preferences` (ligne `pk=1` créée par `0002_create_preferences`, `get_or_create` comme `ModeState.load()`).
  - Constantes (docstring chacune) : `COUNTDOWN_MIN_S = 5`, `COUNTDOWN_MAX_S = 300`, `ANTI_BURST_PAUSE_MIN_S = 30`, `ANTI_BURST_PAUSE_MAX_S = 600`, `TEMPERATURE_OFFSET_MIN_C = -5.0`, `TEMPERATURE_OFFSET_MAX_C = 5.0`.
  - `PreferencesOut` (les cinq champs) ; `PreferencesPatchIn` (les cinq, facultatifs, bornés par `Field(ge=…, le=…)`).
  - `GET /api/preferences` → `PreferencesOut` ; `PATCH /api/preferences` → `PreferencesOut` (422 hors bornes) ; tag `preferences`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestPreferences` : `test_defaults` (medium, 60, faux, 0,0, 30).
  - `TestPreferencesView` : `test_get_returns_defaults` ; `test_patch_changes_only_given_fields` (`{"countdown_s": 45}` : 45, le reste inchangé, et relu en base) ; `test_patch_rejects_out_of_bounds` (paramétré : `countdown_s` 4 et 301, `anti_burst_pause_s` 29 et 601, `temperature_offset_c` −5,1 et 5,1, `sensitivity` `"max"` → 422) ; `test_patch_accepts_bounds` (5, 300, 30, 600, −5,0, 5,0).
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/preferences -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter**, puis `makemigrations preferences` et la migration de données.
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 3) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(preferences): add the settings of the babyphone and their API`

---

### Task 5: La détection suit le mode et les réglages

**Files:**
- Create: `backend/marmotte/detection/mode_reader.py` ; tests `backend/marmotte/detection/tests/test_mode_reader.py`, `test_reconfigure.py`
- Modify: `backend/marmotte/detection/pipeline.py` (`reconfigure`), `backend/marmotte/detection/decision.py` (`SlidingWindowDecider.set_thresholds`, `AntiBurst.set_pause`), `backend/marmotte/detection/__main__.py` (branchement)

**Interfaces:**
- Consumes: `ModeSnapshot`, `effective_mode` (tâche 3) ; `Preferences.load()` (tâche 4) ; `BootClock`, `make_boot_clock`, `LogLimiter` (tâche 1) ; `LiveStatusWriter`, `run(before_chunk=…, on_hop=…)` (tâche 2).
- Produces :
  - `READ_EVERY_S = 1.0` ; `DetectionInputs(mode: ModeSnapshot, sensitivity: Sensitivity, pause_s: float)` (figée) ; `load_inputs_from_db() -> DetectionInputs` (lit `ModeState` et `Preferences`, ferme la connexion de son fil dans un `finally`) ; `ModeReader(load: Callable[[], DetectionInputs], every_s: float = READ_EVERY_S)` : `.inputs -> DetectionInputs | None`, `.refresh() -> None` (garde l'ancienne valeur si `load` lève, journalise par `LogLimiter`), `.start() -> None` (fil démon `detection-mode-reader`), `.stop() -> None`.
  - `current_mode(reader: ModeReader, boot_clock: BootClock) -> Mode` : `Mode.SIESTE` sans `inputs`, sinon `effective_mode(inputs.mode, boot_clock.read())`.
  - `follow_preferences(pipeline: DetectionPipeline, reader: ModeReader) -> Callable[[], None]` : appelle `pipeline.reconfigure` seulement quand la sensibilité ou la pause a changé.
  - `DetectionPipeline.reconfigure(sensitivity: Sensitivity, pause_s: float) -> None` : nouveaux seuils et nouvelle pause, sans vider la fenêtre glissante ni oublier la dernière alerte.
  - `__main__` sans `--print` : Django prêt, `make_boot_clock(settings.SIMULATION, settings.RUN_DIR)`, un premier `refresh()` puis `start()`, `mode_provider = lambda: current_mode(reader, boot_clock)`, sensibilité et pause de départ lues dans `inputs` (sinon celles de la ligne de commande), `LiveStatusWriter(settings.RUN_DIR / LIVE_STATUS_FILE_NAME, boot_clock)`. `--print` : inchangé (mode `sieste`, pas de fichier, `--sensitivity`).

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestModeReader` : `test_mode_is_sieste_without_any_read` (`load` qui lève dès le départ : `current_mode` → `sieste`) ; `test_keeps_last_inputs_when_the_database_fails` (une lecture réussie, puis `load` lève : `inputs` inchangé, un seul avertissement par minute) ; `test_countdown_ends_without_a_new_read` (instantané `sieste`, fin à 100, horloge 99 → `countdown`, 100 → `sieste`, `load` appelé une seule fois) ; `test_thread_refreshes_every_second` (`every_s=0.01`, `stop()` : plusieurs lectures).
  - `TestLoadInputsFromDb` (`django_db`) : `test_reads_mode_and_preferences` (`service=silent`, sensibilité `high`, pause 120 → mêmes valeurs).
  - `TestReconfigure` (classifieur factice) : `test_keeps_the_sliding_window` (deux tranches positives en `medium`, `reconfigure(high, 60)`, troisième tranche positive → alerte) ; `test_new_pause_applies_to_the_next_alert` (pause 60 → 30 : une alerte 31 s après la précédente passe) ; `TestFollowPreferences.test_reconfigures_only_on_change` (trois appels, une seule valeur changée : un seul `reconfigure`).
  - `TestDetectionMain` (marqueur `model`) : `test_main_follows_silent_mode_and_writes_live_status` (base de `tmp_path` migrée, `service=silent` avec démarrage fait, `--wav` d'un pleur du banc : aucune alerte en file, `RUN_DIR/detection.json` écrit).
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/detection -m "not bench" -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1, plus `uv run pytest -m model marmotte/detection` si le modèle est présent) ; Expected: tout passe, banc compris (`uv run pytest -m bench` inchangé).
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(detection): follow the mode and the settings of the babyphone`

---

### Task 6: Nouveaux types et textes des notifications

**Files:**
- Create: `backend/marmotte/notifications/migrations/0002_<nom généré>.py` (choix de `kind`)
- Modify: `backend/marmotte/common/enums.py` (`NotificationKind`), `backend/marmotte/notifications/utils/texts.py`, `backend/marmotte/notifications/tests/test_texts.py`

**Interfaces:**
- Produces : `NotificationKind` gagne `SIESTE_STARTED = "sieste_started"`, `SILENT_STARTED = "silent_started"`, `SIESTE_ENDED = "sieste_ended"`, `SILENT_ENDED = "silent_ended"`, `SIESTE_RESUMED = "sieste_resumed"`, `SILENT_RESUMED = "silent_resumed"`, `MIC_FAILED = "mic_failed"`, `MIC_RESTORED = "mic_restored"`, `MIC_RESTORED_SILENT = "mic_restored_silent"`, `RECIPIENT_ADDED = "recipient_added"` ; `_information(title, body, navigate_path, urgency: Urgency = Urgency.NORMAL)`.

Textes (spec § 15, « Définitif »), `navigate_path="/"`, garde `INFO_TTL_S`, priorité normale sauf `MIC_FAILED` (haute) ; `{t}` = `HH:MM` de `event_at` :

| Type | Titre | Texte |
|---|---|---|
| `SIESTE_STARTED` | `Sieste lancée` | `Alertes actives à {t}` (`event_at` = fin du compte à rebours) |
| `SILENT_STARTED` | `Surveillance silencieuse` | `Alertes coupées depuis {t}` |
| `SIESTE_ENDED` | `Sieste terminée` | `Plus d'alertes depuis {t}` |
| `SILENT_ENDED` | `Surveillance terminée` | `Terminée à {t}` |
| `SIESTE_RESUMED` | `Babyphone redémarré` | `Sieste reprise, alertes actives à {t}` (`event_at` = fin du compte à rebours) |
| `SILENT_RESUMED` | `Babyphone démarré en Surveillance` | `Les alertes restent coupées` |
| `MIC_FAILED` | `Micro en panne` | `Les alertes ne fonctionnent plus depuis {t}` |
| `MIC_RESTORED` | `Micro rétabli` | `Les alertes fonctionnent à nouveau` |
| `MIC_RESTORED_SILENT` | `Micro rétabli` | `Tu peux relancer la sieste` |
| `RECIPIENT_ADDED` | `Alertes activées` | `Tu reçois les alertes du babyphone` |

- [ ] **Step 1: Écrire les tests qui échouent** — `TestNotificationContent.test_lot_4_texts` (paramétré sur le tableau, `event_at` = 14:32 heure de Paris : titre, texte, `navigate_path == "/"`, `ttl_s == INFO_TTL_S`, urgence) ; `test_mic_failed_is_urgent`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/notifications/tests/test_texts.py -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter**, puis `makemigrations notifications` (seuls les choix de `kind` changent).
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 3) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(notifications): add the texts of the modes and of the micro`

---

### Task 7: Micro, caméra, réseau et test avec un bruit

**Files:**
- Create: `backend/marmotte/status/__init__.py`, `apps.py`, `utils/__init__.py`, `utils/mic.py`, `utils/probes.py`, `utils/mic_test.py`, `tests/__init__.py`, `tests/test_mic.py`, `tests/test_probes.py`, `tests/test_mic_test.py` ; `backend/marmotte/base/utils/errors.py`, `backend/marmotte/base/tests/test_errors.py`
- Modify: `backend/marmotte/common/enums.py` (`MicStatus`, `MicTestState`, `RefusalCode`), `backend/marmotte/settings/django/apps.py` (`"marmotte.status"`)

**Interfaces:**
- Consumes: `LiveStatus`, `fresh_live_status` (tâche 2) ; `BootReading`, `read_simulation`, `ComponentStatus` (tâche 1).
- Produces :
  - `MicStatus` : `OK = "ok"`, `SILENT = "silent"`, `TEST_FAILED = "test_failed"`, `UNKNOWN = "unknown"`. `MicTestState` : `IDLE`, `RUNNING`, `PASSED`, `FAILED`, `UNAVAILABLE` (valeurs en minuscules). `RefusalCode` : `MAINTENANCE = "maintenance"`, `MIC_NOT_OK = "mic_not_ok"`, `NO_RECIPIENT = "no_recipient"`, `NO_VALID_RECIPIENT = "no_valid_recipient"`, `ALREADY_RUNNING = "already_running"`, `SIESTE_RUNNING = "sieste_running"`, `NOT_IN_SERVICE = "not_in_service"`, `LAST_RECIPIENT = "last_recipient"`, `TEST_RUNNING = "test_running"`, `DETECTION_UNAVAILABLE = "detection_unavailable"`, `CAMERA_NOT_FAILED = "camera_not_failed"`.
  - `ActionRefused(code: RefusalCode, detail: str)` (exception ; attributs `code`, `detail`).
  - `SIGNAL_DB = -100.0`, `OK_WINDOW_S = 2.0` ; `mic_status(live: LiveStatus | None, mic_test_failed: bool) -> MicStatus` (`live` déjà filtré par `fresh_live_status`) : `TEST_FAILED` si `mic_test_failed` ; sinon `UNKNOWN` sans `live` ; `SILENT` si `live.mic_silent` ; `OK` si `listening_s >= 2.0` et toutes les tranches de `recent` des 2 dernières secondes > −100 dBFS (au moins une) ; `UNKNOWN` sinon. `is_mic_failure(status: MicStatus) -> bool` (`SILENT`, `TEST_FAILED`).
  - `CameraProbe`, `NetworkProbe` (Protocols, `status() -> ComponentStatus`) ; `SimulatedCameraProbe(run_dir: Path)`, `SimulatedNetworkProbe(run_dir: Path)` (lisent `read_simulation`) ; `UncheckedCameraProbe` (`UNKNOWN`, jusqu'au lot 5) ; `AssumedNetworkProbe` (`OK`, jusqu'au lot 9) ; `make_probes(simulation: bool, run_dir: Path) -> tuple[CameraProbe, NetworkProbe]`.
  - `MIC_TEST_DURATION_S = 5.0`, `MIC_TEST_MARGIN_DB = 12.0` ; `MicTester` : `.start(live: LiveStatus | None, boot: BootReading) -> None` (lève `ActionRefused(TEST_RUNNING)` pendant un test, `ActionRefused(DETECTION_UNAVAILABLE)` sans `live`) ; `.tick(live: LiveStatus | None, boot: BootReading) -> MicTestState | None` (rend `PASSED`, `FAILED` ou `UNAVAILABLE` une seule fois, au premier appel après la fin de la fenêtre) ; `.state -> MicTestState` (dernier résultat, `IDLE` au départ) ; `.remaining_s(boot) -> float | None` ; `.level_db(live) -> float | None` (seulement pendant un test).

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestMicStatus` : `test_no_live_status_is_unknown` ; `test_fresh_detection_with_dead_micro_is_not_ok` (`listening_s=1`, tranches à −120 → `UNKNOWN`) ; `test_signal_for_two_seconds_is_ok` ; `test_one_silent_hop_in_window_is_not_ok` ; `test_digital_silence_is_silent` ; `test_failed_test_wins_over_ok`.
  - `TestProbes` : `test_simulated_camera_follows_file` ; `test_unchecked_camera_is_unknown` ; `test_make_probes_outside_simulation`.
  - `TestMicTester` (`LiveStatus` et `BootReading` construits à la main) : `test_loud_sound_passes` (bruit de fond −60, une tranche à −47 dans la fenêtre → `PASSED`) ; `test_quiet_room_fails` (tranches à −55 → `FAILED`) ; `test_result_only_after_five_seconds` (`tick` à 4,9 s → `None`) ; `test_result_is_returned_once` ; `test_stale_live_status_is_unavailable` ; `test_second_start_is_refused` (`TEST_RUNNING`) ; `test_start_without_detection_is_refused` (`DETECTION_UNAVAILABLE`) ; `test_level_only_while_running`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/status marmotte/base/tests/test_errors.py -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(status): add the micro status, the noise test and the probes`

---

### Task 8: Destinataires : règles et API

**Files:**
- Create: `backend/marmotte/phones/utils/__init__.py`, `utils/recipients.py`, `schemas/__init__.py`, `schemas/phone.py`, `views/__init__.py`, `views/phone.py`, `api_urls.py`, `tests/test_recipients.py`, `tests/tests_views/__init__.py`, `tests/tests_views/test_phone.py` ; `backend/marmotte/base/schemas/error.py`
- Modify: `backend/marmotte/base/schemas/__init__.py`, `backend/marmotte/api.py` (`/phones`)

**Interfaces:**
- Consumes: `ModeState.load()`, `in_service` (tâche 3) ; `ActionRefused`, `RefusalCode` (tâche 7) ; `recipients()`, `remove_recipient()`, `enqueue()` (lot 3) ; `NotificationKind.RECIPIENT_ADDED` (tâche 6).
- Produces :
  - `set_receives_alerts(phone: Phone, receives: bool, *, now: datetime | None = None) -> Phone` : rien si déjà dans cet état (entrée 14 du backlog) ; retrait du dernier téléphone `receives_alerts` en service → `ActionRefused(LAST_RECIPIENT)` ; `false` → `remove_recipient` ; `true` → `enqueue(RECIPIENT_ADDED, now, to=[phone])`. Une transaction ; le téléphone est relu dans la transaction.
  - `take_alerts(phone: Phone, *, now: datetime | None = None) -> list[Phone]` : ce téléphone destinataire (avec « Alertes activées » s'il ne l'était pas), tous les autres retirés (« Alertes coupées » à ceux qui l'étaient) ; une transaction ; rend tous les téléphones par `id`.
  - `launch_refusal() -> RefusalCode | None` : `NO_RECIPIENT` si aucun téléphone n'a `receives_alerts`, `NO_VALID_RECIPIENT` si `recipients()` est vide, sinon `None`.
  - `ErrorOut(detail: str, code: str)` ; `PhoneOut(id: int, name: str, receives_alerts: bool, subscription_valid: bool)` ; `PhonePatchIn(receives_alerts: bool)` ; `phone_out(phone: Phone) -> PhoneOut`.
  - `GET /api/phones` → `list[PhoneOut]` ; `PATCH /api/phones/{phone_id}` → `{200: PhoneOut, 404: ErrorOut, 409: ErrorOut}` ; `POST /api/phones/{phone_id}/take-alerts` → `{200: list[PhoneOut], 404: ErrorOut}` ; tag `phones`.

- [ ] **Step 1: Écrire les tests qui échouent** (`django_db`, `make_phone` du lot 3)
  - `TestSetReceivesAlerts` : `test_removing_twice_sends_one_message` (entrée 14 : une seule notification `recipient_removed`) ; `test_last_recipient_cannot_be_removed_in_service` (`service=sieste` → `LAST_RECIPIENT`, rien en file) ; `test_last_recipient_can_be_removed_in_setup` ; `test_adding_sends_recipient_added`.
  - `TestTakeAlerts` : `test_makes_this_phone_the_only_recipient` (l'autre reçoit `recipient_removed`, celui-ci rien s'il l'était déjà).
  - `TestLaunchRefusal` : `test_no_recipient`, `test_no_valid_recipient` (abonnement `invalid_at` posé), `test_ok`.
  - `TestConcurrentRemovals` (`django_db(transaction=True)`) : `test_concurrent_removals_keep_one_recipient` (deux fils, chacun retire l'autre téléphone, en service : un seul réussit, l'autre lève `LAST_RECIPIENT`, un destinataire reste).
  - `TestPhoneViews` : `test_list` ; `test_patch_returns_409_with_code` (`{"code": "last_recipient"}`) ; `test_patch_unknown_phone_is_404` ; `test_take_alerts`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/phones -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(phones): add the API of the alert recipients`

---

### Task 9: Actions sur les modes et démarrage

**Files:**
- Create: `backend/marmotte/modes/utils/actions.py`, `backend/marmotte/modes/tests/test_actions.py`, `backend/marmotte/modes/tests/test_start_boot.py`

**Interfaces:**
- Consumes: `ModeState`, `effective_mode`, `STARTUP_MAX_S` (tâche 3) ; `Preferences.load()` (tâche 4) ; `NotificationKind` (tâche 6) ; `MicStatus`, `ActionRefused`, `RefusalCode` (tâche 7) ; `launch_refusal()` (tâche 8) ; `enqueue()` (lot 3).
- Produces (chaque fonction : une transaction, état écrit et notifications en file ensemble ; `now` par défaut `timezone.now()`) :
  - `launch_sieste(boot: BootReading, mic: MicStatus, *, countdown_s: int | None = None, now: datetime | None = None) -> ModeState` : refus dans l'ordre `MAINTENANCE`, `ALREADY_RUNNING` (`countdown` ou `sieste`), `MIC_NOT_OK` (`mic != OK`), `launch_refusal()` ; écrit `service=sieste`, `boot_id`, `countdown_s` (paramètre, sinon `Preferences.countdown_s`), `countdown_ends_at_s = boot.uptime_s + countdown_s` ; `SIESTE_STARTED` avec `event_at = now + countdown_s`.
  - `launch_silent(boot: BootReading, *, now=None) -> ModeState` : refus `MAINTENANCE`, `ALREADY_RUNNING` (`silent`), `launch_refusal()` ; `service=silent`, fin vidée, `boot_id` ; `SILENT_STARTED`.
  - `end_service(boot: BootReading, *, now=None) -> ModeState` : refus `MAINTENANCE`, `NOT_IN_SERVICE` ; `service=none`, fin vidée ; `SIESTE_ENDED` (service `sieste`) ou `SILENT_ENDED`.
  - `start_boot(boot: BootReading, mic: MicStatus, *, now=None) -> ModeState` : rien si `boot_id` est déjà le démarrage courant ; sinon `boot_id`, `mic_failure_notified=False`, puis selon `service` : `sieste` → `countdown_s` = préférence, `countdown_ends_at_s = min(boot.uptime_s + countdown_s, STARTUP_MAX_S + countdown_s)`, `SIESTE_RESUMED` (`event_at` = heure de la fin) si `mic == OK`, sinon `MIC_FAILED` et `mic_failure_notified=True` ; `silent` → `SILENT_RESUMED`, puis `MIC_FAILED` (et le drapeau) si `mic != OK` ; `none` → rien.
  - `enter_maintenance(boot: BootReading) -> ModeState` (refus `SIESTE_RUNNING` en `countdown` ou `sieste`) ; `leave_maintenance() -> ModeState` (pour le lot 11 ; aucune notification au lot 4).

- [ ] **Step 1: Écrire les tests qui échouent** (`django_db`, un destinataire valide par défaut, `BootReading("b", …)`)
  - `TestLaunchSieste` : `test_starts_countdown_from_preferences` (uptime 10, préférence 30 → fin 40, `SIESTE_STARTED` en file, texte « Alertes actives à » l'heure de `now + 30 s`) ; `test_countdown_given_at_launch` (45) ; `test_refused_when_mic_not_ok` ; `test_refused_without_recipient` (`NO_RECIPIENT`) ; `test_refused_without_valid_recipient` ; `test_refused_when_already_running` ; `test_refused_in_maintenance` ; `test_from_silent` (permis).
  - `TestLaunchSilent` : `test_from_setup`, `test_from_sieste`, `test_with_failed_micro` (permis), `test_refused_without_recipient`.
  - `TestEndService` : `test_ends_sieste` (`setup`, `SIESTE_ENDED`), `test_ends_silent` (`SILENT_ENDED`), `test_refused_in_setup` (`NOT_IN_SERVICE`).
  - `TestStartBoot` : `test_first_boot_goes_to_setup` (rien en file) ; `test_resumes_sieste_with_countdown` (uptime 20 → fin 50, `SIESTE_RESUMED`) ; `test_late_boot_keeps_sieste` (uptime 200, compte à rebours 30 → fin 150 ≤ 200 : mode `sieste`) ; `test_resumes_sieste_with_failed_micro` (`MIC_FAILED` seul, drapeau posé) ; `test_resumes_silent` (`SILENT_RESUMED`) ; `test_resumes_silent_with_failed_micro` (deux notifications) ; `test_same_boot_twice_does_nothing`.
  - `TestMaintenance` : `test_refused_in_sieste`, `test_from_silent_then_leave`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/modes -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(modes): add the mode actions and the start-up handling`

---

### Task 10: État complet et API des modes, du test du micro et de la caméra

**Files:**
- Create: `backend/marmotte/status/schemas/__init__.py`, `schemas/state.py`, `utils/state.py`, `utils/camera.py`, `runtime.py`, `views/__init__.py`, `views/state.py`, `views/mic_test.py`, `views/camera.py`, `api_urls.py`, `tests/test_state.py`, `tests/test_camera.py`, `tests/tests_views/__init__.py`, `tests/tests_views/test_state.py`, `tests/tests_views/test_mic_test.py`, `tests/tests_views/test_camera.py`, `tests/fakes.py` ; `backend/marmotte/modes/schemas/__init__.py`, `schemas/mode.py`, `views/__init__.py`, `views/mode.py`, `api_urls.py`, `tests/tests_views/__init__.py`, `tests/tests_views/test_mode.py`
- Modify: `backend/marmotte/api.py` (`status` sous `""`, `modes` sous `/modes`), `backend/marmotte/conftest.py` (remise à zéro du runtime)

**Interfaces:**
- Consumes: tâches 1 à 9.
- Produces :
  - Schémas : `MicOut(status: MicStatus, level_db: float | None)`, `MicTestOut(state: MicTestState, remaining_s: float | None)`, `CameraOut(status: ComponentStatus, failure_accepted: bool)`, `NetworkOut(status: ComponentStatus)`, `StateOut(mode: Mode, service: Service, countdown_remaining_s: float | None, startup_remaining_s: float | None, mic: MicOut, mic_test: MicTestOut, camera: CameraOut, network: NetworkOut, recipients: list[PhoneOut], sieste_blocked_by: list[RefusalCode], silent_blocked_by: list[RefusalCode], version: str)` ; `SiesteIn(countdown_s: int | None = Field(None, ge=5, le=300))`.
  - `WebRuntime` (dataclass : `boot_clock: BootClock`, `camera: CameraProbe`, `network: NetworkProbe`, `tester: MicTester`, `latest_state: StateOut | None = None`, `latest_at_s: float | None = None`) ; `get_runtime() -> WebRuntime` (créé une fois depuis `settings.SIMULATION` et `settings.RUN_DIR`) ; `set_runtime(runtime: WebRuntime | None) -> None` (tests).
  - `read_live(runtime: WebRuntime, boot: BootReading) -> LiveStatus | None` (lit `RUN_DIR/detection.json` et filtre par `fresh_live_status`).
  - `sieste_blocked_by(mode: Mode, mic: MicStatus, recipient_refusal: RefusalCode | None) -> list[RefusalCode]`, `silent_blocked_by(mode: Mode, recipient_refusal: RefusalCode | None) -> list[RefusalCode]` (mêmes règles que la tâche 9, pour griser les boutons).
  - `build_state(runtime: WebRuntime) -> StateOut` : lit tout, sans rien écrire ; `current_state(runtime: WebRuntime, monotonic: Callable[[], float] = time.monotonic) -> StateOut` : `latest_state` s'il date de moins de 2 s, sinon `build_state`.
  - `accept_camera_failure(camera: ComponentStatus) -> ModeState` (refus `CAMERA_NOT_FAILED` si `camera != FAILED`).
  - Routes : `GET /api/state` → `StateOut` ; `POST /api/modes/sieste` (corps `SiesteIn`), `POST /api/modes/silent`, `POST /api/modes/end` → `{200: StateOut, 409: ErrorOut}` ; `POST /api/mic-test` → `{202: StateOut, 409: ErrorOut, 503: ErrorOut}` ; `POST /api/camera/accept-failure` → `{200: StateOut, 409: ErrorOut}`. Un `ActionRefused` devient `ErrorOut(detail, code)` avec 409 (503 pour `DETECTION_UNAVAILABLE`).
  - `tests/fakes.py` : `FakeBootClock(boot_id="b", uptime_s=0.0)` (attributs modifiables), `FakeProbe(status)`, `make_runtime(...) -> WebRuntime`.

- [ ] **Step 1: Écrire les tests qui échouent** (`django_db`, runtime factice installé par `set_runtime`)
  - `TestBuildState` : `test_setup_with_healthy_components` (`mode == "setup"`, `sieste_blocked_by == []`) ; `test_countdown_remaining_is_relative` ; `test_sieste_blocked_by_failed_micro_and_no_recipient` (`["mic_not_ok", "no_recipient"]`) ; `test_level_only_during_mic_test`.
  - `TestCurrentState` : `test_uses_latest_state_when_recent` ; `test_rebuilds_when_old`.
  - `TestModeViews` : `test_launch_sieste_returns_countdown` (200, `mode == "countdown"`, `countdown_remaining_s == 30`) ; `test_launch_sieste_with_dead_micro_is_409` (`code == "mic_not_ok"`) ; `test_launch_sieste_rejects_countdown_out_of_bounds` (422) ; `test_silent_then_end`.
  - `TestMicTestView` : `test_starts_test` (202, `mic_test.state == "running"`) ; `test_second_test_is_409` ; `test_without_detection_is_503`.
  - `TestCameraView` : `test_accept_failed_camera` ; `test_accept_working_camera_is_409`.
  - `TestStateView` : `test_get_state`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/status marmotte/modes -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; vérifier aussi `/api/docs` à la main (`uv run uvicorn marmotte.asgi:application --port <libre>`) ; Expected: tout passe, les routes apparaissent avec leurs schémas.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(status): add the state of the babyphone and the API of the modes`

---

### Task 11: La boucle du web (un tour)

**Files:**
- Create: `backend/marmotte/status/utils/mic_incidents.py`, `backend/marmotte/status/utils/web_loop.py`, `backend/marmotte/status/tests/test_mic_incidents.py`, `backend/marmotte/status/tests/test_web_loop.py`

**Interfaces:**
- Consumes: `start_boot` (tâche 9) ; `mic_status`, `is_mic_failure`, `MicTester` (tâche 7) ; `WebRuntime`, `build_state`, `read_live` (tâche 10) ; `enqueue()` (lot 3).
- Produces :
  - `MIC_BACK_AFTER_S = 5.0` ; `MicIncidentTracker(back_after_s: float = MIC_BACK_AFTER_S)`, `.step(state: ModeState, mode: Mode, mic: MicStatus, boot: BootReading, now: datetime) -> None` : en service et démarrage fait, micro en panne, drapeau faux → `MIC_FAILED`, drapeau vrai ; micro `ok` depuis 5 s (mémoire du processus) et drapeau vrai → `MIC_RESTORED` en `countdown` ou `sieste`, `MIC_RESTORED_SILENT` sinon, drapeau faux. Rien pendant `starting`.
  - `LOOP_EVERY_S = 0.5` ; `is_ready(mic: MicStatus, camera: ComponentStatus, network: ComponentStatus) -> bool` (les trois `OK`) ; `WebLoop(runtime: WebRuntime, clock: Callable[[], datetime] = timezone.now)`, `.run_once() -> StateOut` : lit l'horloge du démarrage, `ModeState`, le fichier en direct, la caméra et le réseau ; `start_boot` si le démarrage n'est pas fait et (`is_ready` ou `uptime >= STARTUP_MAX_S`) ; `tester.tick` → `mic_test_failed` (vrai si `FAILED`, faux si `PASSED`) ; `MicIncidentTracker.step` ; `camera_failure_accepted=False` si la caméra est `OK` ; enfin `build_state`, rangé dans `runtime.latest_state` et `latest_at_s`.

- [ ] **Step 1: Écrire les tests qui échouent** (`django_db`, runtime factice, fichier en direct écrit dans `tmp_path`)
  - `TestStartUp` : `test_waits_for_camera` (caméra `unknown`, uptime 60 → `starting`) ; `test_ready_before_two_minutes` (tout `ok` à uptime 40 → `setup`) ; `test_two_minutes_without_camera` (uptime 120 → `setup`) ; `test_resume_notifies_once` (deux tours : un seul `SIESTE_RESUMED`) ; `test_web_restart_in_same_boot_changes_nothing` (Sieste en cours, nouveau `WebLoop` : aucune notification, fin du compte à rebours inchangée).
  - `TestMicIncidents` : `test_failure_in_sieste_notifies_once` (trois tours en `silent` : un `MIC_FAILED`) ; `test_restored_after_five_seconds` (4,9 s : rien ; 5,0 s : `MIC_RESTORED`) ; `test_restored_in_silent_mode` (`MIC_RESTORED_SILENT`) ; `test_restored_after_end_of_service` (`MIC_RESTORED_SILENT`) ; `test_failure_in_setup_is_not_notified` ; `test_launch_silent_with_failed_micro_notifies` ; `test_detection_restart_with_dead_micro_sends_no_restored` (`MIC_FAILED` envoyé, puis fichier d'une détection qui redémarre : `listening_s` 0,5 à 9, tranches à −120 → aucun `MIC_RESTORED`) ; `test_no_duplicate_after_web_restart` (drapeau en base : un nouveau traqueur n'envoie rien).
  - `TestMicTestInLoop` : `test_failed_test_marks_micro_failed` ; `test_passed_test_clears_flag`.
  - `TestCameraInLoop` : `test_accepted_failure_is_cleared_when_camera_returns`.
  - `TestRunOnce` : `test_stores_latest_state`.
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/status -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1) ; Expected: tout passe.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(status): add the loop of the web service`

---

### Task 12: Tâche asynchrone, verrou, cycle de vie ASGI, SSE et `just web`

**Files:**
- Create: `backend/marmotte/base/utils/lifespan.py`, `backend/marmotte/base/tests/test_lifespan.py`, `backend/marmotte/status/utils/loop_task.py`, `backend/marmotte/status/utils/stream.py`, `backend/marmotte/status/views/events.py`, `backend/marmotte/status/tests/test_loop_task.py`, `backend/marmotte/status/tests/test_stream.py`, `backend/marmotte/status/tests/tests_views/test_events.py`, `backend/marmotte/base/tests/test_uvicorn.py`
- Modify: `backend/marmotte/asgi.py`, `backend/marmotte/status/api_urls.py`, `justfile` (recette `web`)

**Interfaces:**
- Consumes: `WebLoop`, `LOOP_EVERY_S` (tâche 11) ; `get_runtime`, `current_state`, `StateOut` (tâche 10) ; `LogLimiter` (tâche 1).
- Produces :
  - `LifespanApp(app: ASGIApp, on_startup: Callable[[], Awaitable[None]], on_shutdown: Callable[[], Awaitable[None]])` : application ASGI ; `scope["type"] == "lifespan"` → répond `lifespan.startup.complete` (ou `.failed` avec le message si `on_startup` lève) puis `lifespan.shutdown.complete` ; le reste va à `app`.
  - `LOCK_RETRY_S = 5.0` ; `LoopLock(path: Path)` : `.acquire() -> bool` (`fcntl.flock(LOCK_EX | LOCK_NB)`, faux si pris), `.release() -> None` ; `async def run_web_loop(loop: WebLoop, lock: LoopLock, stop: asyncio.Event, *, every_s: float = LOOP_EVERY_S, lock_retry_s: float = LOCK_RETRY_S) -> None` (tant que le verrou n'est pas pris : le retente ; ensuite `await sync_to_async(loop.run_once)()` puis attente ; une erreur d'un tour est journalisée par `LogLimiter`, la boucle continue ; libère le verrou à la fin) ; `async def start_web_loop() -> None` et `async def stop_web_loop() -> None` (tâche gardée au niveau du module ; l'arrêt pose `stop` et attend la fin).
  - `KEEPALIVE_S = 15.0` ; `comparable(state: StateOut) -> dict[str, object]` (sans `countdown_remaining_s`, `startup_remaining_s` ni `mic_test.remaining_s`) ; `state_stream(source: Callable[[], Awaitable[StateOut]], *, every_s: float = LOOP_EVERY_S, keepalive_s: float = KEEPALIVE_S, monotonic: Callable[[], float] = time.monotonic, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> AsyncIterator[StateOut]` : premier état tout de suite, puis à chaque changement de `comparable`, et au moins toutes les 15 s.
  - `GET /api/state/events` : vue `async`, `response=SSE[StateOut]`, source `sync_to_async(current_state)` sur `get_runtime()`.
  - `marmotte/asgi.py` : `application = LifespanApp(get_asgi_application(), start_web_loop, stop_web_loop)`.
  - `just web` : `cd backend && uv run uvicorn marmotte.asgi:application --reload --timeout-graceful-shutdown 3`.

- [ ] **Step 1: Écrire les tests qui échouent** (`asyncio.run` dans des tests synchrones)
  - `TestLifespanApp` : `test_startup_and_shutdown` (messages envoyés dans l'ordre, rappels appelés une fois) ; `test_startup_failure_is_reported` (`lifespan.startup.failed`, message) ; `test_http_goes_to_django`.
  - `TestLoopLock` : `test_second_lock_fails_while_held` (deux `LoopLock` sur le même fichier) ; `test_released_lock_can_be_taken`.
  - `TestRunWebLoop` (`django_db(transaction=True)`) : `test_runs_until_stopped` ; `test_error_in_a_round_does_not_stop_the_loop` (un `run_once` qui lève une fois) ; `test_waits_for_the_lock` (verrou tenu, puis libéré : la boucle démarre au plus `lock_retry_s` après).
  - `TestStateStream` (horloge et sommeil factices) : `test_first_state_at_once` ; `test_no_resend_when_unchanged` ; `test_resend_on_change` ; `test_countdown_ticking_is_not_a_change` ; `test_keepalive_after_fifteen_seconds` ; `test_stops_when_cancelled`.
  - `TestEventsView` (client asynchrone de Django) : `test_streams_state_as_sse` (en-tête `text/event-stream`, premier morceau `data: {` … `"mode"` …).
  - `TestUvicorn` : `test_stops_quickly_with_an_open_sse_connection` (sous-processus Uvicorn sur un port libre, `MARMOTTE_SIMULATION=true`, `RUN_DIR` et `DATA_DIR` de `tmp_path` migrés ; une connexion SSE ouverte dans un fil ; `SIGTERM` : sortie en moins de 6 s ; `curl`/`urllib` avec délai, jamais sans fin).
- [ ] **Step 2: Lancer, vérifier l'échec** — Run: `cd backend && uv run pytest marmotte/base marmotte/status -v` ; Expected: FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer les tests et les contrôles** (commande de la tâche 1, puis `just lint` et `just test`) ; essai à la main : `just web`, `curl -N --max-time 20 http://localhost:<port>/api/state/events` ; Expected: tout passe, un état arrive tout de suite puis au moins toutes les 15 s.
- [ ] **Step 5: Commit** (accord de l'auteur) — `feat(status): stream the state of the babyphone over SSE`

---

### Task 13: Documentation

**Files:**
- Create: `docs/features/modes-et-etat.md` (skill `write-doc`)
- Modify: `docs/features/detection-des-pleurs.md`, `docs/features/notifications.md`, `CLAUDE.md`, `backend/README.md`, `backend/.env.example`, `docs/backlog.md` (local : entrée 13 complétée, entrée 14 « Traité »), `docs/technique/choix-techniques-et-architecture.md` (§ 9.3 : tables réelles)

- [ ] **Step 1: Écrire `modes-et-etat.md`** : à quoi sert le module, les modes et le démarrage (schéma d'états), l'horloge du démarrage, le fichier en direct, les tests du micro et les pannes, les réglages, les destinataires, l'API et `StateOut`, le SSE et la boucle du web, Uvicorn, la simulation et le **parcours du livrable** pas à pas (commandes exactes), les limites connues (API sans protection avant le lot 8, détection arrêtée non notifiée avant le lot 10, Maintenance bloquée).
- [ ] **Step 2: Mettre à jour** :
  - `detection-des-pleurs.md` : vrai mode, repli à 2 min 30, réglages à chaud, fichier en direct, `--realtime` ;
  - `notifications.md` : nouveaux types, règle des destinataires, entrée 14 réglée ;
  - `CLAUDE.md` : tableau des commandes (`just web`, `manage.py simulate`, `--realtime`), réglages `MARMOTTE_RUN_DIR` et `MARMOTTE_SIMULATION`, organisation (`modes`, `preferences`, `status`), piège « un seul processus Uvicorn, `--timeout-graceful-shutdown` » ;
  - `backend/README.md`, `backend/.env.example` ;
  - § 9.3 de la doc technique : `modes.ModeState` et `preferences.Preferences` construits ;
  - backlog local : entrée 13 (l'API des modes et des destinataires n'est pas protégée non plus), entrée 14 « Traité » après vérification dans le code.
- [ ] **Step 3: Vérifier** — Run: `just lint` (aucun fichier de code touché) et relire les liens ; Expected: tout passe.
- [ ] **Step 4: Commit** (accord de l'auteur) — `docs(backend): document the modes, the state and the simulation`

---

### Task 14: Livrable en simulation (avec l'auteur), essai facultatif sur le Pi

- [ ] **Step 1: Préparer** : `backend/.env` avec `MARMOTTE_SIMULATION=true` ; `uv run python manage.py migrate` ; trois terminaux : `just web`, `uv run python -m marmotte.notifications`, `uv run python -m marmotte.detection --wav <pleur du banc> --loop --realtime` ; un quatrième : `curl -N --max-time 600 http://localhost:8000/api/state/events` ; `/api/docs` dans le navigateur ; Google Chrome abonné par `/push-test/` (`MARMOTTE_PUSH_TEST_PAGE=true`).
- [ ] **Step 2: Parcours** (l'auteur coche chaque point) :
  1. `manage.py simulate reboot` puis `camera failed` : `starting` jusqu'à 2 min, puis `setup` avec `camera.status == "failed"` ; `POST /api/camera/accept-failure` ; `camera ok` : `failure_accepted` repasse à faux.
  2. `POST /api/mic-test` pendant que la détection lit le fichier de pleur (le son monte nettement) : `passed` ; détection relancée sur un bruit de fond calme et régulier du banc : `failed`, Sieste refusée (`mic_not_ok`) jusqu'à un test réussi.
  3. `POST /api/modes/sieste` `{"countdown_s": 10}` : `countdown` puis `sieste`, notification « Sieste lancée » ; une alerte de pleur arrive après la fin du compte à rebours, aucune avant.
  4. `POST /api/modes/silent` : plus d'alerte, « Surveillance silencieuse » ; `POST /api/modes/end` : `setup`, « Surveillance terminée ».
  5. Sieste lancée, `simulate reboot` : `starting`, puis compte à rebours et « Babyphone redémarré » ; même chose en Surveillance : « Babyphone démarré en Surveillance » tout de suite.
  6. Détection relancée sur un fichier de silence en Sieste : « Micro en panne » (priorité haute) au bout de ~10 s ; relancée sur le pleur : « Micro rétabli » après ~5 s.
  7. Web arrêté en Sieste : la détection alerte encore ; web relancé : ni compte à rebours ni notification.
  8. Destinataires : retirer le dernier en service (409), « Je prends les alertes ».
- [ ] **Step 3: Essai facultatif sur le Pi** (`just deploy`, vrai micro) : en Sieste, débrancher le micro → « Micro en panne » ; le rebrancher → « Micro rétabli ». Noter les résultats dans `docs/plans/resultats-tests-prealables.md` (section « Lot 4 »).
- [ ] **Step 4: Ajuster si besoin** le seuil de 12 dB ou les 5 s de retour (commit à part, accord de l'auteur), puis relire le backlog et créer la PR (skills `pre-push` et `pr-create`, `Closes #6`).
