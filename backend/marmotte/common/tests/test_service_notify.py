import logging
import socket
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from marmotte.base.tests.linux_only import needs_linux
from marmotte.common.service_notify import ServiceNotifier


@pytest.fixture
def server() -> Iterator[tuple[socket.socket, str]]:
    """The socket systemd would listen on, with its address. In /tmp: a Mac limits the path to 104 characters."""
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as folder,
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock,
    ):
        address = str(Path(folder) / "notify")
        sock.bind(address)
        sock.setblocking(False)
        yield sock, address


def _received(sock: socket.socket) -> list[bytes]:
    """Every message waiting on ``sock``."""
    messages: list[bytes] = []
    while True:
        try:
            messages.append(sock.recv(64))
        except BlockingIOError:
            return messages


class TestServiceNotifier:
    def test_ready_then_alive_reach_the_socket(
        self, server: tuple[socket.socket, str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The address of ``NOTIFY_SOCKET`` receives ``READY=1``, then ``WATCHDOG=1``."""
        # GIVEN
        sock, address = server
        monkeypatch.setenv("NOTIFY_SOCKET", address)
        notifier = ServiceNotifier.from_environment()
        # WHEN
        notifier.ready()
        notifier.alive()
        # THEN
        assert _received(sock) == [b"READY=1", b"WATCHDOG=1"]

    def test_stopping_reaches_the_socket(self, server: tuple[socket.socket, str]) -> None:
        """``stopping`` sends ``STOPPING=1``, and nothing else."""
        # GIVEN
        sock, address = server
        # WHEN
        ServiceNotifier(address).stopping()
        # THEN
        assert _received(sock) == [b"STOPPING=1"]

    def test_only_the_signs_sent_once_wait_for_a_full_queue(
        self, server: tuple[socket.socket, str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``READY=1`` and ``STOPPING=1`` wait one second at most for a full queue; a sign of life never waits."""
        # GIVEN
        _, address = server
        timeouts: list[float | None] = []
        real_sendto = socket.socket.sendto

        def spy(sock: socket.socket, data: bytes, to: str) -> int:
            timeouts.append(sock.gettimeout())
            return real_sendto(sock, data, to)

        monkeypatch.setattr(socket.socket, "sendto", spy)
        # WHEN
        notifier = ServiceNotifier(address)
        notifier.ready()
        notifier.alive()
        notifier.stopping()
        # THEN
        assert timeouts == [1.0, 0.0, 1.0]

    def test_alive_is_sent_once_a_second(self, server: tuple[socket.socket, str]) -> None:
        """A second sign of life leaves only once a second has passed since the last one sent."""
        # GIVEN
        sock, address = server
        now = [100.0]
        notifier = ServiceNotifier(address, lambda: now[0])
        notifier.alive()
        # WHEN
        now[0] = 100.9
        notifier.alive()
        early = _received(sock)
        now[0] = 101.0
        notifier.alive()
        # THEN
        assert early == [b"WATCHDOG=1"]
        assert _received(sock) == [b"WATCHDOG=1"]

    def test_nothing_without_a_socket(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Outside systemd there is no address: no socket is even opened."""
        # GIVEN
        monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
        notifier = ServiceNotifier.from_environment()

        def refuse(*args: object) -> socket.socket:
            raise AssertionError("no socket without an address")

        monkeypatch.setattr(socket, "socket", refuse)
        # WHEN / THEN
        notifier.ready()
        notifier.alive()

    def test_a_missing_socket_never_raises(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """A send that fails is logged once a minute, and never reaches the loop that called."""
        # GIVEN
        now = [0.0]
        notifier = ServiceNotifier(str(tmp_path / "gone"), lambda: now[0])
        # WHEN
        with caplog.at_level(logging.WARNING):
            notifier.ready()
            notifier.alive()
            first_minute = len(caplog.records)
            now[0] = 60.0
            notifier.alive()
        # THEN
        assert first_minute == 1
        assert len(caplog.records) == 2

    @needs_linux
    def test_at_sign_is_an_abstract_socket(self) -> None:
        """An address that starts with ``@`` names an abstract socket, which only Linux has."""
        # GIVEN
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.bind("")  # Linux picks a free abstract name
            name = sock.getsockname()[1:].decode()
            sock.setblocking(False)
            # WHEN
            ServiceNotifier(f"@{name}").ready()
            # THEN
            assert _received(sock) == [b"READY=1"]
