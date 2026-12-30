import base64
import os
import socket
import ssl
import threading
import time
from collections.abc import Callable
from collections.abc import Iterator
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from django.conf import settings
from urllib3.connection import HTTPSConnection
from urllib3.exceptions import ConnectTimeoutError

from marmotte.notifications.models import Urgency
from marmotte.notifications.utils import push
from marmotte.notifications.utils import push_connection
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import PywebpushSender
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.push_connection import PushConnection
from marmotte.notifications.utils.vapid import load_or_create_vapid_key

HOST = "web.push.apple.com"
"""Host of the push service that the local server stands for."""
MESSAGE = PushMessage(payload="{}", urgency=Urgency.HIGH, ttl_s=600, topic="topic")
"""Any message: only its arrival counts."""


def _address(family: socket.AddressFamily, ip: str, port: int = 443) -> tuple[object, ...]:
    """Return an address as ``getaddrinfo`` gives it."""
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))


def _write_certificate(folder: Path, host: str = HOST) -> Path:
    """Write a certificate for ``host``, signed by itself, and its key in one file; return its path."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    path = folder / "push-service.pem"
    path.write_bytes(
        certificate.public_bytes(serialization.Encoding.PEM)
        + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return path


class LocalPushService:
    """A push service on this machine, over TLS, that takes ``handshake_delay_s`` to negotiate and answers 201."""

    def __init__(self, certificate: Path) -> None:
        self.handshake_delay_s = 0.0
        self.requests: list[bytes] = []
        self.done = threading.Event()
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._context.load_cert_chain(certificate)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        threading.Thread(target=self._serve_one, daemon=True).start()

    def _serve_one(self) -> None:
        try:
            raw, _ = self._listener.accept()
            with raw:
                time.sleep(self.handshake_delay_s)
                with self._context.wrap_socket(raw, server_side=True) as connection:
                    connection.settimeout(1)
                    request = connection.recv(4096)
                    if request:
                        self.requests.append(request)
                        connection.sendall(b"HTTP/1.1 201 Created\r\nContent-Length: 0\r\n\r\n")
        except OSError:  # The client gave up: nothing more to receive.
            pass
        finally:
            self.done.set()

    def close(self) -> None:
        self._listener.close()


@pytest.fixture
def service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[LocalPushService]:
    """A local push service, whose certificate requests trusts: for ``HOST``, or the host given by the test."""
    certificate = _write_certificate(tmp_path, getattr(request, "param", HOST))
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(certificate))
    service = LocalPushService(certificate)
    yield service
    service.close()


@pytest.fixture
def send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], SendResult]:
    """Send ``MESSAGE`` to a phone of ``HOST`` with the real sender."""
    monkeypatch.setattr(push_connection, "_slow_addresses", {})
    point = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )
    p256dh, auth = (base64.urlsafe_b64encode(data).rstrip(b"=").decode() for data in (point, os.urandom(16)))
    sender = PywebpushSender(load_or_create_vapid_key(tmp_path), settings.APP_URL)
    return lambda: sender.send(PushTarget(f"https://{HOST}/device", p256dh, auth), MESSAGE)


class TestSendOverPushConnection:
    def test_a_message_goes_through(
        self, service: LocalPushService, send: Callable[[], SendResult], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A push service that answers in time takes the message."""
        # GIVEN
        addresses = [_address(socket.AF_INET, "127.0.0.1", service.port)]
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: addresses)
        # WHEN
        result = send()
        # THEN
        assert result.outcome == SendOutcome.SENT, result.error
        assert len(service.requests) == 1

    def test_a_late_connection_sends_nothing(
        self, service: LocalPushService, send: Callable[[], SendResult], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The name, then TLS, each take less than the limit but more together: the message does not leave."""
        # GIVEN
        monkeypatch.setattr(push, "CONNECTION_TIMEOUT_S", 2.0)

        def slow_getaddrinfo(*_: object, **__: object) -> list[tuple[object, ...]]:
            time.sleep(1.2)
            return [_address(socket.AF_INET, "127.0.0.1", service.port)]

        monkeypatch.setattr(socket, "getaddrinfo", slow_getaddrinfo)
        service.handshake_delay_s = 1.2
        # WHEN
        result = send()
        # THEN
        assert result.outcome == SendOutcome.RETRY
        assert result.error == f"ConnectTimeout ({HOST})"
        assert service.done.wait(3)
        assert service.requests == []

    @pytest.mark.parametrize("service", ["other.example"], indirect=True)
    def test_a_server_with_another_name_gets_nothing(
        self, service: LocalPushService, send: Callable[[], SendResult], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The certificate is still checked against the host of the phone's address."""
        # GIVEN
        addresses = [_address(socket.AF_INET, "127.0.0.1", service.port)]
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: addresses)
        # WHEN
        result = send()
        # THEN
        assert result.error == f"SSLError ({HOST})"
        assert service.done.wait(3)
        assert service.requests == []


