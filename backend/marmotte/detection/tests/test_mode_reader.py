import contextlib
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from django.db import OperationalError
from django.db import connection

from marmotte.base.tests.linux_only import needs_linux
from marmotte.common.boot import BootReading
from marmotte.common.boot import SystemBootClock
from marmotte.common.enums import Mode
from marmotte.common.enums import Sensitivity
from marmotte.common.enums import Service
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import read_live_status
from marmotte.detection.mode_reader import DetectionInputs
from marmotte.detection.mode_reader import ModeReader
from marmotte.detection.mode_reader import current_mode
from marmotte.detection.mode_reader import load_inputs_from_db
from marmotte.detection.tests.fakes import FixedBootClock
from marmotte.detection.tests.fakes import detection_inputs
from marmotte.detection.tests.test_pipeline import noise
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import ModeSnapshot
from marmotte.preferences.models import Preferences

FIXTURES = Path(__file__).parent / "fixtures"
"""Sound files shared by the tests of the package."""
THREAD_NAME = "detection-mode-reader"
"""Name of the reader thread, written out here so that a change of the name is a decision."""


class _ScriptedLoad:
    """A ``load`` that gives, turn after turn, what it was given (inputs to return, errors to raise); then the last."""

    def __init__(self, *outcomes: DetectionInputs | Exception) -> None:
        self._outcomes = outcomes
        self.calls = 0

    def __call__(self) -> DetectionInputs:
        outcome = self._outcomes[min(self.calls, len(self._outcomes) - 1)]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class TestModeReader:
    def test_mode_is_sieste_without_any_read(self) -> None:
        """A database that cannot be read from the start leaves no inputs: the mode is the safe one, sieste."""
        # GIVEN
        reader = ModeReader(_ScriptedLoad(OperationalError("database is locked")))
        # WHEN
        reader.refresh()
        # THEN
        assert reader.inputs is None
        assert current_mode(reader, FixedBootClock(10.0)) == Mode.SIESTE

    def test_mode_is_sieste_when_the_boot_clock_fails(self, caplog: pytest.LogCaptureFixture) -> None:
        """A boot clock that raises does not stop the loop of the micro: the mode is sieste, logged once a minute."""

        # GIVEN
        class BrokenBootClock:
            def read(self) -> BootReading:
                raise OSError("simulation file unreadable")

        reader = ModeReader(_ScriptedLoad(detection_inputs(Service.SILENT)))
        reader.refresh()
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.detection.mode_reader"):
            modes = [current_mode(reader, BrokenBootClock()) for _ in range(3)]
        # THEN
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert modes == [Mode.SIESTE] * 3
        assert len(warnings) == 1
        assert "compute the mode" in warnings[0].getMessage()

    @pytest.mark.parametrize(
        "error",
        [
            pytest.param(OperationalError("database is locked"), id="database"),
            # ``ModeState.snapshot`` raises it on a service value that the code does not know.
            pytest.param(ValueError("'paused' is not a valid Service"), id="unknown-service"),
        ],
    )
    def test_keeps_last_inputs_when_the_database_fails(
        self, error: Exception, caplog: pytest.LogCaptureFixture
    ) -> None:
        """After a good read, a read that fails changes nothing, and is logged once for the minute."""
        # GIVEN
        first = detection_inputs(Service.SILENT)
        reader = ModeReader(_ScriptedLoad(first, error))
        reader.refresh()
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.detection.mode_reader"):
            reader.refresh()
            reader.refresh()
            reader.refresh()
        # THEN
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert reader.inputs == first
        assert len(warnings) == 1

    def test_keeps_the_new_inputs_once_the_database_answers_again(self) -> None:
        """After a failure, the next read that works replaces the inputs."""
        # GIVEN
        later = detection_inputs(Service.SILENT)
        reader = ModeReader(_ScriptedLoad(detection_inputs(), OperationalError("database is locked"), later))
        reader.refresh()
        reader.refresh()
        # WHEN
        reader.refresh()
        # THEN
        assert reader.inputs == later

    def test_countdown_ends_without_a_new_read(self) -> None:
        """The mode is computed at each look from the boot clock: the countdown ends on time, not at the next read."""
        # GIVEN
        load = _ScriptedLoad(detection_inputs(Service.SIESTE, countdown_ends_at_s=100.0))
        reader = ModeReader(load)
        reader.refresh()
        clock = FixedBootClock(99.0)
        # WHEN
        before_the_end = current_mode(reader, clock)
        clock.uptime_s = 100.0
        at_the_end = current_mode(reader, clock)
        # THEN
        assert before_the_end == Mode.COUNTDOWN
        assert at_the_end == Mode.SIESTE
        assert load.calls == 1

    def test_thread_refreshes_every_second(self) -> None:
        """The thread of the reader reads again and again (here every 10 ms) until it is stopped."""
        # GIVEN
        enough = threading.Event()
        reads: list[None] = []

        def load() -> DetectionInputs:
            reads.append(None)
            if len(reads) >= 3:
                enough.set()
            return detection_inputs()

        reader = ModeReader(load, every_s=0.01)
        # WHEN
        reader.start()
        refreshed = enough.wait(timeout=10.0)
        reader.stop()
        # THEN
        assert refreshed
        assert reader.inputs == detection_inputs()
        assert not [thread for thread in threading.enumerate() if thread.name == THREAD_NAME]

    def test_stop_before_start_does_nothing(self) -> None:
        """Stopping a reader that never started is harmless (the command line stops it whatever happened)."""
        # GIVEN
        reader = ModeReader(_ScriptedLoad(detection_inputs()))
        # WHEN
        reader.stop()
        # THEN
        assert reader.inputs is None


