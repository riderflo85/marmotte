# Lot 10 : capteur et surveillance — plan détaillé

**Goal:** aucune panne silencieuse, et un téléphone qui ne sonne pas pour rien : programmes bloqués relancés, pannes qui durent ou se répètent notifiées, état complet dans l'app, bouton de redémarrage, température et humidité de la chambre (issue #12).

**Architecture:** systemd relance ce qui s'arrête ou se bloque (`Type=notify`, `WatchdogSec=`), chaque programme lui donnant un signe de vie depuis la boucle qui travaille. Le web observe la détection, l'envoi, la caméra et le micro avec des règles pures (`status/utils/failures.py`), prévient les parents, et vide la file lui-même quand le service des notifications est en panne. Un module `marmotte/climate/` lit le capteur par le pilote du noyau, et la température de la puce du Pi.

**Tech Stack:** Python 3.14, Django 6, django-ninja, systemd (`sd_notify` écrit à la main, un message sur un socket), polkit, pilote du noyau `sht3x` ; React 19, TypeScript, TanStack Query. **Aucune dépendance nouvelle.**

**Spec:** `docs/plans/2026-12-28-lot-10-capteur-surveillance-design.md`, validé par l'auteur le 2026-12-28. Le lire en entier avant une tâche.

## Global Constraints

