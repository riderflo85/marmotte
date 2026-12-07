import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import write_simulation
from marmotte.live import fake_camera
from marmotte.live.fake_camera import main
from marmotte.live.fake_camera import run_fake_camera

ENCODER_START_TIMEOUT_S = 10.0
"""Seconds a test waits for the encoder (a Python process) to be ready before it gives up."""


def _state(camera: ComponentStatus) -> SimulationState:
    """A simulated state with the given camera."""
    return SimulationState(boot_id="a" * 32, boot_monotonic_s=0.0, camera=camera, network=ComponentStatus.OK)


def _encoder(pid_file: Path, *, ignore_sigterm: bool = False, exit_when: Path | None = None) -> list[str]:
    """A stand-in for the encoder: it writes its process id to ``pid_file`` once ready, then waits up to 30 s.

    It exits with 255 (what ffmpeg gives on SIGINT) as soon as the file ``exit_when`` exists, if one is given.
    """
    script = (
        "import os, pathlib, signal, sys, time\n"
        "pid_file, ignore_sigterm, exit_when = sys.argv[1:4]\n"
        "if ignore_sigterm == '1':\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "pathlib.Path(pid_file).write_text(str(os.getpid()))\n"
        "for _ in range(3000):\n"
        "    if exit_when and pathlib.Path(exit_when).exists():\n"
        "        os._exit(255)\n"
        "    time.sleep(0.01)\n"
    )
    return [
        sys.executable,
        "-c",
        script,
        str(pid_file),
        "1" if ignore_sigterm else "0",
        "" if exit_when is None else str(exit_when),
    ]


def _wait_for_pid(pid_file: Path) -> int:
    """Wait until the stand-in encoder has written its process id, and return it."""
    deadline = time.monotonic() + ENCODER_START_TIMEOUT_S
    while time.monotonic() < deadline:
        text = pid_file.read_text(encoding="utf-8") if pid_file.exists() else ""
        if text.isdigit():
            return int(text)
        time.sleep(0.01)
    raise AssertionError("the encoder did not start")


def _wait_until_exited(pid: int) -> None:
    """Wait until the child process ``pid`` has exited, without reaping it (the camera reaps it)."""
    deadline = time.monotonic() + ENCODER_START_TIMEOUT_S
    while time.monotonic() < deadline:
        if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
            return
        time.sleep(0.01)
    raise AssertionError("the encoder did not exit")