class TestLoadInputsFromDb:
    @pytest.mark.django_db
    def test_reads_mode_and_preferences(self) -> None:
        """The inputs hold the mode state and the sensitivity and pause of the settings."""
        # GIVEN
        state = ModeState.load()
        state.service = Service.SILENT
        state.save()
        preferences = Preferences.load()
        preferences.sensitivity = Sensitivity.HIGH
        preferences.anti_burst_pause_s = 120
        preferences.save()
        # WHEN
        inputs = load_inputs_from_db()
        # THEN
        assert inputs == DetectionInputs(
            mode=ModeSnapshot(
                service=Service.SILENT, boot_id="", countdown_ends_at_s=None, countdown_s=30, maintenance=False
            ),
            sensitivity=Sensitivity.HIGH,
            pause_s=120.0,
        )

    @pytest.mark.django_db(transaction=True)
    def test_closes_the_connection_of_its_thread(self) -> None:
        """Django opens one connection per thread: the reader gives its one back after each read."""
        # GIVEN
        connections_after: list[object] = []

        def read() -> None:
            load_inputs_from_db()
            connections_after.append(connection.connection)

        thread = threading.Thread(target=read, name=THREAD_NAME)
        # WHEN
        thread.start()
        thread.join(timeout=30.0)
        # THEN
        assert connections_after == [None]


