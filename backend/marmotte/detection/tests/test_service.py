import contextlib
import io
import json
import logging
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC
from datetime import datetime
from pathlib import Path
from uuid import UUID

import numpy as np
import pytest
import soundfile as sf
from django.core.exceptions import ImproperlyConfigured
from pytest_django import Settings

from marmotte.base.tests.linux_only import needs_linux
from marmotte.base.tests.migration_leaf import unapply_leaf_migration
from marmotte.common.enums import Mode
from marmotte.common.enums import Sensitivity
from marmotte.common.enums import Service
from marmotte.common.enums import SoundClass
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import read_live_status
from marmotte.common.service_notify import ServiceNotifier
from marmotte.detection import __main__ as detection_main
from marmotte.detection.audio import ArraySource
from marmotte.detection.audio import AudioSource
from marmotte.detection.audio import WavFileSource
from marmotte.detection.last_resort import LastResort
from marmotte.detection.live_writer import LiveStatusWriter
from marmotte.detection.mode_reader import THREAD_NAME
from marmotte.detection.mode_reader import DetectionInputs
from marmotte.detection.mode_reader import ModeReader
from marmotte.detection.pipeline import DetectionConfig
from marmotte.detection.pipeline import DetectionPipeline
from marmotte.detection.pipeline import PipelineStats
from marmotte.detection.queue_sink import QueueSink
from marmotte.detection.service import run
from marmotte.detection.sinks import JsonLinesSink
from marmotte.detection.tests.fakes import CURRENT_BOOT
from marmotte.detection.tests.fakes import FakeClassifier
from marmotte.detection.tests.fakes import FixedBootClock
from marmotte.detection.tests.fakes import detection_inputs
from marmotte.detection.tests.fakes import loud_is_cry
from marmotte.detection.tests.fakes import silent
from marmotte.detection.tests.test_pipeline import noise
from marmotte.detection.types import HOP
from marmotte.detection.types import AlertEvent
from marmotte.detection.types import Audio
from marmotte.notifications.utils.vapid import VAPID_KEY_FILE

FIXTURES = Path(__file__).parent / "fixtures"
"""Sound files shared by the tests of the package."""
START = datetime(2026, 1, 1, tzinfo=UTC)
WAIT_TIMEOUT_S = 15.0
"""Longest wait for a process to speak or to stop, in seconds: a failing test does not hang."""
# The model is not needed to listen: a silent classifier stands for it, in the process the test starts.
LISTEN_SCRIPT = """
import sys
from marmotte.detection import __main__ as detection_main
from marmotte.detection.tests.fakes import silent

detection_main.ensure_yamnet = lambda models_dir: models_dir / "yamnet.tflite"
detection_main.YamnetClassifier = lambda model_path: silent()
sys.exit(detection_main.main(sys.argv[1:]))
"""
"""Python program that runs the command line of the detection with a silent classifier, whatever arguments it gets."""


def _env(data_dir: Path) -> dict[str, str]:
    """Return the environment of a detection process of a test: its own data and run folders, no ``.env`` file."""
    return {
        **os.environ,
        "MARMOTTE_ENV_FILE": "",
        "MARMOTTE_DATA_DIR": str(data_dir),
        # The detection writes its live status there: never the run folder of the developer.
        "MARMOTTE_RUN_DIR": str(data_dir / "run"),
        "DJANGO_SETTINGS_MODULE": "marmotte.settings.dev",
    }