def _is_running(pid: int) -> bool:
    """Whether a process with this id exists (the camera reaps its encoder, so a stopped one is gone, not a zombie)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _pause(_seconds: float) -> None:
    """A very short real pause, so that a loop waiting for the encoder does not spin."""
    time.sleep(0.01)


class TestFakeCamera:
    def test_does_not_start_when_camera_failed(self, tmp_path: Path) -> None:
        """A camera already failed gives 1 at once, and the encoder is never launched."""
        # GIVEN: a program that does not exist, so that launching it would raise instead of returning 1
        command = [str(tmp_path / "no-such-encoder")]
        # WHEN
        code = run_fake_camera(
            tmp_path, command, read_state=lambda _run_dir: _state(ComponentStatus.FAILED), sleep=_pause
        )
        # THEN
        assert code == 1

    def test_stops_encoder_when_camera_fails(self, tmp_path: Path) -> None:
        """The camera going to failed while it runs terminates the encoder and gives 1."""
        # GIVEN: ok at the start, then failed once the encoder is ready
        pid_file = tmp_path / "encoder.pid"
        calls = 0

        def read_state(_run_dir: Path) -> SimulationState:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _state(ComponentStatus.OK)
            _wait_for_pid(pid_file)
            return _state(ComponentStatus.FAILED)

        # WHEN
        code = run_fake_camera(tmp_path, _encoder(pid_file), read_state=read_state, sleep=_pause)
        # THEN
        assert code == 1
        assert not _is_running(_wait_for_pid(pid_file))

    def test_kills_encoder_that_ignores_sigterm(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """An encoder that ignores SIGTERM is killed once the time it is given is over."""
        # GIVEN: an encoder that ignores SIGTERM, and a short time to stop
        monkeypatch.setattr(fake_camera, "STOP_TIMEOUT_S", 0.2)
        pid_file = tmp_path / "encoder.pid"
        calls = 0

        def read_state(_run_dir: Path) -> SimulationState:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _state(ComponentStatus.OK)
            _wait_for_pid(pid_file)
            return _state(ComponentStatus.FAILED)

        # WHEN
        started = time.monotonic()
        code = run_fake_camera(tmp_path, _encoder(pid_file, ignore_sigterm=True), read_state=read_state, sleep=_pause)
        elapsed = time.monotonic() - started
        # THEN: the encoder was killed (left alone, it would only end after its 30 s)
        assert code == 1
        assert elapsed < 10
        assert not _is_running(_wait_for_pid(pid_file))

    def test_returns_encoder_exit_code(self, tmp_path: Path) -> None:
        """An encoder that stops by itself gives its own exit code."""
        # GIVEN
        command = [sys.executable, "-c", "raise SystemExit(3)"]
        # WHEN
        code = run_fake_camera(tmp_path, command, read_state=lambda _run_dir: _state(ComponentStatus.OK), sleep=_pause)
        # THEN
        assert code == 3

    @pytest.mark.parametrize("signal_number", [signal.SIGINT, signal.SIGTERM])
    def test_stops_encoder_on_signal(self, tmp_path: Path, signal_number: signal.Signals) -> None:
        """SIGINT (the stop of go2rtc) or SIGTERM terminates the encoder and gives 0."""
        # GIVEN: a signal sent to the process once the encoder is ready
        pid_file = tmp_path / "encoder.pid"
        previous_handler = signal.getsignal(signal_number)

        def send_signal(_seconds: float) -> None:
            _wait_for_pid(pid_file)
            os.kill(os.getpid(), signal_number)

        # WHEN
        code = run_fake_camera(
            tmp_path, _encoder(pid_file), read_state=lambda _run_dir: _state(ComponentStatus.OK), sleep=send_signal
        )
        # THEN: the encoder is gone, and the handler of the signal is the one from before
        assert code == 0
        assert not _is_running(_wait_for_pid(pid_file))
        assert signal.getsignal(signal_number) == previous_handler

    def test_signal_gives_zero_when_encoder_already_exited(self, tmp_path: Path) -> None:
        """A stop signal gives 0 even if the encoder, which got the same signal (Ctrl+C), exited before."""
        # GIVEN: once the encoder is ready, it is told to exit (255), and SIGINT reaches the camera after it did
        pid_file = tmp_path / "encoder.pid"
        exit_file = tmp_path / "encoder.exit"

        def stop_encoder_then_send_sigint(_seconds: float) -> None:
            pid = _wait_for_pid(pid_file)
            exit_file.touch()
            _wait_until_exited(pid)
            os.kill(os.getpid(), signal.SIGINT)

        # WHEN
        code = run_fake_camera(
            tmp_path,
            _encoder(pid_file, exit_when=exit_file),
            read_state=lambda _run_dir: _state(ComponentStatus.OK),
            sleep=stop_encoder_then_send_sigint,
        )
        # THEN
        assert code == 0

    def test_runs_as_a_program(self, tmp_path: Path) -> None:
        """Started as go2rtc does (`python -m`), a failed simulated camera gives exit code 1, without an encoder."""
        # GIVEN: a run folder whose simulation file says the camera failed, and an explicit environment
        write_simulation(tmp_path, _state(ComponentStatus.FAILED))
        env = {"PATH": os.environ.get("PATH", ""), "MARMOTTE_ENV_FILE": ""}
        # WHEN
        result = subprocess.run(
            [sys.executable, "-m", "marmotte.live.fake_camera", "--run-dir", str(tmp_path)],
            env=env,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        # THEN: the camera itself refused to start (a crash would also give 1, an argparse error 2)
        assert result.returncode == 1
        assert "Simulated camera failed: not starting" in result.stderr

    def test_main_requires_run_dir(self) -> None:
        """The command line refuses to run without --run-dir."""
        # WHEN / THEN
        with pytest.raises(SystemExit):
            main([])