class FakeNetwork:
    """Stands for the sockets and the clock: ``dead`` addresses never answer, the others connect at once."""

    def __init__(self, addresses: list[tuple[object, ...]], dead: set[str], resolution_s: float = 0.0) -> None:
        self.now = 100.0
        self.resolutions = 0
        self.missing_family: socket.AddressFamily | None = None
        self.tried: list[str] = []
        self.sockets: list[FakeSocket] = []
        self._addresses = addresses
        self.dead = dead
        self.resolution_s = resolution_s

    def getaddrinfo(self, *_: object, **__: object) -> list[tuple[object, ...]]:
        self.now += self.resolution_s
        self.resolutions += 1
        return self._addresses

    def socket(self, family: socket.AddressFamily, *_: object) -> FakeSocket:
        if family == self.missing_family:
            raise OSError("Address family not supported by protocol")
        self.sockets.append(FakeSocket(self))
        return self.sockets[-1]

    def connect(self, ip: str, timeout: float) -> None:
        self.tried.append(ip)
        if ip in self.dead:
            self.now += timeout
            raise TimeoutError("timed out")


class FakeSocket:
    """A socket of ``FakeNetwork``: keeps its timeout, and whether it was closed."""

    def __init__(self, network: FakeNetwork) -> None:
        self.timeout = 0.0
        self.closed = False
        self._network = network

    def setsockopt(self, *_: object) -> None:
        """Take any option."""

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def connect(self, address: tuple[str, int]) -> None:
        self._network.connect(address[0], self.timeout)

    def close(self) -> None:
        self.closed = True


V6 = [_address(socket.AF_INET6, f"2001:db8::{number}") for number in range(1, 9)]
"""The IPv6 addresses of a push service: 8, like Apple."""
V4 = [_address(socket.AF_INET, f"192.0.2.{number}") for number in range(1, 9)]
"""Its IPv4 addresses."""