def _migrate(env: dict[str, str]) -> None:
    """Apply the migrations to the database of ``env``: the queue sink refuses to start without them."""
    migrate = [sys.executable, "-m", "django", "migrate", "--verbosity=0"]
    subprocess.run(migrate, env=env, capture_output=True, check=True, timeout=120)


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m marmotte.detection` with the given arguments."""
    return subprocess.run(
        [sys.executable, "-m", "marmotte.detection", *args], capture_output=True, text=True, check=False, timeout=120
    )


def _read_until(process: subprocess.Popen[str], text: str) -> str:
    """Return the error output of ``process`` up to its first line holding ``text``, or up to its end.

    A process still silent after ``2 * WAIT_TIMEOUT_S`` (Django takes a moment to start) is killed: the test fails.
    """
    assert process.stderr is not None
    watchdog = threading.Timer(2 * WAIT_TIMEOUT_S, process.kill)
    watchdog.start()
    lines: list[str] = []
    try:
        for line in process.stderr:
            lines.append(line)
            if text in line:
                break
    finally:
        watchdog.cancel()
        watchdog.join()
    return "".join(lines)


class TestJsonLinesSink:
    def test_writes_one_json_object_per_line(self) -> None:
        """An alert becomes one line of JSON, with plain types."""
        # GIVEN
        stream = io.StringIO()
        event = AlertEvent(UUID(int=1), SoundClass.CRY, datetime(2026, 1, 1, 0, 0, 21, tzinfo=UTC), 21.0, False)
        # WHEN
        JsonLinesSink(stream).emit(event)
        # THEN
        assert json.loads(stream.getvalue()) == {
            "id": "00000000-0000-0000-0000-000000000001",
            "kind": "cry",
            "at": "2026-01-01T00:00:21+00:00",
            "offset_s": 21.0,
            "via_scream_net": False,
        }
        assert stream.getvalue().endswith("\n")


class TestRun:
    def test_prints_alerts_as_json_lines(self, capsys: pytest.CaptureFixture[str]) -> None:
        """run() reads the source to its end and sends each alert to the sink."""
        # GIVEN
        cry_signal = np.concatenate([noise(20, -55), noise(15, -35, seed=1)])
        p = DetectionPipeline(loud_is_cry(-45), DetectionConfig(), lambda: Mode.SIESTE, lambda: START)
        # WHEN
        run(ArraySource(cry_signal), p, JsonLinesSink(sys.stdout))
        # THEN
        lines = capsys.readouterr().out.splitlines()
        assert len(lines) == 1
        assert json.loads(lines[0])["kind"] == "cry"

    def test_calls_before_chunk_and_on_hop_for_each_chunk(self) -> None:
        """before_chunk runs before each read (the last one, which finds the end, included), on_hop after each feed."""
        # GIVEN
        p = DetectionPipeline(silent(), DetectionConfig(), lambda: Mode.SIESTE, lambda: START)
        before_chunk_calls: list[None] = []
        hops: list[PipelineStats] = []
        # WHEN
        run(
            ArraySource(np.zeros(3 * HOP, dtype=np.float32)),
            p,
            JsonLinesSink(io.StringIO()),
            before_chunk=lambda: before_chunk_calls.append(None),
            on_hop=hops.append,
        )
        # THEN
        assert len(before_chunk_calls) == 3 + 1
        assert len(hops) == 3
        assert hops[-1] == p.stats


class TestCommandLine:
    def test_needs_a_source(self) -> None:
        """Without --wav or --alsa, the command stops with a usage error."""
        # WHEN
        result = _cli()
        # THEN
        assert result.returncode == 2
        assert "--wav" in result.stderr

    def test_realtime_needs_a_sound_file(self) -> None:
        """--realtime paces a sound file: with a micro, which already goes at its own pace, it is a usage error."""
        # WHEN
        result = _cli("--alsa", "micro", "--realtime")
        # THEN
        assert result.returncode == 2
        assert "--realtime needs --wav" in result.stderr

    @pytest.mark.parametrize(
        ("sink_args", "queued"),
        [
            pytest.param(["--print"], False, id="print"),
            pytest.param([], True, id="queue", marks=needs_linux),
        ],
    )
    def test_stops_cleanly_on_sigterm(self, sink_args: list[str], queued: bool, tmp_path: Path) -> None:
        """SIGTERM (systemd stop) ends the listening as Ctrl+C does: the queue is closed, the status is 0."""
        # GIVEN
        sf.write(tmp_path / "loop.wav", noise(5, -50), 16_000)
        env = _env(tmp_path / "data")
        if queued:
            _migrate(env)
        command = [sys.executable, "-c", LISTEN_SCRIPT, "--wav", str(tmp_path / "loop.wav"), "--loop", *sink_args]
        with subprocess.Popen(
            command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
        ) as process:
            try:
                # The first stats line: the file is being read, the handlers are in place.
                listening = _read_until(process, "dBFS")
                # WHEN
                process.send_signal(signal.SIGTERM)
                # Reads the rest of the log while it waits: a child that fills an unread pipe would block.
                _, rest = process.communicate(timeout=WAIT_TIMEOUT_S)
                status = process.returncode
            finally:
                if process.poll() is None:
                    process.kill()
        # THEN
        assert "dBFS" in listening, listening
        assert status == 0, listening + rest
        assert "Detection stopped" in rest, rest
        assert queued == ("Queue sink closed" in rest), rest
        if queued:
            assert rest.index("Queue sink closed") < rest.index("Detection stopped")
        # With the database the detection writes its live status to the run folder; with --print it writes no file.
        live_status = read_live_status(tmp_path / "data" / "run" / LIVE_STATUS_FILE_NAME)
        assert (live_status is not None) == queued

    @pytest.mark.model
    def test_alerts_from_a_file(self, tmp_path: Path) -> None:
        """The deliverable of lot 2: alerts from a sound file, with the real model."""
        # GIVEN
        cry, rate = sf.read(FIXTURES / "cry_cc0.flac", dtype="float32")
        sf.write(tmp_path / "nap.flac", np.concatenate([noise(10, -60), cry, cry, cry, noise(3, -60)]), rate)
        # WHEN
        result = _cli("--wav", str(tmp_path / "nap.flac"), "--print")
        # THEN
        assert result.returncode == 0, result.stderr
        alerts = [json.loads(line) for line in result.stdout.splitlines()]
        assert alerts
        assert alerts[0]["kind"] == "cry"
        assert 10.0 <= alerts[0]["offset_s"] <= 18.0


class _FakeQueueSink:
    """Stands for ``QueueSink`` in ``main``: it notes what happens to it in ``events``, and keeps the alerts."""

    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.alerts: list[AlertEvent] = []

    def emit(self, event: AlertEvent) -> None:
        """Keep the alert."""
        self.alerts.append(event)

    def start(self) -> None:
        """Note that the threads started."""
        self.events.append("sink start")

    def close(self) -> None:
        """Note that the sink was closed."""
        self.events.append("sink close")


def _make_link(run_dir: Path, load: Callable[[], DetectionInputs]) -> detection_main._DatabaseLink:
    """A link to no database: the reader has made its first read with ``load``, the live status goes to ``run_dir``."""
    clock = FixedBootClock(10.0)
    reader = ModeReader(load)
    reader.refresh()
    return detection_main._DatabaseLink(reader, clock, LiveStatusWriter(run_dir / LIVE_STATUS_FILE_NAME, clock))


def _install_link(
    monkeypatch: pytest.MonkeyPatch, events: list[str], run_dir: Path, service: Service
) -> detection_main._DatabaseLink:
    """Make ``main`` build a link to no database, whose mode is ``service`` for the current boot; note it in ``events``.

    The in-process tests of ``main`` never reach the real database: a real link would swallow the refusal of
    pytest-django as a failed read, and a regression of the wiring would pass unseen.
    """
    link = _make_link(run_dir, lambda: detection_inputs(service))

    def build_link() -> detection_main._DatabaseLink:
        events.append("link built")
        return link

    monkeypatch.setattr(detection_main, "_link_to_database", build_link)
    return link


class TestStartingConfig:
    def test_without_the_database_it_is_the_command_line(self) -> None:
        """With --print there is no link: the pipeline starts with --sensitivity and the default pause."""
        # WHEN
        config = detection_main._starting_config(Sensitivity.LOW, None)
        # THEN
        assert config == DetectionConfig(sensitivity=Sensitivity.LOW)

    def test_takes_the_settings_of_the_app(self, tmp_path: Path) -> None:
        """When the first read worked, the settings of the app win over --sensitivity."""
        # GIVEN
        link = _make_link(tmp_path, lambda: detection_inputs(sensitivity=Sensitivity.HIGH, pause_s=120.0))
        # WHEN
        config = detection_main._starting_config(Sensitivity.LOW, link)
        # THEN
        assert config == DetectionConfig(sensitivity=Sensitivity.HIGH, pause_s=120.0)

    def test_falls_back_to_the_command_line_when_the_first_read_failed(self, tmp_path: Path) -> None:
        """A database that does not answer at the start leaves --sensitivity and the default pause."""

        # GIVEN
        def unreadable() -> DetectionInputs:
            raise RuntimeError("database is down")

        link = _make_link(tmp_path, unreadable)
        # WHEN
        config = detection_main._starting_config(Sensitivity.LOW, link)
        # THEN
        assert config == DetectionConfig(sensitivity=Sensitivity.LOW)


def _record_signs(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    """Make ``main`` note its signs to systemd in ``events``."""

    class RecordingNotifier(ServiceNotifier):
        def ready(self) -> None:
            events.append("ready")

        def alive(self) -> None:
            events.append("alive")

        def stopping(self) -> None:
            events.append("stopping")

    monkeypatch.setattr(detection_main, "ServiceNotifier", RecordingNotifier)


class TestMain:
    @pytest.fixture
    def events(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """Replace the model and the micro with fakes, and return the list where they note what happens to them."""
        events: list[str] = []

        class FakeMicro:
            def __init__(self, device: str) -> None:
                events.append(f"open {device}")

            def read(self, n: int) -> Audio | None:
                return None

            def close(self) -> None:
                events.append("close")

        def fake_ensure_yamnet(models_dir: Path) -> Path:
            events.append("model")
            return models_dir / "yamnet.tflite"

        def fake_classifier(model_path: Path) -> FakeClassifier:
            return silent()

        monkeypatch.setattr(detection_main, "ensure_yamnet", fake_ensure_yamnet)
        monkeypatch.setattr(detection_main, "YamnetClassifier", fake_classifier)
        monkeypatch.setattr(detection_main, "AlsaSource", FakeMicro)
        return events

    @pytest.fixture
    def link(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, settings: Settings
    ) -> detection_main._DatabaseLink:
        """Make ``main`` build a link to no database, in the sieste mode, and return it."""
        return _install_link(monkeypatch, events, settings.RUN_DIR, Service.SIESTE)

    def test_opens_the_micro_after_the_model_and_closes_it(self, events: list[str]) -> None:
        """The micro opens once the model is ready (no stale sound piles up), and closes on exit."""
        # WHEN
        code = detection_main.main(["--alsa", "micro", "--print"])
        # THEN
        assert code == 0
        assert events == ["model", "open micro", "close"]

    @pytest.mark.parametrize(("flags", "paced"), [(["--realtime"], True), ([], False)])
    def test_realtime_paces_the_sound_file(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, flags: list[str], paced: bool
    ) -> None:
        """With --realtime the sound file goes through PacedSource; without it, it is read as fast as possible."""
        # GIVEN
        sf.write(tmp_path / "nap.wav", noise(1, -50), 16_000)
        wrapped: list[AudioSource] = []

        class SpyPacedSource:
            def __init__(self, source: AudioSource) -> None:
                wrapped.append(source)
                self._source = source

            def read(self, n: int) -> Audio | None:
                return self._source.read(n)

            def close(self) -> None:
                self._source.close()

        monkeypatch.setattr(detection_main, "PacedSource", SpyPacedSource)
        # WHEN
        code = detection_main.main(["--wav", str(tmp_path / "nap.wav"), "--print", *flags])
        # THEN
        assert code == 0
        assert [type(source) for source in wrapped] == ([WavFileSource] if paced else [])

    def test_sigterm_stops_the_listening_and_the_handler_is_restored(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """While listening, SIGTERM acts as Ctrl+C: the run stops, the micro closes, and the status is 0."""
        # GIVEN
        handler_before = signal.getsignal(signal.SIGTERM)

        class SigtermMicro:
            def __init__(self, device: str) -> None:
                events.append(f"open {device}")

            def read(self, n: int) -> Audio | None:
                handler = signal.getsignal(signal.SIGTERM)
                assert callable(handler)
                # What the signal does in the main thread, without sending it: raise the interruption of Ctrl+C.
                handler(signal.SIGTERM, None)
                return None

            def close(self) -> None:
                events.append("close")

        monkeypatch.setattr(detection_main, "AlsaSource", SigtermMicro)
        # WHEN
        code = detection_main.main(["--alsa", "micro", "--print"])
        # THEN
        assert code == 0
        assert events == ["model", "open micro", "close"]
        assert signal.getsignal(signal.SIGTERM) == handler_before

    def test_default_sink_is_the_queue(
        self, events: list[str], link: detection_main._DatabaseLink, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Without --print, the queue sink is built first, then the link to the database; the sink starts last."""
        # GIVEN
        sink = _FakeQueueSink(events)

        def fake_queue_sink() -> _FakeQueueSink:
            events.append("sink built")
            return sink

        monkeypatch.setattr(detection_main, "_queue_sink", fake_queue_sink)
        # WHEN
        code = detection_main.main(["--alsa", "micro"])
        # THEN
        assert code == 0
        assert events == ["sink built", "link built", "model", "open micro", "sink start", "close", "sink close"]

    def test_the_alerts_go_to_the_queue_sink_not_to_the_output(
        self,
        events: list[str],
        link: detection_main._DatabaseLink,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Without --print, an alert reaches the queue sink and nothing is printed."""
        # GIVEN
        sink = _FakeQueueSink(events)
        cry_signal = np.concatenate([noise(20, -55), noise(15, -35, seed=1)])
        monkeypatch.setattr(detection_main, "_queue_sink", lambda: sink)
        monkeypatch.setattr(detection_main, "AlsaSource", lambda device: ArraySource(cry_signal))
        monkeypatch.setattr(detection_main, "YamnetClassifier", lambda model_path: loud_is_cry(-45))
        # WHEN
        code = detection_main.main(["--alsa", "micro"])
        # THEN
        assert code == 0
        assert [alert.kind for alert in sink.alerts] == [SoundClass.CRY]
        assert capsys.readouterr().out == ""

    def test_the_mode_of_the_link_decides_the_alerts(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, settings: Settings
    ) -> None:
        """Without --print, the mode comes from the link: in the silent mode, the same cry raises no alert."""
        # GIVEN
        sink = _FakeQueueSink(events)
        cry_signal = np.concatenate([noise(20, -55), noise(15, -35, seed=1)])
        _install_link(monkeypatch, events, settings.RUN_DIR, Service.SILENT)
        monkeypatch.setattr(detection_main, "_queue_sink", lambda: sink)
        monkeypatch.setattr(detection_main, "AlsaSource", lambda device: ArraySource(cry_signal))
        monkeypatch.setattr(detection_main, "YamnetClassifier", lambda model_path: loud_is_cry(-45))
        # WHEN
        code = detection_main.main(["--alsa", "micro"])
        # THEN
        assert code == 0
        assert sink.alerts == []

    def test_the_reader_runs_while_listening_and_stops_after_it(
        self, events: list[str], link: detection_main._DatabaseLink, monkeypatch: pytest.MonkeyPatch, settings: Settings
    ) -> None:
        """The reader thread lives while the micro is read and stops after; the live status is written."""
        # GIVEN
        alive_at_each_read: list[bool] = []

        class WatchedMicro:
            def __init__(self, device: str) -> None:
                self._source = ArraySource(noise(2, -50))

            def read(self, n: int) -> Audio | None:
                alive_at_each_read.append(any(thread.name == THREAD_NAME for thread in threading.enumerate()))
                return self._source.read(n)

            def close(self) -> None:
                self._source.close()

        monkeypatch.setattr(detection_main, "_queue_sink", lambda: _FakeQueueSink(events))
        monkeypatch.setattr(detection_main, "AlsaSource", WatchedMicro)
        # WHEN
        code = detection_main.main(["--alsa", "micro"])
        # THEN
        status = read_live_status(settings.RUN_DIR / LIVE_STATUS_FILE_NAME)
        assert code == 0
        assert alive_at_each_read
        assert all(alive_at_each_read)
        assert not [thread for thread in threading.enumerate() if thread.name == THREAD_NAME]
        assert status is not None
        assert status.boot_id == CURRENT_BOOT

    def test_print_never_builds_the_database_link(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, settings: Settings
    ) -> None:
        """With --print, the link to the database (reader, live status) is never built and no file is written."""

        # GIVEN
        def refuse_to_build() -> detection_main._DatabaseLink:
            raise AssertionError("the link to the database must not be built with --print")

        monkeypatch.setattr(detection_main, "_link_to_database", refuse_to_build)
        monkeypatch.setattr(detection_main, "AlsaSource", lambda device: ArraySource(noise(2, -50)))
        # WHEN
        code = detection_main.main(["--alsa", "micro", "--print"])
        # THEN
        assert code == 0
        assert events == ["model"]
        assert not (settings.RUN_DIR / LIVE_STATUS_FILE_NAME).exists()

    def test_print_never_builds_the_queue_sink(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """With --print, the alerts are printed as JSON lines and the queue sink (so Django) is never built."""

        # GIVEN
        def refuse_to_build() -> _FakeQueueSink:
            raise AssertionError("the queue sink must not be built with --print")

        cry_signal = np.concatenate([noise(20, -55), noise(15, -35, seed=1)])
        monkeypatch.setattr(detection_main, "_queue_sink", refuse_to_build)
        monkeypatch.setattr(detection_main, "AlsaSource", lambda device: ArraySource(cry_signal))
        monkeypatch.setattr(detection_main, "YamnetClassifier", lambda model_path: loud_is_cry(-45))
        # WHEN
        code = detection_main.main(["--alsa", "micro", "--print"])
        # THEN
        lines = capsys.readouterr().out.splitlines()
        assert code == 0
        assert [json.loads(line)["kind"] for line in lines] == ["cry"]

    def test_each_hop_is_a_sign_of_life(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, link: detection_main._DatabaseLink
    ) -> None:
        """Each hop fed to the pipeline tells systemd that the loop of the micro runs."""
        # GIVEN
        hops: list[None] = []

        class CountingMicro:
            def __init__(self, device: str) -> None:
                self._source = ArraySource(noise(2, -50))

            def read(self, n: int) -> Audio | None:
                chunk = self._source.read(n)
                if chunk is not None:
                    hops.append(None)
                return chunk

            def close(self) -> None:
                self._source.close()

        monkeypatch.setattr(detection_main, "_queue_sink", lambda: _FakeQueueSink(events))
        monkeypatch.setattr(detection_main, "AlsaSource", CountingMicro)
        _record_signs(monkeypatch, events)
        # WHEN
        detection_main.main(["--alsa", "micro"])
        # THEN
        assert len(hops) > 1
        assert events.count("alive") == len(hops)

    def test_ready_once_the_model_is_loaded(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, link: detection_main._DatabaseLink
    ) -> None:
        """``ready`` is said once the model is loaded and the micro open, just before listening."""
        # GIVEN
        monkeypatch.setattr(detection_main, "_queue_sink", lambda: _FakeQueueSink(events))
        monkeypatch.setattr(detection_main, "run", lambda *args, **kwargs: events.append("run"))
        _record_signs(monkeypatch, events)
        # WHEN
        detection_main.main(["--alsa", "micro"])
        # THEN
        assert events == [
            "link built",
            "model",
            "open micro",
            "sink start",
            "ready",
            "run",
            "stopping",
            "close",
            "sink close",
        ]

    @pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
    def test_stopping_is_said_on_every_way_out(
        self,
        events: list[str],
        monkeypatch: pytest.MonkeyPatch,
        link: detection_main._DatabaseLink,
        error: type[BaseException],
    ) -> None:
        """An error, Ctrl+C or SIGTERM: ``stopping`` is said before the last alerts are waited for."""

        # GIVEN
        def fail(*args: object, **kwargs: object) -> None:
            events.append("run")
            raise error

        monkeypatch.setattr(detection_main, "_queue_sink", lambda: _FakeQueueSink(events))
        monkeypatch.setattr(detection_main, "run", fail)
        _record_signs(monkeypatch, events)
        # WHEN
        with contextlib.suppress(RuntimeError):
            detection_main.main(["--alsa", "micro"])
        # THEN
        assert events[events.index("run") :] == ["run", "stopping", "close", "sink close"]

    def test_the_alerts_are_waited_for_even_if_stopping_is_interrupted(
        self, events: list[str], monkeypatch: pytest.MonkeyPatch, link: detection_main._DatabaseLink
    ) -> None:
        """A SIGTERM that lands while ``stopping`` is sent does not skip the close of the queue sink."""

        # GIVEN
        class InterruptedNotifier(ServiceNotifier):
            def stopping(self) -> None:
                raise KeyboardInterrupt

        monkeypatch.setattr(detection_main, "_queue_sink", lambda: _FakeQueueSink(events))
        monkeypatch.setattr(detection_main, "ServiceNotifier", InterruptedNotifier)
        # WHEN
        with pytest.raises(KeyboardInterrupt):
            detection_main.main(["--alsa", "micro"])
        # THEN
        assert events[-1] == "sink close"

    @pytest.mark.django_db
    def test_queue_sink_is_built_with_the_real_sender(self, settings: Settings, tmp_path: Path) -> None:
        """The factory loads (or creates) the VAPID key of the data folder, and gives the sink a last resort."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        # WHEN
        sink = detection_main._queue_sink()
        # THEN
        try:
            assert isinstance(sink, QueueSink)
            assert (tmp_path / VAPID_KEY_FILE).exists()
            # Without it the babyphone would go mute with the database, and nothing else would tell.
            assert isinstance(sink.last_resort, LastResort)
        finally:
            sink.close()

    def test_queue_sink_is_built_in_a_fresh_process(self, tmp_path: Path) -> None:
        """Started for real, the factory sets Django up before it loads the models, then closes without error."""
        # GIVEN
        env = _env(tmp_path)
        _migrate(env)
        code = (
            "from marmotte.detection import __main__ as m\n"
            "sink = m._queue_sink()\n"
            "print(type(sink).__name__)\n"
            "sink.close()"
        )
        # WHEN
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False, timeout=120
        )
        # THEN
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "QueueSink"
        assert (tmp_path / VAPID_KEY_FILE).exists()

    @pytest.mark.django_db
    def test_queue_sink_refuses_a_database_to_migrate(
        self, caplog: pytest.LogCaptureFixture, settings: Settings, tmp_path: Path
    ) -> None:
        """A database that lacks a migration stops the start-up (status 1) after an error that names the command."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        unapplied = unapply_leaf_migration("notifications")
        # WHEN
        with caplog.at_level(logging.ERROR, logger="marmotte.detection"), pytest.raises(SystemExit) as stop:
            detection_main._queue_sink()
        # THEN
        [error] = [record.getMessage() for record in caplog.records if record.name == "marmotte.detection"]
        assert stop.value.code == 1
        assert unapplied in error
        assert "manage.py migrate" in error

    def test_refuses_to_start_for_real_on_a_database_never_migrated(self, tmp_path: Path) -> None:
        """Started for real on an empty data folder, the detection exits with status 1 before it listens."""
        # GIVEN
        sf.write(tmp_path / "loop.wav", noise(5, -50), 16_000)
        command = [sys.executable, "-c", LISTEN_SCRIPT, "--wav", str(tmp_path / "loop.wav"), "--loop"]
        # WHEN
        result = subprocess.run(
            command, env=_env(tmp_path / "data"), capture_output=True, text=True, check=False, timeout=120
        )
        # THEN
        assert result.returncode == 1, result.stderr
        assert "Detection not started" in result.stderr
        assert "manage.py migrate" in result.stderr
        assert "dBFS" not in result.stderr

    def test_a_wrong_vapid_subject_stops_the_start_up(
        self, events: list[str], settings: Settings, tmp_path: Path
    ) -> None:
        """A VAPID subject that py_vapid refuses stops the detection before the model loads and the micro opens."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.VAPID_SUBJECT = "https://marmotte"
        # WHEN / THEN
        with pytest.raises(ImproperlyConfigured, match="VAPID"):
            detection_main.main(["--alsa", "micro"])
        assert events == []