- Voir `docs/plans/2026-11-19-plan-directeur-v1.md` (« Global Constraints ») et `CLAUDE.md` : typage complet, docstrings sous les constantes et les champs, un fichier par objet, tests en classes avec docstring et `# GIVEN / # WHEN / # THEN`, liens MDN et TanStack dans le front, `noqa` et `ignore` jamais nus. Règles `tests.md`, `api.md`, `migrations.md`.
- Branche `feat/12-sensor-and-monitoring`. Chaque commit `type(module): description` **attend l'accord de l'auteur** (skill `commit`, une approbation = un commit).
- **Aucun test n'attend vraiment, ne lance `systemctl` ni n'appelle internet** : horloges, commandes et attentes injectées, `vi.useFakeTimers()`. Les tests du vrai matériel sont marqués `hardware`.
- Les durées viennent de `BootClock.read().uptime_s` (ou de `time.monotonic` dans un seul processus), jamais de l'heure du jour.
- **Un message ne dit jamais que les alertes marchent quand elles ne marchent pas, ni l'inverse.**
- Textes en français, ceux du design mot pour mot, provisoires jusqu'au lot 12.
- Après tout changement d'une route ou d'un schéma : `just api`, et `openapi.json` avec le client généré dans le même commit.
- Une tâche est finie quand `just lint` et `just test` passent.
- **Ordre** : la tâche 1 demande le Pi et le capteur branché. Sans le Pi, les tâches 2 à 14 se font avec les valeurs ci-dessous ; la tâche 1 passe alors juste avant la tâche 15, **après un `just deploy`** (son `just prepare-pi` installerait sinon des unités que l'ancien code ne sait pas contenter), et ses mesures corrigent les constantes.
- Valeurs :

| Sujet | Valeurs |
|---|---|
| Chien de garde (unités) | `Type=notify`, `WatchdogSec=15` (détection, notifications), `WatchdogSec=30` (web), `TimeoutStartSec=300` |
| Signe de vie | `ALIVE_EVERY_S = 1.0` ; envois : `SEND_STALL_S = 60.0`, `WAIT_STEP_S = 1.0` |
| Service des notifications | `ROUND_MAX_AGE_S = 10.0`, `WRITE_CHECK_EVERY_S = 60.0` |
| Pannes | `FAILED_AFTER_S = 40.0` (30 dans la conception ; mesuré à la tâche 1 : `T` = 9,9 s au plus, donc 36,9 s, arrondi à 40), `REPEATS = 3`, `REPEAT_WINDOW_S = 600.0`, `BACK_AFTER_S = 60.0`, `STEADY_AFTER_S = 600.0`, `WEB_GRACE_S = 30.0`, `STARTUP_EXTRA_S = 60.0`, `REPAIRED_SHOWN_S = 43_200.0` |
| Envoi par le web | un tour par seconde, `min_due_age` = `FALLBACK_DELAY` (2 s, déplacé de `detection/queue_sink.py` à `notifications/utils/processing.py` : le web ne doit pas charger la détection) |
| Caméra | `PRELOAD_GRACE_S = 5.0`, `RELAUNCH_AFTER_S = 10.0`, `RELAUNCH_WAITS_S = (120.0, 600.0, 1800.0)`, `IMAGE_STEADY_S = 600.0`, `NO_VIEWER_S = 120.0` |
| Capteur | une mesure toutes les 60 s, `MEASURE_MAX_AGE_S = 120.0`, valeurs possibles −40 à 125 °C et **plus de 0** à 100 % (essai du 2026-12-28 : une ligne SDA coupée peut se lire −45 °C et 0 %, sans erreur) ; `BOARD_HOT_C = 80.0` |
| Internet | `INTERNET_LOST_TESTS = 3` |

*Amendé le 2026-12-29* : la mesure du capteur est toutes les **55 s**, et non 60 (à 60 s, une mesure ratée affichait « Capteur indisponible » un instant). Le seuil d'annonce d'une panne est bien de 40 s.

## Review Focus

1. **`just deploy` pendant une Sieste** : les trois programmes s'arrêtent et repartent, l'un après l'autre ; aucun message de panne ne part (tâche 6, `test_a_deploy_rings_nobody`).
2. **L'heure du Pi se règle pendant une panne** : « depuis 14:32 » reste juste, car il vient de la durée (tâche 6, `test_time_of_a_failure_survives_a_clock_change`).
3. **Le numéro du capteur change dans `/sys/class/hwmon`** (`hwmon2` devient `hwmon3`) : il est retrouvé par son nom, à chaque lecture (tâche 8, `test_sensor_is_found_by_name_at_each_reading`).
4. **La correction est tapée comme sur un iPhone français** : « -0,5 », « −0,5 », « 0.5 » sont acceptés, « 0,55 » est refusé avec une phrase (tâche 12, `parseOffset`).
5. **Le bouton de redémarrage est touché sur deux téléphones**, ou la panne vient de finir : un refus dit qu'il n'y a plus rien à réparer, sans deuxième redémarrage (tâche 10, `test_refused_once_nothing_is_failing`).

---

### Task 1: Branchement du capteur et essais à la main sur le Pi (avec l'auteur)

**Files:**
- Create: `docs/runbooks/brancher-le-capteur.md`
- Modify: `system/prepare-pi.sh` (`BOOT_LINES`), `docs/plans/resultats-tests-prealables.md` (section « Lot 10 »)

- [ ] **Step 1: Écrire le guide** (skill `write-doc`, format des runbooks) : Pi éteint **et débranché** ; un schéma des broches ; le tableau ci-dessous ; une comparaison avec les fils déjà en place (micro : 1, 6, 12, 35, 38, 39 ; filtre : 11 ; bouton : 13, 14), **avant** de brancher ; une vérification avant de rallumer (rien sur les broches 2 et 4, chaque fil relu une fois) ; la lecture de contrôle ; quoi faire si elle échoue.

| Capteur | Broche du Pi | Déjà pris à côté |
|---|---|---|
| VIN | 17 (3,3 V) | la broche 1 (3,3 V) sert au micro |
| GND | 9 | la broche 6 sert au micro |
| SDA | 3 (GPIO 2) | — |
| SCL | 5 (GPIO 3) | — |

- [ ] **Step 2: Ajouter à `BOOT_LINES`** `dtparam=i2c_arm=on` puis `dtoverlay=i2c-sensor,sht3x`, lancer `just prepare-pi`, **prévenir l'auteur**, éteindre, brancher, rallumer. Expected : le micro marche toujours (`arecord -l`), et `cat /sys/class/hwmon/hwmon*/name` contient `sht3x`.
- [ ] **Step 3: Répondre aux questions**, dans cet ordre, et noter chaque réponse :

| # | Question | Essai | Si non |
|---|---|---|---|
| 1 | Le capteur donne-t-il des valeurs plausibles ? | `temp1_input` et `humidity1_input` (millièmes), à côté d'un thermomètre | Adresse 0x45 (`i2c-sensor,sht3x,addr=0x45`) ; sinon retour vers l'auteur |
| 2 | Débranché puis rebranché à chaud (fil VIN seul), la lecture rend-elle une erreur, puis revient-elle ? | Lire en boucle | Documenter qu'il faut redémarrer |
| 3 | La puce : `/sys/class/thermal/thermal_zone0/temp` se lit-il sans `sudo`, et suit-il `vcgencmd measure_temp` ? | Les deux, trois fois | Chercher la zone dont le `type` est `cpu-thermal` |
| 4 | Combien de temps `T` met chaque programme entre son lancement et sa première boucle, Pi froid ? | Redémarrer trois fois, lire `journalctl -o short-monotonic` | — |
| 5 | Un `rpicam-vid` suspendu (`kill -STOP`), live ouvert, est-il remplacé par `POST /api/exit` ? Et par `systemctl restart --no-block go2rtc` ? | Live sur l'iPhone, dix fois | `systemctl` seul |
| 6 | L'utilisateur de Marmotte peut-il redémarrer le Pi par polkit, une session SSH ouverte ? | La règle de la tâche 10 posée à la main, puis `sudo systemd-run --uid=$USER --pipe --wait systemctl reboot` | **Arrêt** : retour vers l'auteur |
| 7 | `/run/systemd/timesync/synchronized` manque-t-il avant la synchronisation, et apparaît-il après ? | Démarrer sans internet, puis brancher le câble | `timedatectl show -p NTPSynchronized --value` |

- [ ] **Step 4: Corriger les constantes.** Une détection bloquée revient `17 + T` secondes après être devenue vieille (15 s de chien de garde, 5 s de `RestartSec`, moins les 3 s du fichier). `FAILED_AFTER_S` = le plus grand de 30 et de `27 + T`, arrondi au-dessus à 5 s près ; **au-delà de 45, retour vers l'auteur**. Reporter la valeur dans le tableau ci-dessus.
- [ ] **Step 5: Commit** : `docs(docs): record the sensor and monitoring trials of lot 10` (avec `prepare-pi.sh`).

---

### Task 2: Le signe de vie de la détection et du web

**Files:**
- Create: `backend/marmotte/common/service_notify.py`, `backend/marmotte/common/tests/test_service_notify.py`
- Modify: `backend/marmotte/detection/__main__.py`, `backend/marmotte/status/utils/loop_task.py`, `system/marmotte/marmotte-detection.service`, `system/marmotte/marmotte-web.service`, `system/prepare-pi.sh`, `justfile`
- Test: `base/tests/test_systemd_units.py`, `status/tests/test_loop_task.py`, `detection/tests/`

**Interfaces:**
- Produces : `ServiceNotifier(address: str | None = None, monotonic: Callable[[], float] = time.monotonic)`, `ServiceNotifier.from_environment() -> Self` (lit `NOTIFY_SOCKET`), `ready() -> None` (`READY=1`), `alive() -> None` (`WATCHDOG=1`, au plus un par `ALIVE_EVERY_S`). Sans adresse, rien n'est envoyé. Une adresse qui commence par `@` est un socket abstrait (`\0` à la place). Une erreur du socket est journalisée une fois par minute (`LogLimiter`), jamais levée.
- `run_web_loop(…, notifier: ServiceNotifier | None = None)`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `TestServiceNotifier` (vrai socket `AF_UNIX` dans un dossier court de `/tmp` : un Mac limite le chemin à 104 caractères) : `test_ready_then_alive_reach_the_socket`, `test_alive_is_sent_once_a_second` (0,9 s : un seul ; 1,0 s : deux), `test_nothing_without_a_socket`, `test_a_missing_socket_never_raises`.
  - Boucle du web : `test_ready_after_the_first_round`, `test_ready_after_a_first_round_that_fails`, `test_alive_after_a_failed_round`, `test_alive_without_the_lock`.
  - Détection : `test_each_hop_is_a_sign_of_life`, `test_ready_once_the_model_is_loaded` (`ready()` est appelé juste avant `run(…)`, source ouverte).
  - `TestUnits`, sur les deux unités : `Type=notify`, `WatchdogSec=15` ou `30`, `TimeoutStartSec=300`, `Environment=PYTHONFAULTHANDLER=1` (un programme tué par le chien de garde écrit alors où il était bloqué).
- [ ] **Step 2: Lancer** `cd backend && uv run pytest marmotte/common marmotte/base marmotte/status/tests/test_loop_task.py marmotte/detection`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** Le signe de vie du web part à chaque tour de `run_web_loop`, réussi ou non, verrou tenu ou non ; jamais d'un fil à part. `ready()` part à la fin du **premier tour, réussi ou non, verrou tenu ou non** : une base qui refuse d'écrire au démarrage ne doit pas faire tuer le web toutes les 5 min.
- [ ] **Step 4: Adapter les scripts.** Avec `Type=notify`, `systemctl start` attend que le programme soit prêt.
  - `prepare-pi.sh` : `enable`, puis `start --no-block` ; `restart --no-block`.
  - `justfile` (`deploy`) : `start --no-block`, puis attendre que chaque service soit `active`, 90 s au plus, puis les 10 s et le contrôle de `NRestarts` actuels.
- [ ] **Step 5: Vérifier** : `just lint`, `just test`, `just --dry-run deploy`.
- [ ] **Step 6: Commit** : `feat(system): restart a service that no longer gives a sign of life`

---

### Task 3: Le service des notifications : signe de vie et dernier tour réussi

**Files:**
- Create: `common/round_status.py`, `common/tests/test_round_status.py`, `notifications/models/write_check.py`, migration `notifications/0005`
- Modify: `notifications/service.py`, `notifications/__main__.py`, `notifications/utils/processing.py`, `system/marmotte/marmotte-notifications.service`
- Test: `notifications/tests/test_service.py`, `test_processing.py`, `tests_models/test_write_check.py`, `base/tests/test_systemd_units.py`

**Interfaces:**
- Consumes : `ServiceNotifier` (tâche 2).
- Produces :
  - `round_status.py` : `ROUND_STATUS_FILE_NAME = "notifications.json"`, `RoundStatus(boot_id: str, uptime_s: float)` gelée, `write_round_status(path: Path, boot: BootReading) -> None`, `read_round_status(path: Path) -> RoundStatus | None` (jamais d'erreur), `is_round_recent(status: RoundStatus | None, boot: BootReading) -> bool` (même démarrage, `ROUND_MAX_AGE_S` au plus). Même forme que `common/live_status.py`.
  - `process_due(…, on_wait: Callable[[], None] | None = None)`, qui passe par `wait_for_sends(futures, on_wait, *, monotonic=time.monotonic, wait=concurrent.futures.wait) -> None` : `on_wait` est appelé toutes les `WAIT_STEP_S` tant qu'un envoi s'est terminé (ou que l'attente a commencé) il y a moins de `SEND_STALL_S`.
  - `WriteCheck` : une seule ligne, `written_at` ; `WriteCheck.touch(now: datetime) -> None`.
  - `NotificationService(…, on_alive: Callable[[], None] | None = None, on_success: Callable[[], None] | None = None, monotonic: Callable[[], float] = time.monotonic)`.

Règles d'un tour : les envois d'abord, puis `WriteCheck.touch` si la dernière écriture réussie a `WRITE_CHECK_EVERY_S` ou plus (ou au premier tour), puis `on_success`. Un `touch` qui échoue empêche `on_success`, se refait au tour suivant, et s'écrit au journal **une fois par minute** (`LogLimiter`) : un tour toutes les 250 ms remplirait le journal. `on_alive` à chaque tour, réussi ou non ; `on_wait` appelle les deux.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `test_idle_round_on_a_read_only_base_is_not_a_success` : file vide, `WriteCheck.touch` qui lève `OperationalError` : `on_alive` appelé, `on_success` jamais, à plusieurs tours de suite, une seule ligne de journal.
  - `test_the_base_is_written_once_a_minute`, `test_alerts_leave_before_the_write_check`.
  - `test_waiting_for_sends_is_a_sign_of_life` : un envoi toutes les 50 s, 200 s en tout, `on_wait` à chaque seconde. `test_a_send_that_never_ends_is_not` : plus d'appel après 60 s.
  - `test_round_status_of_another_boot_is_old` ; fichier absent, abîmé, de 10,0 s (récent) et de 10,1 s (vieux).
  - `TestUnits` passe aux trois unités.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/notifications marmotte/common marmotte/base`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, migration comprise. `__main__` branche `ServiceNotifier.from_environment()` et le fichier de `settings.RUN_DIR` ; `ready()` à la fin du premier tour, **réussi ou non** (`test_ready_after_a_first_round_that_fails`). Le service lit désormais l'horloge du démarrage : dans `notifications/tests/test_service.py`, `test_stops_cleanly_on_sigterm`, qui le lance pour de vrai, reçoit `MARMOTTE_SIMULATION=true` et un `MARMOTTE_RUN_DIR` sous `tmp_path` ; les deux tests dont `main([])` va jusqu'au service mettent `settings.SIMULATION = True`. L'horloge se crée **après** `ensure_migrations_applied()`, pour que les deux tests d'une base à migrer restent inchangés. Sans cela, ils échouent sur un Mac, et le premier écrirait dans le vrai dossier d'exécution du Pi.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(notifications): tell when the last round succeeded`

---

### Task 4: Les nouveaux textes, et les textes sans heure

**Files:**
- Create: `common/clock_sync.py`, `common/tests/test_clock_sync.py`, migration `notifications/0006`
- Modify: `common/enums.py`, `common/simulation.py`, `base/management/commands/simulate.py`, `notifications/utils/texts.py`, `notifications/utils/queue.py`, `detection/last_resort.py`, `marmotte/conftest.py`
- Test: `notifications/tests/test_texts.py`, `test_queue.py`, `detection/tests/test_last_resort.py`, `base/tests/` (commande `simulate`)

**Interfaces:**
- Produces :
  - `clock_synced() -> bool` : en simulation, `SimulationState.clock_synced` (nouveau, `True`) ; sinon `/run/systemd/timesync/synchronized` existe, ou le dossier `timesync` n'existe pas (une machine qui se règle autrement). Commande `simulate clock synced|unsynced`.
  - `notification_content(…, time_known: bool = True)` ; `enqueue` et `LastResort.send` lui donnent `clock_synced()`.
  - `NotificationKind` : `DETECTION_FAILED`, `DETECTION_UNSTABLE`, `DETECTION_RESTORED`, `DETECTION_RESTORED_SILENT`, `SENDING_FAILED`, `SENDING_FAILED_NO_ALERTS`, `SENDING_RESTORED`, `SENDING_RESTORED_ONLY`, `CAMERA_FAILED`, `CAMERA_UNSTABLE`, `CAMERA_RESTORED` (valeurs : le nom en minuscules).
- `conftest.py` : une fixture `autouse` tient l'heure pour réglée, sinon les textes dépendraient de la machine.

Titres, textes et priorités des onze messages : tableau « Textes » du design. `SENDING_FAILED` : « Les alertes de pleur passent par le secours » ; `SENDING_FAILED_NO_ALERTS` : « Les alertes ne partent plus » ; `SENDING_RESTORED` : « Tout fonctionne à nouveau » ; `SENDING_RESTORED_ONLY` : « Les notifications partent à nouveau ». Sans heure :

| Message | Texte sans heure |
|---|---|
| Alertes (cinq sons) | « L'heure du babyphone n'est pas encore réglée » |
| Sieste lancée | « Alertes actives à la fin du compte à rebours » |
| Babyphone redémarré (Sieste) | « Sieste reprise, alertes actives à la fin du compte à rebours » |
| Surveillance silencieuse | « Alertes coupées » |
| Sieste terminée | « Plus d'alertes » |
| Surveillance terminée | « Le babyphone n'est plus en service » |
| Micro en panne, Détection en panne | « Les alertes ne fonctionnent plus » |
| Caméra en panne | « Plus d'image » |
| Notification de test | « Envoyée par le babyphone » |

- [ ] **Step 1: Écrire les tests qui échouent** : `test_no_text_holds_a_time_when_it_is_not_known`, paramétré sur **tous** les `NotificationKind` (aucun `\d\d:\d\d` dans le titre ni le texte, texte jamais vide) ; `test_texts_without_time` (le tableau) ; les onze messages avec heure, priorité comprise ; `test_last_resort_without_time` ; `test_enqueue_without_time` ; les trois cas de `clock_synced`.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/notifications marmotte/common marmotte/detection marmotte/base`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, migration comprise.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(notifications): never write a time the babyphone is not sure of`

---

### Task 5: Les règles des pannes, sans matériel

**Files:**
- Create: `status/utils/failures.py`, `status/tests/test_failures.py`
- Modify: `common/enums.py`

**Interfaces:**
- Produces :
  - `common/enums.py` : `WatchedPart` (`detection`, `sending`, `camera`, `mic`), `FailureNotice` (`none`, `failed`, `unstable`).
  - `FailureMemory(failures: tuple[float, ...] = (), failed_since_s: float | None = None, working_since_s: float | None = None)`, gelée : `failures` garde le début des pannes comptées ; quand une panne commence, celles qui ont commencé `REPEAT_WINDOW_S` ou plus avant elle en sortent (jamais entre deux pannes). `failed_since_s` repasse à `None` dès le premier tour où la partie marche, et `working_since_s` part de là.
  - `observe(memory: FailureMemory, failed: bool, now_s: float, *, counts: bool) -> FailureMemory` : une panne qui commence n'entre dans `failures` que si `counts`.
  - `warning(memory: FailureMemory, now_s: float) -> FailureNotice` : `failed` après `FAILED_AFTER_S` de panne continue ; sinon `unstable` avec `REPEATS` pannes commencées depuis moins de `REPEAT_WINDOW_S`, même entre deux pannes ; sinon `none`.
  - `next_notice(memory: FailureMemory, notice: FailureNotice, now_s: float, *, escalates: bool) -> FailureNotice | None` : ce qu'il faut annoncer, `None` pour rien, `none` pour « rétabli ». `notice` est ce qui a déjà été annoncé.

Règles de `next_notice`, la première qui s'applique :

| # | Condition | Rend |
|---|---|---|
| 1 | en panne depuis `FAILED_AFTER_S`, `notice` = `none` | `failed` |
| 2 | en panne depuis `FAILED_AFTER_S`, `notice` = `unstable`, `escalates` | `failed` |
| 3 | en panne, `REPEATS` pannes commencées depuis moins de `REPEAT_WINDOW_S`, `notice` = `none` | `unstable` |
| 4 | marche depuis `BACK_AFTER_S`, `notice` = `failed`, une panne au plus dans `failures` | `none` |
| 5 | marche depuis `STEADY_AFTER_S`, `notice` différent de `none` | `none` |
| 6 | sinon | `None` |

- [ ] **Step 1: Écrire les tests qui échouent.** `TestTimelines` joue des suites `(début, durée)` seconde par seconde et compare la liste `(seconde, annonce)`. La classe fixe `FAILED_AFTER_S` à 30 s (`monkeypatch`) : le tableau reste juste si la tâche 1 change la constante.

| Suite | Annonces attendues |
|---|---|
| une panne de 29 s | aucune |
| une panne de 45 s | 30 `failed` ; 105 `none` |
| 66 s toutes les 180 s, dix fois (caméra) | 30 `failed` ; 126 `none` ; 210 `failed` ; 2286 `none` |
| 12 s à 0, 240 et 480, puis arrêt à 612 pour de bon (détection) | 480 `unstable` ; 642 `failed` |
| la même suite, `escalates=False` | 480 `unstable` |
| 12 s à 0 et 240 | aucune |
| trois pannes de 12 s, la troisième 601 s après la première | aucune |
| 40 s toutes les 110 s, onze fois | 30 `failed` ; 100 `none` ; 140 `failed` ; 1740 `none` |

  Et : `test_uncounted_failures_do_not_repeat`, `test_warning_lasts_between_two_failures`, `test_announced_before_a_restart_of_the_web` (mémoire vide, `notice` = `failed`, marche : `none` après 60 s ; `unstable` : après 600 s).
- [ ] **Step 2: Lancer** `uv run pytest marmotte/status/tests/test_failures.py`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** Ni Django, ni horloge, ni journal dans ce fichier.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(status): decide when a failure is worth a notification`

---

### Task 6: Le web suit les pannes, prévient, et vide la file

**Files:**
- Create: `status/utils/failure_watch.py`, `status/utils/failure_notices.py`, `status/utils/queue_rescue.py`, leurs tests, migrations `modes/0003` et `notifications/0007`
- Modify: `modes/models/mode_state.py`, `modes/utils/actions.py` (`start_boot`, `_mark_boot_started`), `notifications/models/delivery.py` (`Claimant.WEB = "web"`), `notifications/utils/processing.py`, `detection/queue_sink.py`, `status/runtime.py`, `status/utils/web_loop.py`, `status/utils/loop_task.py`, `status/utils/mic_incidents.py`
- Test: `modes/tests/test_start_boot.py`, `status/tests/test_web_loop.py`, `test_mic_incidents.py`

**Interfaces:**
- Consumes : tâches 3, 4 et 5.
- Produces :
  - `ModeState.detection_notice`, `sending_notice`, `camera_notice` : `CharField(max_length=10)`, choix de `FailureNotice`, `none` par défaut ; remis à `none` par `_mark_boot_started`.
  - `FailureWatch` (en mémoire, `WebRuntime.failures`) : `observe(boot: BootReading, *, boot_done: bool, maintenance: bool, detection: bool, sending: bool, camera: CameraStatus, mic: MicStatus) -> None` (`boot_done` : `row.boot_id == boot.boot_id` ; `detection` et `sending` : marche), `status(part: WatchedPart) -> ComponentStatus`, `warning(part: WatchedPart) -> FailureNotice`, `memory(part: WatchedPart) -> FailureMemory`, `last_repaired(uptime_s: float) -> tuple[WatchedPart, float] | None` (partie et âge ; jamais le micro ; seulement une panne **commencée** pendant que `counts` était vrai, sinon chaque allumage s'afficherait comme une réparation ; `REPAIRED_SHOWN_S` au plus).
  - `tell_failures(watch: FailureWatch, row: ModeState, mode: Mode, mic: MicStatus, boot: BootReading, now: datetime) -> None`.
  - `QueueRescue(is_needed: Callable[[], bool], make_sender: Callable[[], PushSender], clock: Clock = timezone.now)` : un `Watcher`, `name = "queue rescue"`, `every_s = 1.0`.
  - `start_boot(boot, mic, *, detection_failed_at: datetime | None = None, now=None)` : `None` quand la détection marche, sinon l'heure du début de sa panne.

Règles :

- **Ordre d'un tour** : lire (dont le fichier du service des notifications), calculer le mode, `failures.observe(…)`, **puis seulement** la première écriture en base (`start_boot`, test du micro, micro, pannes, caméra acceptée, filtre).
- `starting` (`FailureWatch.starting`) veut dire : moins de `STARTUP_MAX_S` depuis l'allumage, **et** (`boot_done` faux **ou** la détection pas encore vue en marche pendant ce démarrage). Une Surveillance lancée pendant l'allumage rend `boot_done` vrai alors que la détection charge encore. Jamais d'après le mode : en Surveillance il vaut `silent` dès l'allumage, et sans Sieste il resterait `starting` pour toujours si `start_boot` ne peut pas écrire.
- `counts` est vrai hors de `starting` et de la maintenance, et `WEB_GRACE_S` après la première observation du web pour ce démarrage ; tant qu'il est faux, `warning` rend `none`. Un nouveau `boot_id` efface la mémoire. Pour `warning(MIC)`, donc pour le bouton, le micro est en panne quand il est `silent`, jamais pour un test raté ; pour les messages ci-dessous, c'est `is_mic_failure`, **test raté compris**.
- `status` : `unknown` pour la détection et l'envoi absents pendant `starting`.
- `tell_failures` : rien avant `start_boot`, ni pendant `starting`, ni pendant la maintenance. Ordre : détection, envoi, caméra. Une annonce demande un service lancé, relu dans la transaction comme dans `MicIncidentTracker._notify` ; un « rétabli » part même hors service. `escalates` pour la détection seulement.
- **Heure d'une panne** : `now` moins sa durée, dans `start_boot` aussi.
- **Caméra acceptée** : pas annoncée.
- **Détection rétablie** : si le micro est en panne **et** déjà annoncé, `detection_notice` repasse à `none` sans message ; s'il est en panne sans être annoncé, on attend. Texte de la Sieste en `countdown` et `sieste`, sinon l'autre.
- **Micro** (`MicIncidentTracker.step` reçoit aussi `detection_running: bool`) : « Micro en panne » attend que la détection marche ; « Micro rétabli » attend que la détection marche **et** que `detection_notice` soit `none`.
- **Envoi en panne** : `SENDING_FAILED_NO_ALERTS` si la détection ou le micro est en panne à ce moment et déjà annoncé. Même message pour « instable ».
- **Envoi rétabli** : `SENDING_RESTORED` si la détection, le micro et la caméra marchent et que ni `detection_notice` ni `camera_notice` n'est ouvert, sinon `SENDING_RESTORED_ONLY`.
- **`start_boot`** : avec `detection_failed_at`, `DETECTION_FAILED` (à cette heure) remplace `MIC_FAILED`, micro au test raté compris, et `detection_notice` passe à `failed`.
- **Fin du démarrage** : aujourd'hui, `run_once` appelle `start_boot` dès `STARTUP_MAX_S`, quoi qu'il arrive. Désormais, passé `STARTUP_MAX_S`, il attend **le premier** de ces trois moments, pour qu'un web relancé vers la 2ᵉ minute n'annonce pas une détection qui revient :
  1. la détection est en panne depuis `FAILED_AFTER_S` (`memory(DETECTION).failed_since_s`, jamais `counts`, faux en maintenance) ;
  2. la détection marche **et** le micro n'est plus `unknown` (il l'est toujours pendant ses 2 premières secondes d'écoute) ;
  3. `STARTUP_EXTRA_S` après le plus tardif de `STARTUP_MAX_S` et de la première observation du web : le démarrage finit toujours. `detection_failed_at` est donné si la détection est arrêtée à cet instant ; sinon le micro, encore inconnu, donne « Micro en panne », comme aujourd'hui.
- **`QueueRescue.tick`** : si `status(SENDING)` est `failed`, `expire_overdue` puis `process_due(sender, Claimant.WEB, clock, min_due_age=FALLBACK_DELAY)`, dans un fil à part (`sync_to_async(…, thread_sensitive=False)`), avec quatre fils d'envoi. L'expéditeur est créé au premier besoin.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `test_a_deploy_rings_nobody` : Sieste, tout s'arrête, le web revient, la détection 20 s après, les notifications 5 s après : file vide.
  - `test_time_of_a_failure_survives_a_clock_change` : l'horloge du jour avance de 3 h pendant la panne ; l'heure du message est la nouvelle heure moins `FAILED_AFTER_S`.
  - `test_failures_are_followed_when_the_base_refuses_writes` : `start_boot` lève `OperationalError` à chaque tour ; `warning(SENDING)` devient `failed`, et `current_state` répond ; **sans service lancé** (120 s après l'allumage) et en Sieste.
  - `test_cold_start_in_surveillance_is_not_a_failure` : la détection arrive 60 s après l'allumage ; `unknown`, aucun avertissement, `last_repaired` vide. `test_surveillance_launched_during_the_start_is_not_a_failure` : web à 20 s, lancement à 45 s, détection à 60 s ; aucun message.
  - `test_a_deploy_during_the_start_rings_nobody` : Sieste gardée, web revenu 110 s après l'allumage, détection à 130 s ; « Babyphone redémarré » seul. `test_a_web_back_hours_later_rings_nobody` : démarrage jamais fait, web revenu à 3 h, détection 20 s après ; « Babyphone redémarré » seul. Dans les deux, le premier tour où la détection marche a `listening_s=0.0` (le micro est `unknown`), les suivants 2 s et plus. `test_the_start_always_ends` : une détection qui s'arrête toutes les 20 s avant 2 s d'écoute, web revenu à 200 s, démarrage fini à 260 s. `test_two_minutes_without_detection` (existant) reçoit un premier tour à 20 s.
  - `test_failure_before_the_launch_is_told_at_the_launch` (Surveillance), `test_nothing_out_of_service`, `test_nothing_in_maintenance`, `test_restart_of_the_web_tells_nothing_twice`, `test_service_ended_meanwhile`.
  - `test_detection_back_with_a_silent_mic` : « Micro en panne » seul ; `test_detection_back_with_a_failed_noise_test` : en Sieste, « Micro en panne » seul ; hors service, rien avant un test réussi, puis « Détection rétablie ». `test_mic_back_while_the_detection_is_unstable` : « Micro rétabli » attend la fin de l'incident de la détection.
  - `test_sending_failed_text`, paramétré : seule ; détection annoncée ; détection en panne non annoncée ; détection annoncée mais revenue.
  - `test_accepted_camera_is_not_told`.
  - `start_boot`, en Sieste et en Surveillance : sans détection ; micro muet ; sans détection et avec un test raté (« Détection en panne » **seul**, au tour suivant aussi).
  - `QueueRescue` : `test_sends_everything_that_waits` (un message d'information compris), `test_leaves_what_waits_for_less_than_two_seconds`, `test_nothing_while_the_service_works`, `test_no_double_when_the_service_comes_back` (les deux expéditeurs réclament la même livraison : un seul envoi).
- [ ] **Step 2: Lancer** `uv run pytest marmotte/status marmotte/modes marmotte/notifications`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, migrations comprises. `QueueRescue` rejoint la liste de `start_web_loop`.
- [ ] **Step 4: Essayer sur le PC** (simulation, `simulate reboot`, attendre la fin du démarrage) : en Surveillance, sans lancer la détection ni les notifications ; dans la table `Notification`, « Détection en panne », puis « Envoi des notifications en panne » avec « Les alertes ne partent plus », envoyés par `web`.
- [ ] **Step 5: Vérifier** : `just lint`, `just test`.
- [ ] **Step 6: Commit** : `feat(status): tell the parents about a failure that lasts or repeats`

---

### Task 7: La caméra relancée quand quelqu'un regarde

**Files:**
- Create: `live/utils/camera_repair.py`, `live/tests/test_camera_repair.py`, `status/utils/systemctl.py`, `status/tests/test_systemctl.py`
- Modify: `live/utils/camera_watch.py`, `status/utils/probes.py`, `status/tests/fakes.py`, `status/runtime.py`, `system/polkit/50-marmotte.rules`
- Test: `live/tests/test_camera_watch.py`, `base/tests/test_systemd_units.py`

**Interfaces:**
- Produces :
  - `RelaunchPlan().due(now: float, *, failed: bool, viewers: int | None) -> bool` : `None` quand go2rtc ne répond pas ; un `True` compte comme une relance faite.
  - `make_relaunch(api: Go2rtcApi, restart_service: Callable[[], Awaitable[None]], *, simulation: bool) -> Callable[[bool], Awaitable[None]]` : argument vrai si go2rtc répond (`api.restart()`, puis `restart_service()` s'il refuse ou n'y arrive pas) ; faux : `restart_service()`. En simulation, une ligne de journal.
  - `systemctl(run: RunCommand, *args: str) -> None` (coroutine), 10 s au plus, lève `SystemctlFailed` dans tous les cas d'échec (programme absent, délai, code d'erreur) ; la relance est `systemctl restart --no-block go2rtc.service`.
  - `CameraWatcher(…, relaunch: Callable[[bool], Awaitable[None]] | None = None)` ; `CameraWatcher.last_image_age_s() -> float | None`, aussi dans `CameraProbe` : l'âge de la dernière image quand la caméra est `failed`, `None` sinon ou si aucune image n'est jamais venue.

**D'abord, un défaut trouvé pendant la tâche 1** (preuves et cause : `resultats-tests-prealables.md`, « Lot 10 ») : go2rtc met lui-même son préchargement une seconde après son démarrage ; le web, qui le voit absent, le demande aussi, et la seconde demande arrête la caméra lancée par la première. Il ne reste que le son, 30 à 60 s. Une relance ferait donc plus de mal que de bien. Règles du préchargement, caméra permanente :

- **Absent** : redemandé (`PUT`) après `PRELOAD_GRACE_S` d'absence sans interruption. **Tout de suite**, comme aujourd'hui, au tour où le réglage passe de « à la demande » à « permanente » ; ni le premier tour du web, ni celui qui suit `forget()`, ne sont un tel passage.
- **Présent, caméra en panne** depuis `PRELOAD_RETRY_S` : remis (`DELETE` puis `PUT`), comme aujourd'hui, mais seulement si le préchargement est présent depuis `PRELOAD_GRACE_S` sans interruption. Sinon, une panne ancienne le remettrait juste après une relance, et arrêterait la caméra qui revient.
- Un tour où go2rtc ne répond pas remet les deux comptes à zéro. Un `PUT` refusé ou sans réponse se refait après `PRELOAD_GRACE_S`, pas au tour suivant.
- À la demande : rien ne change.

Règles de `RelaunchPlan` : la panne se compte depuis que `failed` est vrai **avec** un spectateur (ou go2rtc muet). Due après `RELAUNCH_AFTER_S`, puis quand l'attente du rang est passée **depuis la relance précédente** (`RELAUNCH_WAITS_S`, la dernière se répète). Le rang repart à zéro après `IMAGE_STEADY_S` sans panne, ou `NO_VIEWER_S` à zéro spectateur ; `None` ne remet rien à zéro.

- [ ] **Step 1: Le préchargement, tests puis code** (`test_camera_watch.py`) : `test_leaves_the_start_of_go2rtc_alone` (absent 1 s, sans réponse 3 s, puis présent : aucun `PUT`), `test_puts_a_preload_missing_for_five_seconds`, `test_switch_to_permanent_puts_it_at_once`, `test_first_round_is_not_a_switch`, `test_old_failure_leaves_a_relaunched_camera_alone` (caméra en panne depuis des minutes, go2rtc relancé, préchargement de retour : aucun `DELETE` ni `PUT` pendant 5 s). S'adaptent : `test_puts_preload_when_permanent_and_missing`, `test_preload_error_is_logged_once_and_the_round_goes_on`, `test_logs_the_preload_changes`. Expected : FAIL, puis PASS ; `just lint`, `just test`.
- [ ] **Step 2: Commit** : `fix(live): leave the camera alone while go2rtc starts it`
- [ ] **Step 3: La relance, écrire les tests qui échouent**
  - `test_unplugged_camera_for_an_hour` : live ouvert, chaque relance coupe les spectateurs 5 s : relances à 10, 130, 730 et 2530 s, pas une de plus.
  - `test_nobody_watches` (aucune), `test_a_parent_arrives_on_a_failed_camera` (10 s après son arrivée), `test_image_back_for_three_minutes_keeps_the_rank`, `test_steady_image_forgets`, `test_nobody_for_two_minutes_forgets`, `test_silent_go2rtc_on_demand`.
  - `make_relaunch` : go2rtc qui refuse, qui dépasse le délai, simulation.
  - `CameraWatcher` : une erreur de la relance est journalisée et le tour continue ; le préchargement sans spectateur ne change pas ; l'âge de l'image.
  - Polkit : `go2rtc.service` avec le seul verbe `restart` ; les trois unités de Marmotte inchangées.
- [ ] **Step 4: Lancer** `uv run pytest marmotte/live marmotte/status marmotte/base`. Expected : FAIL.
- [ ] **Step 5: Implémenter.**
- [ ] **Step 6: Vérifier** : `just lint`, `just test`.
- [ ] **Step 7: Commit** : `feat(live): restart go2rtc when a watched camera stays frozen`

---

### Task 8: Le capteur et la température du babyphone

**Files:**
- Create: module `marmotte/climate/` : `apps.py`, `utils/{sensor,simulated,levels,watcher}.py`, `tests/`
- Modify: `settings/django/apps.py`, `common/enums.py`, `common/simulation.py`, `simulate.py`, `status/runtime.py`, `status/utils/loop_task.py`

**Interfaces:**
- Produces :
  - `common/enums.py` : `ClimateLevel` (`green`, `yellow`, `orange`).
  - `RoomReading(temperature_c: float, humidity: float)`, gelée. `ClimateSensor` (protocole) : `room() -> RoomReading | None`, `board_c() -> float | None` ; jamais d'erreur.
  - `HwmonSensor(hwmon_dir: Path = Path("/sys/class/hwmon"), board_file: Path = Path("/sys/class/thermal/thermal_zone0/temp"))` ; `SimulatedSensor(run_dir: Path)`.
  - `temperature_level(value_c: float) -> ClimateLevel`, `humidity_level(value: int) -> ClimateLevel`, `BOARD_HOT_C`.
  - `ClimateWatcher(sensor: ClimateSensor, boot_clock: BootClock)` : un `Watcher`, `name = "climate watcher"`, `every_s = 60.0` ; `room() -> tuple[RoomReading, float] | None` (mesure et âge), `board_c() -> float | None` ; rien au-delà de `MEASURE_MAX_AGE_S`. `WebRuntime.climate: ClimateWatcher | None = None`.
  - Simulation : `room_temperature_c: float | None = 19.4`, `room_humidity: float | None = 48.0`, `board_temperature_c: float = 52.0` ; `simulate climate <°C> <%>`, `simulate climate none`, `simulate board <°C>`.

- [ ] **Step 1: Écrire les tests qui échouent**
  - `HwmonSensor` sur un faux dossier : `test_reads_thousandths` (19412 et 48230), `test_sensor_is_found_by_name_at_each_reading` (il passe de `hwmon2` à `hwmon3`, avec un `cpu_thermal` à côté), `test_no_sensor`, `test_read_error` (`OSError`), `test_silent_sensor` (−45000 et 0, puis chacune seule avec l'autre plausible : la mesure entière est refusée), `test_impossible_values` (−40,1, 125,1, −1 %, 101 %, texte), `test_board_without_room_sensor`.
  - Niveaux, valeurs arrondies : température 15,9 orange, 16,0 jaune, 17,9 jaune, 18,0 vert, 20,0 vert, 20,1 jaune, 22,0 jaune, 22,1 orange ; humidité 29 orange, 30 jaune, 39 jaune, 40 vert, 60 vert, 61 jaune, 70 jaune, 71 orange.
  - Watcher : une mesure ratée garde la précédente jusqu'à 120 s ; un nouveau démarrage oublie tout.
  - `hardware` : `test_real_sensor` lit une valeur entre 0 et 50 °C.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/climate`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** La lecture se fait dans un fil (`thread_sensitive=False`) : le pilote attend la mesure.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(climate): measure the room and the board every minute`

---

### Task 9: Le babyphone sans internet

**Files:**
- Modify: `network/constants.py`, `network/utils/watcher.py`, `network/utils/simulated.py`, `common/simulation.py`, `simulate.py`
- Test: `network/tests/` (watcher, simulation)

**Interfaces:**
- Produces : `NetworkStatus.internet_lost: bool = False` ; `SimulationState.wifi_internet: bool = True`, `simulate wifi-internet on|off`.

Règles : sans câble, Wi-Fi rejoint et aucune opération en cours, `_test_due` teste `WIFI_INTERFACE` toutes les `INTERNET_POLL_S`, **sans** `prefer_wifi`. `internet_lost` devient vrai au `INTERNET_LOST_TESTS`-ième test raté de suite de la liaison utilisée (`status().link`), et faux au premier réussi, à un changement de liaison ou de réseau, et quand la liaison est `setup` ou `none`.

Quand un câble apparaît, le résultat du test en Wi-Fi seul est oublié (`_wifi_online`, `_wifi_tested_at`) : sinon, avec un câble sans internet, la route ne passerait par le Wi-Fi qu'au test suivant, et les alertes attendraient jusqu'à 30 s.

- [ ] **Step 1: Écrire les tests qui échouent** : `test_wifi_alone_is_tested_without_touching_the_routes` (le faux contrôle ne reçoit aucun `prefer_wifi`), `test_lost_after_three_failures`, `test_back_at_the_first_success`, `test_cable_offline_with_a_good_wifi_is_not_lost`, `test_nothing_said_without_a_server`, `test_wifi_without_internet_does_not_open_the_setup_wifi`, `test_dead_cable_moves_the_route_to_the_wifi_at_once`.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/network`. Expected : FAIL.
- [ ] **Step 3: Implémenter.** Corriger la docstring de `_wifi_online` et celles que la règle rend fausses.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(network): notice a Wi-Fi without internet`

---

### Task 10: Redémarrer le babyphone

**Files:**
- Create: `status/utils/reboot.py`, `status/views/reboot.py`, leurs tests
- Test: `base/tests/test_systemd_units.py` (il compte aujourd'hui deux règles polkit)
- Modify: `common/enums.py`, `base/utils/errors.py`, `status/api_urls.py`, `status/views/__init__.py`, `status/runtime.py`, `system/polkit/50-marmotte.rules`, `frontend/src/api/refusals.ts`, `frontend/openapi.json`, `frontend/src/api/generated/`

**Interfaces:**
- Consumes : `FailureWatch` (tâche 6), `systemctl` (tâche 7).
- Produces :
  - `RefusalCode.REBOOT_NOT_NEEDED` (409, « Le babyphone n'a plus rien à réparer. »), `REBOOT_UNAVAILABLE` (503, « Le babyphone n'a pas pu redémarrer. Débranche-le, puis rebranche-le. »).
  - `reboot_refusal(mode: Mode, failures: FailureWatch) -> RefusalCode | None` : `MAINTENANCE`, puis `REBOOT_NOT_NEEDED` si `warning` est `none` pour la détection, l'envoi **et** le micro.
  - `WebRuntime.reboot: Callable[[], Awaitable[None]]` : `systemctl reboot` ; en simulation, `new_boot`.
  - `POST /api/reboot` : 202 sans corps, 401, 409, 503.
  - Polkit : `org.freedesktop.login1.reboot` et `org.freedesktop.login1.reboot-multiple-sessions` (une session SSH ouverte), pour l'utilisateur de Marmotte seul.

- [ ] **Step 1: Écrire les tests qui échouent** : `test_reboots_when_the_detection_fails`, même chose pour l'envoi, le micro muet, une détection instable, et hors service ; `test_refused_once_nothing_is_failing` ; `test_refused_for_the_camera_alone` ; `test_refused_for_a_failed_noise_test` ; `test_refused_in_maintenance` ; `test_failed_command_answers_503` ; polkit : ces deux droits de `login1`, et aucun autre. La fermeture à un appareil non appairé est déjà couverte par `test_every_route_needs_a_key`.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/status marmotte/base marmotte/nest`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, puis `just api`. Chaque demande acceptée écrit une ligne `WARNING`.
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(status): let the parents restart a failing babyphone`

---

### Task 11: L'état complet

**Files:**
- Modify: `status/schemas/state.py`, `status/schemas/__init__.py`, `status/utils/state.py`, `status/utils/stream.py`, `frontend/openapi.json`, `frontend/src/api/generated/`, `frontend/src/test/stateFixture.ts`
- Test: `status/tests/test_state.py`, `test_stream.py`

**Interfaces:**
- Produces, dans `StateOut` :
  - `detection: PartOut`, `sending: PartOut` : `status: ComponentStatus`, `warning: FailureNotice`.
  - `camera.last_image_age_s: float | None`, `network.internet_lost: bool`.
  - `climate: ClimateOut` : `temperature_c: float | None` (corrigée, au dixième), `temperature_level: ClimateLevel | None`, `humidity: int | None`, `humidity_level: ClimateLevel | None`, `age_s: float | None`.
  - `board: BoardOut` : `temperature_c: int | None`, `hot: bool` (la valeur arrondie atteint `BOARD_HOT_C`).
  - `clock_synced: bool`, `last_repaired: RepairedOut | None` (`part: WatchedPart`, `age_s: float`), `reboot_allowed: bool`.
- `comparable` écarte `camera.last_image_age_s`, `climate.age_s` et `last_repaired.age_s`.
- `makeState` : tout va bien, 19,4 °C et 48 % en vert, âge 0, babyphone à 52 °C.

- [ ] **Step 1: Écrire les tests qui échouent** : la correction s'applique sans nouvelle mesure et change la couleur (20,0 vert, +0,1 jaune) ; capteur absent ; 79,4 °C n'est pas `hot`, 79,5 °C l'est ; `reboot_allowed` suit `reboot_refusal` ; les trois âges avancent sans provoquer d'envoi, mais `last_repaired` qui apparaît en provoque un.
- [ ] **Step 2: Lancer** `uv run pytest marmotte/status`. Expected : FAIL.
- [ ] **Step 3: Implémenter**, puis `just api`, puis la fixture du front (`npm run typecheck` montre ce qui manque, `e2e/` compris).
- [ ] **Step 4: Vérifier** : `just lint`, `just test`.
- [ ] **Step 5: Commit** : `feat(status): give the whole health of the babyphone in its state`

---

### Task 12: L'app : température, indicateurs et correction

**Files:**
- Create: `frontend/src/state/climate.ts`, `components/ClimateLine.tsx` (et son style), leurs tests
- Modify: `components/StatusScreen.tsx`, `components/LiveView.tsx`, `components/SettingsScreen.tsx`, leurs styles et tests, `state/preferenceBounds.ts`

**Interfaces:**
- Consumes : `StateOut` (tâche 11).
- Produces :
  - `climate.ts` : `temperatureText(valueC: number): string` (« 19,4 °C »), `humidityText(value: number): string` (« 48 % »), `timeOfAge(receivedAt: number, ageS: number): string` (« 14:32 », heure du téléphone).
  - `<ClimateLine climate receivedAt compact />` : `compact` pour le live, sans l'heure, et vide si le capteur est indisponible.
  - `preferenceBounds.ts` : `TEMPERATURE_OFFSET_MIN_C = -5`, `TEMPERATURE_OFFSET_MAX_C = 5`, `parseOffset(text: string, min: number, max: number): number | null` (une décimale au plus, virgule ou point, « - » ou « − »).

Écran d'état : indicateur « IA » (active, arrêtée, inconnue) ; température et humidité, chacune avec une marque et un mot caché pour les lecteurs d'écran (vert « idéal », jaune « acceptable », orange « à corriger »), puis « mesuré à 14:32 » ; « Capteur indisponible » en gris ; « Dernière image il y a 40 s » à côté de la caméra quand `last_image_age_s` n'est pas `null` ; « Détection relancée à 14:10 », « Notifications relancées à… » ou « Caméra relancée à… » ; « Le babyphone n'est pas encore à l'heure ». Tout en bas, petit et gris, « Babyphone : 52 °C » ; à la place, avec `board.hot`, un avertissement « Le babyphone chauffe trop », « 82 °C : il ralentit. Dégage ses aérations et éloigne-le de toute source de chaleur. »

Live : `ClimateLine` compacte sous le mode. **Ni la température du babyphone, ni sa surchauffe.**

Réglages : « Correction de la température (en °C) », avec son bouton, et la température affichée en ce moment à côté. Un champ **`type="text"`, sans `inputMode` numérique** : le clavier numérique de l'iPhone n'a pas de signe moins, et un champ `number` rend une valeur vide pour « −0,5 ». Sa phrase d'erreur : « La correction doit être entre −5 et 5 °C, avec un chiffre après la virgule au plus. »

- [ ] **Step 1: Écrire les tests qui échouent** : `parseOffset` (« -0,5 », « −0,5 », « 0.5 », « 5 » acceptés ; « 0,55 », « 5,1 », « », « abc » refusés) ; `timeOfAge` ; chaque ligne ci-dessus présente et absente ; `LiveView` : `queryByText(/Babyphone :|chauffe/)` rend `null` avec `board.hot` ; l'enregistrement envoie `{ temperature_offset_c: -0.5 }`.
- [ ] **Step 2: Lancer** `npx vitest --run`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** : `just lint`, `just test`, puis à l'œil sur le PC avec `simulate climate`, `simulate board 82`, `simulate clock unsynced`.
- [ ] **Step 5: Commit** : `feat(frontend): show the climate and the health of the babyphone`

---

### Task 13: L'app : avertissements et redémarrage

**Files:**
- Create: `frontend/src/state/failures.ts`, `components/FailureWarning.tsx`, `components/RebootButton.tsx` (et leurs styles), leurs tests
- Modify: `components/StatusScreen.tsx`, `components/LiveView.tsx`, `components/ProblemBanner.tsx`, `connection/diagnosis.ts`, leurs tests

**Interfaces:**
- Produces :
  - `failures.ts` : `failureWarnings(state: StateOut): FailureWarning[]`, du plus grave au moins grave, `FailureWarning = { id: "mic" | "detection" | "internet" | "sending"; title: string; detail: string }` ; `alertsCut(state: StateOut): boolean` (détection `failed`, micro en panne ou `internet_lost` ; jamais pour l'envoi seul).
  - `problemMessage(problem: Problem, alertsCut: boolean)`, `durableCutMessage(alertsCut: boolean)` : « Les alertes continuent. » seulement si `alertsCut` est faux.
  - `<RebootButton />` : visible si `reboot_allowed`.

| Avertissement | Titre | Détail |
|---|---|---|
| Micro | « Les alertes ne peuvent pas partir » | « Le micro est en panne. » |
| Détection, `failed` | « Les alertes ne peuvent pas partir » | « La détection est en panne. » |
| Détection, `unstable` | « Des pleurs peuvent être manqués » | « La détection s'arrête souvent. » |
| Internet | « Aucune alerte ne peut partir » | « Le babyphone n'a pas internet. » |
| Envoi, alertes non coupées | « Envoi des notifications en panne » | « Les alertes de pleur passent par le secours. » |
| Envoi, alertes coupées | « Envoi des notifications en panne » | « Les alertes ne partent plus. » |

*Amendé le 2026-12-29 (relecture finale)* : les alertes de pleur n'existent que pendant une Sieste. La notification (`SENDING_FAILED`) dit « Pendant une Sieste, les alertes de pleur passent par le service de secours » et l'app la même phrase, avec un point.

- L'écran d'état les montre **tous** (celui du micro reste `MicSection`, avec son test) ; le live montre **le premier seulement**, en grand, en haut, sans cacher le centre de l'image ni les boutons. Le bouton suit les avertissements sur les deux écrans.
- Fenêtre (`ConfirmDialog`) : « Redémarrer le babyphone ? », « Le live sera coupé, jusqu'à 2 min 30. », et en service « La Sieste reprendra seule. » ou « La Surveillance reprendra seule. ». Après la réponse 202 : « Le babyphone redémarre… », jusqu'au premier de ces trois moments : un état dont `mode` **passe à** `starting` (il peut l'être déjà quand on touche le bouton), le premier état reçu après que le flux a quitté `live` (`StreamSnapshot.status`, `silent` ou `connecting`), ou 3 min. La Surveillance ne passe jamais par `starting` ; en simulation, elle attend donc les 3 min.
- La fenêtre se ferme si l'alarme sonne, comme dans `Actions`.

- [ ] **Step 1: Écrire les tests qui échouent** : le tableau ; l'ordre ; `alertsCut`, paramétré ; les trois « Les alertes continuent. » (deux dans `diagnosis.ts`, un dans `CameraSection`) avec et sans alertes coupées ; le live n'affiche qu'un avertissement ; le bouton absent sans `reboot_allowed`, la confirmation, l'annulation, un refus affiché par `refusalText` ; la fin de « redémarre… » dans les trois cas, Surveillance comprise.
- [ ] **Step 2: Lancer** `npx vitest --run`. Expected : FAIL.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Vérifier** : `just lint`, `just test`, puis à l'œil sur le PC, détection arrêtée, en largeur de téléphone et de PC.
- [ ] **Step 5: Commit** : `feat(frontend): warn about a failure on the live and offer to restart`

---

### Task 14: Parcours Playwright et documentation

**Files:**
- Create: `frontend/e2e/failures.spec.ts`, `docs/features/surveillance.md`, `docs/features/temperature.md`, `docs/runbooks/tester-la-surveillance.md`
- Modify: `frontend/e2e/fakeBabyphone.ts`, et les documents de la section « Documentation à mettre à jour » du design

- [ ] **Step 1: Parcours** : en Sieste, live ouvert, la détection tombe ; l'avertissement et le bouton apparaissent sans recouvrir les boutons du live ; le parent confirme ; le babyphone redémarre, l'avertissement disparaît. Run : `npm run build && npm run e2e`. Expected : PASS sur les trois appareils.
- [ ] **Step 2: Documentation** (skill `write-doc`), toute la liste du design. `tester-la-surveillance.md` reprend les neuf points du livrable, `surveillance.md` dit qu'un « Micro rétabli » attend la fin de l'incident d'une détection instable, et le runbook et dit l'ordre **`just deploy`, puis `just prepare-pi`** : une unité `Type=notify` avec l'ancien code serait tuée toutes les 5 min. `CLAUDE.md` : modules `climate`, commandes `simulate`, règle « Pannes », et cet ordre dans les pièges.
- [ ] **Step 3: Backlog** : entrées 8, 23, 32, 42 et 53, comme le dit le design.
- [ ] **Step 4: Commits** : `test(frontend): follow a failure until the restart`, puis `docs(docs): document the monitoring and the sensor`

---

### Task 15: Livrable sur le Pi (avec l'auteur)

**Files:**
- Modify: `docs/plans/resultats-tests-prealables.md` (« Lot 10 », « Livrable »)

- [ ] **Step 1: Déployer** : `just deploy`, puis `just prepare-pi`, puis redémarrer si le script le demande. Expected : trois services `active`, `NRestarts` à 0 au bout de 10 min, `uv run pytest -m hardware marmotte/climate` passe sur le Pi.
- [ ] **Step 2: Les neuf points** du livrable du design, dans l'ordre, en suivant `tester-la-surveillance.md`. Pour le point 4, un faux périphérique dans une copie de l'unité (`systemctl edit --runtime`), jamais un fil débranché sous tension. Pour le point 8, `pinctrl set 2 ip pu` pendant plus de 2 min, puis `pinctrl set 2 a0 pu`, pas le fil VIN : sans lui, le capteur répond encore.
- [ ] **Step 3: Une vraie sieste** (ou 2 h de Sieste) sans un seul message de panne. Expected : aucun.
- [ ] **Step 4: La puce** : noter la température du babyphone, live ouvert 30 min (ventilateurs débranchés).
- [ ] **Step 4 bis: go2rtc relancé dix fois** (`rpicam-vid` suspendu, cinq fois par l'API, cinq par systemd), le web en marche. Expected : à chaque fois, un seul `rpicam-vid`, encore là 15 s après, et des images. Un troisième démarrage à froid confirme `T`.
- [ ] **Step 5: Commit** : `docs(docs): record the deliverable of lot 10`
- [ ] **Step 6: Relecture finale** de toute la branche, puis skills `pre-push` et `pr-create` (`Closes #12`).