def _plug(network: FakeNetwork, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``PushConnection`` go through ``network``, without TLS."""

    def connect_without_tls(connection: HTTPSConnection) -> None:
        connection.sock = connection._new_conn()

    monkeypatch.setattr(HTTPSConnection, "connect", connect_without_tls)
    monkeypatch.setattr(push_connection, "_slow_addresses", {})
    monkeypatch.setattr(push_connection.socket, "getaddrinfo", network.getaddrinfo)
    monkeypatch.setattr(push_connection.socket, "socket", network.socket)
    monkeypatch.setattr(push_connection.time, "monotonic", lambda: network.now)


def _connect() -> None:
    """Connect to ``HOST`` within 6 s."""
    PushConnection(HOST, 443, timeout=6.0).connect()


class TestPushConnection:
    def test_dead_ipv6_leaves_time_for_ipv4(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No IPv6 address answers: IPv4 is tried second, not after the eight of them, with the time left for TLS."""
        # GIVEN
        network = FakeNetwork(V6 + V4, dead={f"2001:db8::{number}" for number in range(1, 9)})
        _plug(network, monkeypatch)
        # WHEN
        _connect()
        # THEN
        assert network.tried == ["2001:db8::1", "192.0.2.1"]
        dead, connected = network.sockets
        assert dead.closed
        assert not connected.closed
        assert connected.timeout == 4.0

    def test_an_ipv6_only_network_tries_its_other_addresses(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without IPv4 (hotspot of an iPhone), the next IPv6 address is tried."""
        # GIVEN
        network = FakeNetwork(V6, dead={"2001:db8::1"})
        _plug(network, monkeypatch)
        # WHEN
        _connect()
        # THEN
        assert network.tried == ["2001:db8::1", "2001:db8::2"]

    def test_a_system_without_ipv6_uses_ipv4(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An IPv6 socket cannot even be created: IPv4 is tried all the same."""
        # GIVEN
        network = FakeNetwork(V6 + V4, dead=set())
        network.missing_family = socket.AF_INET6
        _plug(network, monkeypatch)
        # WHEN
        _connect()
        # THEN
        assert network.tried == ["192.0.2.1"]

    def test_gives_up_at_the_limit(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No address answers: the connection fails at its limit, every socket closed."""
        # GIVEN
        network = FakeNetwork(V6, dead={f"2001:db8::{number}" for number in range(1, 9)})
        _plug(network, monkeypatch)
        # WHEN / THEN
        with pytest.raises(ConnectTimeoutError):
            _connect()
        assert network.now == 106.0
        assert all(sock.closed for sock in network.sockets)

    def test_a_connection_ready_too_late_is_closed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The machine froze between the connection and the message: nothing is sent, the socket is closed."""
        # GIVEN
        network = FakeNetwork(V4, dead=set())
        _plug(network, monkeypatch)

        def connect_then_freeze(connection: HTTPSConnection) -> None:
            connection.sock = connection._new_conn()
            network.now += 7.0

        monkeypatch.setattr(HTTPSConnection, "connect", connect_then_freeze)
        # WHEN / THEN
        with pytest.raises(ConnectTimeoutError):
            _connect()
        assert network.sockets[0].closed

    @pytest.mark.parametrize(
        ("resolution_s", "tried_late"),
        [
            pytest.param(7.0, [], id="dns-over-the-limit"),
            pytest.param(5.0, ["2001:db8::1"], id="dead-dns-server-and-dead-ipv6"),
        ],
    )
    def test_a_slow_dns_serves_the_next_try(
        self, resolution_s: float, tried_late: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The addresses found too late serve the next sends, to every phone: alerts leave even with a slow DNS."""
        # GIVEN
        dead = {f"2001:db8::{number}" for number in range(1, 9)}
        network = FakeNetwork(V6 + V4, dead, resolution_s)
        _plug(network, monkeypatch)
        with pytest.raises(ConnectTimeoutError):
            _connect()
        assert network.tried == tried_late
        network.tried.clear()
        # WHEN
        for _ in range(2):
            _connect()
        # THEN
        assert network.tried == ["2001:db8::1", "192.0.2.1"] * 2
        assert network.resolutions == 1

    def test_addresses_of_a_slow_dns_that_fail_are_forgotten(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The network changed since: the addresses kept no longer answer, and the next try asks the DNS again."""
        # GIVEN
        network = FakeNetwork(V4, set(), resolution_s=7.0)
        _plug(network, monkeypatch)
        with pytest.raises(ConnectTimeoutError):
            _connect()
        network.dead = {f"192.0.2.{number}" for number in range(1, 9)}
        with pytest.raises(ConnectTimeoutError):
            _connect()
        assert network.resolutions == 1
        network.dead, network.resolution_s = set(), 0.0
        # WHEN
        _connect()
        # THEN
        assert network.resolutions == 2

    def test_old_addresses_of_a_slow_dns_are_not_used(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Five minutes later, the DNS is asked again."""
        # GIVEN
        network = FakeNetwork(V4, set(), resolution_s=7.0)
        _plug(network, monkeypatch)
        with pytest.raises(ConnectTimeoutError):
            _connect()
        network.now += 301.0
        network.resolution_s = 0.0
        # WHEN
        _connect()
        # THEN
        assert network.resolutions == 2

    def test_a_single_address_gets_all_the_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Nothing else to try: a slow address is waited for until the limit, not for 2 s."""
        # GIVEN
        network = FakeNetwork(V4[:1], dead={"192.0.2.1"})
        _plug(network, monkeypatch)
        # WHEN / THEN
        with pytest.raises(ConnectTimeoutError):
            _connect()
        assert network.now == 106.0
