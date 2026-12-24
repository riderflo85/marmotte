import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from marmotte.status.utils.loop_task import LoopLock

START_TIMEOUT_S = 60.0
"""Longest wait for the server to answer, in seconds (Django takes a moment to start): a failing test does not hang."""
STOP_LIMIT_S = 6.0
"""Longest time the server may take to stop at SIGTERM with an open event stream: 3 s of grace, and the rest."""
CONNECTION_TIMEOUT_S = 15.0
"""Longest silence of the connection of the test, in seconds: it never waits for ever."""
DEVICE_KEY = "test-device-key"
"""Key of the device the test pairs."""


def _free_port() -> int:
    """Return a port nothing listens on now (another program may hold the 8000)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _env(data_dir: Path) -> dict[str, str]:
    """Return the environment of a server of a test: its own data and run folders, simulated, no ``.env`` file."""
    return {
        **os.environ,
        "MARMOTTE_ENV_FILE": "",
        "MARMOTTE_DATA_DIR": str(data_dir),
        # The lock of the web loop is there: never the run folder of the developer.
        "MARMOTTE_RUN_DIR": str(data_dir / "run"),
        "MARMOTTE_SIMULATION": "true",
        "DJANGO_SETTINGS_MODULE": "marmotte.settings.dev",
        "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost",
    }


def _migrate(env: dict[str, str]) -> None:
    """Apply the migrations to the database of ``env``: the state of the babyphone is read from it."""
    migrate = [sys.executable, "-m", "django", "migrate", "--verbosity=0"]
    subprocess.run(migrate, env=env, capture_output=True, check=True, timeout=120)


def _pair_a_device(env: dict[str, str]) -> None:
    """Write a device with the key ``DEVICE_KEY`` in the database of ``env``: the event stream requires one."""
    code = (
        "from marmotte.nest.models import Person; from marmotte.nest.utils.codes import hash_token; "
        "from marmotte.phones.models import Phone; person = Person.objects.create(name='Parent A'); "
        f"Phone.objects.create(name='iPhone', person=person, key_hash=hash_token('{DEVICE_KEY}'))"
    )
    shell = [sys.executable, "-m", "django", "shell", "--verbosity=0", "-c", code]
    subprocess.run(shell, env=env, capture_output=True, check=True, timeout=120)


def _answers(port: int, path: str) -> bool:
    """Whether the server on ``port`` answers ``GET path`` with a success."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        return connection.getresponse().status == 200
    except OSError:
        return False
    finally:
        connection.close()


def _wait_until_ready(process: subprocess.Popen[bytes], port: int, log: Path) -> None:
    """Wait for the server to answer, ``START_TIMEOUT_S`` at most; fail with its log if it stopped or never answered."""
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        assert process.poll() is None, log.read_text(encoding="utf-8")
        if _answers(port, "/api/health"):
            return
        time.sleep(0.1)
    raise AssertionError(f"The server did not answer in {START_TIMEOUT_S} s: " + log.read_text(encoding="utf-8"))


def _hold_events(port: int, first_line: list[bytes], opened: threading.Event) -> None:
    """Open the event stream, keep its first line, then read until the server closes the connection."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=CONNECTION_TIMEOUT_S)
    try:
        connection.request("GET", "/api/state/events", headers={"Cookie": f"marmotte-device={DEVICE_KEY}"})
        response = connection.getresponse()
        first_line.append(response.readline())
        opened.set()
        while response.readline():
            pass
    except OSError:
        pass
    finally:
        connection.close()
        # Whatever happened, the test must not wait for a connection that never opened.
        opened.set()


def _join_wrongly(port: int, address: str) -> int:
    """Send a wrong entry as nginx would for a device at ``address``; give the status."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=CONNECTION_TIMEOUT_S)
    body = {"nest_name": "Test burrow", "security_code": "x" * 8, "invitation_code": "222222", "device_name": "PC"}
    headers = {"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin", "X-Forwarded-For": address}
    try:
        connection.request("POST", "/api/pairing/join", json.dumps(body), headers)
        return connection.getresponse().status
    finally:
        connection.close()


class TestUvicorn:
    def test_forwarded_addresses_are_counted_apart(self, tmp_path: Path) -> None:
        """Behind nginx every request comes from 127.0.0.1: the forwarded address is the one that waits."""
        # GIVEN
        env = _env(tmp_path / "data")
        _migrate(env)
        port = _free_port()
        log = tmp_path / "uvicorn.log"
        command = [sys.executable, "-m", "uvicorn", "marmotte.asgi:application", "--port", str(port)]
        with log.open("wb") as log_file, subprocess.Popen(command, env=env, stderr=log_file) as process:
            try:
                _wait_until_ready(process, port, log)
                # WHEN
                first = [_join_wrongly(port, "192.168.1.50") for _ in range(6)]
                second = _join_wrongly(port, "192.168.1.51")
            finally:
                process.kill()
        # THEN
        assert first == [409] * 5 + [429], log.read_text(encoding="utf-8")
        assert second == 409

    def test_stops_quickly_with_an_open_sse_connection(self, tmp_path: Path) -> None:
        """Uvicorn runs the loop, streams the state, and stops within seconds even with a phone still connected."""
        # GIVEN
        env = _env(tmp_path / "data")
        _migrate(env)
        _pair_a_device(env)
        port = _free_port()
        log = tmp_path / "uvicorn.log"
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "marmotte.asgi:application",
            "--port",
            str(port),
            "--timeout-graceful-shutdown",
            "3",
        ]
        lock_path = tmp_path / "data" / "run" / "web.lock"
        first_line: list[bytes] = []
        opened = threading.Event()
        with log.open("wb") as log_file, subprocess.Popen(command, env=env, stderr=log_file) as process:
            try:
                _wait_until_ready(process, port, log)
                reader = threading.Thread(target=_hold_events, args=(port, first_line, opened), daemon=True)
                reader.start()
                assert opened.wait(timeout=CONNECTION_TIMEOUT_S), log.read_text(encoding="utf-8")
                probe = LoopLock(lock_path)
                loop_lock_taken = probe.acquire()
                probe.release()
                # WHEN
                stopping_since = time.monotonic()
                process.send_signal(signal.SIGTERM)
                try:
                    status = process.wait(timeout=STOP_LIMIT_S)
                except subprocess.TimeoutExpired:
                    pytest.fail(f"The server did not stop in {STOP_LIMIT_S} s: " + log.read_text(encoding="utf-8"))
                stopped_in_s = time.monotonic() - stopping_since
                reader.join(timeout=CONNECTION_TIMEOUT_S)
            finally:
                if process.poll() is None:
                    process.kill()
        # THEN
        text = log.read_text(encoding="utf-8")
        assert first_line, text
        assert first_line[0].startswith(b"data: {"), text
        assert loop_lock_taken is False, "the web loop did not hold its lock while the server ran"
        # Uvicorn ends, once everything is stopped, by raising the signal again: the status is the signal, not 0.
        assert status in (0, -signal.SIGTERM), text
        assert "Application shutdown complete" in text, text
        assert stopped_in_s < STOP_LIMIT_S
        assert not reader.is_alive(), "the server left the event stream open"
        free_again = LoopLock(lock_path)
        assert free_again.acquire() is True, "the web loop kept its lock after the server stopped"
        free_again.release()