class TestNoDjangoWithoutTheDatabase:
    def test_importing_the_command_line_does_not_load_django(self) -> None:
        """`--print` and the bench never load Django: the models are imported where they are read, not at the top."""
        # GIVEN
        code = "import sys\nimport marmotte.detection.__main__\nprint('django' in sys.modules)"
        # WHEN
        result = subprocess.run(
            [sys.executable, "-c", code],
            env={**os.environ, "MARMOTTE_ENV_FILE": ""},
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        # THEN
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "False"


FAKE_CRY_SCRIPT = """
import sys
from marmotte.detection import __main__ as detection_main
from marmotte.detection.tests.fakes import loud_is_cry

detection_main.ensure_yamnet = lambda models_dir: models_dir / "yamnet.tflite"
detection_main.YamnetClassifier = lambda model_path: loud_is_cry(-45)
sys.exit(detection_main.main(sys.argv[1:]))
"""
"""Python program that runs the command line of the detection with a fake classifier (above -45 dBFS: a cry)."""


def _env(data_dir: Path) -> dict[str, str]:
    """Return the environment of a detection process of a test: its own data and run folders, no ``.env`` file."""
    return {
        **os.environ,
        "MARMOTTE_ENV_FILE": "",
        "MARMOTTE_DATA_DIR": str(data_dir),
        "MARMOTTE_RUN_DIR": str(data_dir / "run"),
        "MARMOTTE_SIMULATION": "false",
        "DJANGO_SETTINGS_MODULE": "marmotte.settings.dev",
    }


def _run_django(env: dict[str, str], *args: str) -> None:
    """Run ``python -m django`` with ``args`` in ``env``."""
    subprocess.run([sys.executable, "-m", "django", *args], env=env, capture_output=True, check=True, timeout=120)


def _detect_a_cry_in(
    service: Service, tmp_path: Path, *, real_model: bool
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the detection, with the real database, on a sound file of cries while the babyphone is in ``service``.

    The start of the current boot is done, so ``service`` is the mode. The classifier is the real model, or a fake that
    takes any sound above -45 dBFS for a cry. Return the process and the kinds of the notifications queued.
    """
    env = _env(tmp_path / "data")
    _run_django(env, "migrate", "--verbosity=0")
    boot_id = SystemBootClock().read().boot_id
    _run_django(
        env,
        "shell",
        "-c",
        "from marmotte.modes.models import ModeState\n"
        "state = ModeState.load()\n"
        f"state.service = {service.value!r}\n"
        f"state.boot_id = {boot_id!r}\n"
        "state.save()",
    )
    sound_file = tmp_path / "nap.flac"
    if real_model:
        cry, rate = sf.read(FIXTURES / "cry_cc0.flac", dtype="float32")
        sf.write(sound_file, np.concatenate([noise(10, -60), cry, cry, cry, noise(3, -60)]), rate)
        command = [sys.executable, "-m", "marmotte.detection", "--wav", str(sound_file)]
    else:
        sf.write(sound_file, np.concatenate([noise(20, -55), noise(15, -35, seed=1)]), 16_000)
        command = [sys.executable, "-c", FAKE_CRY_SCRIPT, "--wav", str(sound_file)]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=180)
    with contextlib.closing(sqlite3.connect(tmp_path / "data" / "marmotte.sqlite3")) as database:
        rows = database.execute("SELECT kind FROM notifications_notification ORDER BY created_at")
        kinds = [kind for (kind,) in rows]
    return result, kinds


@needs_linux
class TestDetectionMainOnTheDatabase:
    @pytest.mark.parametrize(
        ("service", "queued"),
        [
            pytest.param(Service.SILENT, [], id="silent"),
            pytest.param(Service.SIESTE, ["cry"], id="sieste"),
        ],
    )
    def test_follows_the_mode_of_the_database_and_writes_live_status(
        self, service: Service, queued: list[str], tmp_path: Path
    ) -> None:
        """A started detection (real database, fake classifier) alerts only in sieste, and leaves its live status."""
        # GIVEN / WHEN
        result, kinds = _detect_a_cry_in(service, tmp_path, real_model=False)
        # THEN
        status = read_live_status(tmp_path / "data" / "run" / LIVE_STATUS_FILE_NAME)
        assert result.returncode == 0, result.stderr
        # Logged once the reader thread is stopped and joined: the thread does not outlive the listening.
        assert "Detection stopped" in result.stderr
        assert kinds == queued
        assert status is not None
        assert status.boot_id == SystemBootClock().read().boot_id


@pytest.mark.model
class TestDetectionMain:
    def test_main_follows_silent_mode_and_writes_live_status(self, tmp_path: Path) -> None:
        """In the silent mode the cries raise no alert, and the live status is in the run folder."""
        # GIVEN / WHEN
        result, queued = _detect_a_cry_in(Service.SILENT, tmp_path, real_model=True)
        # THEN
        status = read_live_status(tmp_path / "data" / "run" / LIVE_STATUS_FILE_NAME)
        assert result.returncode == 0, result.stderr
        assert queued == []
        assert status is not None
        assert status.boot_id == SystemBootClock().read().boot_id

    def test_main_alerts_in_sieste_mode(self, tmp_path: Path) -> None:
        """Same sound, same database, in the sieste mode: the cry is queued (so the test above is not empty)."""
        # GIVEN / WHEN
        result, queued = _detect_a_cry_in(Service.SIESTE, tmp_path, real_model=True)
        # THEN
        assert result.returncode == 0, result.stderr
        assert queued
        assert queued[0] == "cry"
