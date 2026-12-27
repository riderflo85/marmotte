import asyncio
import socket
import ssl
from dataclasses import replace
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

from marmotte.common.enums import NotificationKind
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.naming.utils import certificate as certificate_module
from marmotte.naming.utils.certificate import CERTIFICATE_POLL_S
from marmotte.naming.utils.certificate import NOTICE_EVERY
from marmotte.naming.utils.certificate import Certificate
from marmotte.naming.utils.certificate import CertificateStatus
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.naming.utils.certificate import judge_certificate
from marmotte.naming.utils.certificate import make_certificate_watcher
from marmotte.naming.utils.certificate import read_served_certificate
from marmotte.naming.utils.certificate import read_simulated_certificate
from marmotte.notifications.models import Notification
from marmotte.status.tests.fakes import FakeBootClock

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
"""The moment of the tests, on the clock of the day."""
HOST = "marmotte.example"
"""The name of the babyphone in the tests."""


def _certificate(*, days_left: float, lifetime_days: int = 64, now: datetime = NOW) -> Certificate:
    """A certificate of ``lifetime_days`` days that ends ``days_left`` days after ``now``."""
    not_after = now + timedelta(days=days_left)
    return Certificate(not_before=not_after - timedelta(days=lifetime_days), not_after=not_after)


class TestJudgeCertificate:
    @pytest.mark.parametrize(
        ("lifetime_days", "days_left", "late"),
        [(90, 19, False), (90, 17, True), (64, 13, False), (64, 12, True), (45, 10, False), (45, 8, True)],
    )
    def test_late_below_a_fifth_of_the_lifetime(self, lifetime_days: int, days_left: int, late: bool) -> None:
        """The renewal is late when less than a fifth of the lifetime is left, whatever the lifetime."""
        # GIVEN
        certificate = _certificate(days_left=days_left, lifetime_days=lifetime_days)
        # WHEN
        status = judge_certificate(certificate, NOW)
        # THEN
        assert status == CertificateStatus(expires_in_days=days_left, renewal_late=late)

    def test_days_are_rounded_down(self) -> None:
        """Five days and 23 hours left are 5 days, and the renewal is late for a certificate of 64 days."""
        # GIVEN
        certificate = _certificate(days_left=5 + 23 / 24)
        # WHEN
        status = judge_certificate(certificate, NOW)
        # THEN
        assert status == CertificateStatus(expires_in_days=5, renewal_late=True)

    def test_none_is_unknown(self) -> None:
        """A certificate that could not be read says nothing: no days, no lateness."""
        # WHEN / THEN
        assert judge_certificate(None, NOW) == CertificateStatus(expires_in_days=None, renewal_late=False)

    def test_before_its_start_is_unknown(self) -> None:
        """A Pi that starts with a wrong clock, before the start of the certificate, does not know: nothing is said."""
        # GIVEN
        certificate = _certificate(days_left=64, now=NOW + timedelta(days=3))
        # WHEN
        status = judge_certificate(certificate, NOW)
        # THEN
        assert status == CertificateStatus(expires_in_days=None, renewal_late=False)

    @pytest.mark.parametrize("past", [timedelta(0), timedelta(days=5)])
    def test_expired_is_zero_days_and_late(self, past: timedelta) -> None:
        """A certificate past its end has no day left, and its renewal is late."""
        # GIVEN
        certificate = _certificate(days_left=0, now=NOW - past)
        # WHEN
        status = judge_certificate(certificate, NOW)
        # THEN
        assert status == CertificateStatus(expires_in_days=0, renewal_late=True)


def _write_expired_certificate(folder: Path) -> tuple[Path, Path, Certificate]:
    """Write a self-signed certificate that ended long ago, and its key, in ``folder``; return their paths and it."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    expired = Certificate(not_before=datetime(2025, 1, 1, tzinfo=UTC), not_after=datetime(2025, 3, 6, tzinfo=UTC))
    built = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(expired.not_before)
        .not_valid_after(expired.not_after)
        .sign(key, hashes.SHA256())
    )
    certificate_path = folder / "certificate.pem"
    key_path = folder / "key.pem"
    certificate_path.write_bytes(built.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return certificate_path, key_path, expired


async def _hold_the_connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Keep a connection open until the client leaves, and say nothing."""
    await reader.read()
    writer.close()


class TestReadServedCertificate:
    def test_reads_an_expired_certificate(self, tmp_path: Path) -> None:
        """The certificate that a local server presents is read as it is, without any check: an expired one too."""
        # GIVEN
        certificate_path, key_path, expired = _write_expired_certificate(tmp_path)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate_path, key_path)

        async def scenario() -> Certificate | None:
            server = await asyncio.start_server(_hold_the_connection, "127.0.0.1", 0, ssl=context)
            async with server:
                port = server.sockets[0].getsockname()[1]
                return await read_served_certificate(HOST, port)

        # WHEN
        read = asyncio.run(scenario())
        # THEN
        assert read == expired

    def test_nothing_listening_is_none(self) -> None:
        """Without a server at the port, there is no certificate to read, and no error."""
        # GIVEN
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        # WHEN
        read = asyncio.run(read_served_certificate(HOST, port))
        # THEN
        assert read is None

    def test_silent_server_is_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A server that accepts the connection and never answers the handshake gives none, after the delay."""
        # GIVEN
        monkeypatch.setattr(certificate_module, "CERTIFICATE_TIMEOUT_S", 0.2)

        async def scenario() -> Certificate | None:
            server = await asyncio.start_server(_hold_the_connection, "127.0.0.1", 0)
            async with server:
                port = server.sockets[0].getsockname()[1]
                return await read_served_certificate(HOST, port)

        # WHEN
        read = asyncio.run(asyncio.wait_for(scenario(), 15.0))
        # THEN
        assert read is None


class TestReadSimulatedCertificate:
    def test_ends_in_the_days_of_the_simulation(self, tmp_path: Path) -> None:
        """The simulated certificate lasts 64 days, and ends a minute after the days of the simulation file."""
        # GIVEN
        write_simulation(tmp_path, replace(read_simulation(tmp_path), certificate_days=5))
        # WHEN
        read = read_simulated_certificate(tmp_path, NOW)
        # THEN
        not_after = NOW + timedelta(days=5, minutes=1)
        assert read == Certificate(not_before=not_after - timedelta(days=64), not_after=not_after)

    def test_zero_days_is_expired(self, tmp_path: Path) -> None:
        """With 0 days the simulated certificate ends now: it is expired, with no minute of grace."""
        # GIVEN
        write_simulation(tmp_path, replace(read_simulation(tmp_path), certificate_days=0))
        # WHEN
        read = read_simulated_certificate(tmp_path, NOW)
        # THEN
        assert read == Certificate(not_before=NOW - timedelta(days=64), not_after=NOW)

    def test_none_is_no_certificate(self, tmp_path: Path) -> None:
        """Without days in the simulation file, there is no certificate."""
        # WHEN / THEN
        assert read_simulated_certificate(tmp_path, NOW) is None


class Bench:
    """A watcher on a certificate that the test sets, with its boot clock and its clock of the day."""

    def __init__(self, certificate: Certificate | None, *, uptime_s: float = 1000.0) -> None:
        self.certificate = certificate
        """What the server presents now."""
        self.now = NOW
        """The clock of the day."""
        self.boot = FakeBootClock(uptime_s=uptime_s)
        self.watcher = self.new_watcher()

    async def _read(self) -> Certificate | None:
        return self.certificate

    def new_watcher(self) -> CertificateWatcher:
        """A watcher that knows nothing, as after a restart of the web service."""
        return CertificateWatcher(self._read, self.boot, now=lambda: self.now)

    def tick(self, watcher: CertificateWatcher | None = None) -> CertificateStatus:
        """Run a round of ``watcher`` (the one of the bench by default), and return what it says."""
        used = self.watcher if watcher is None else watcher
        asyncio.run(used.tick())
        return used.status()


def _kinds() -> list[str]:
    """The kinds of the notifications in the queue, oldest first."""
    return list(Notification.objects.order_by("created_at", "kind").values_list("kind", flat=True))


@pytest.mark.django_db(transaction=True)
class TestCertificateWatcher:
    def test_keeps_the_end_of_the_last_reading(self) -> None:
        """The end is the one of the last round, even in the quiet time; forgotten with the rest."""
        # GIVEN
        bench = Bench(_certificate(days_left=60), uptime_s=1.0)
        before = bench.watcher.not_after()
        # WHEN
        bench.tick()
        read = bench.watcher.not_after()
        bench.watcher.forget()
        # THEN
        assert before is None
        assert bench.certificate is not None
        assert read == bench.certificate.not_after
        assert bench.watcher.not_after() is None

    @pytest.mark.parametrize(
        ("uptime_s", "late", "kinds"),
        [(899.0, False, []), (900.0, True, [NotificationKind.CERTIFICATE_LATE])],
    )
    def test_quiet_for_15_minutes_after_the_boot(self, uptime_s: float, late: bool, kinds: list[str]) -> None:
        """Right after the boot the days are given, but the renewal is not said late and nothing is sent."""
        # GIVEN
        bench = Bench(_certificate(days_left=10), uptime_s=uptime_s)
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus(expires_in_days=10, renewal_late=late)
        assert _kinds() == kinds

    def test_one_notice_a_week(self) -> None:
        """A late renewal is told once, even to a watcher that starts again, and again a week later."""
        # GIVEN
        bench = Bench(_certificate(days_left=10))
        # WHEN
        bench.tick()
        bench.tick()
        after_two_rounds = _kinds()
        bench.tick(bench.new_watcher())
        after_a_restart = _kinds()
        bench.now += NOTICE_EVERY
        bench.tick()
        # THEN
        assert after_two_rounds == [NotificationKind.CERTIFICATE_LATE]
        assert after_a_restart == [NotificationKind.CERTIFICATE_LATE]
        assert _kinds() == [NotificationKind.CERTIFICATE_LATE, NotificationKind.CERTIFICATE_LATE]

    def test_expired_is_told_even_after_a_late_notice(self) -> None:
        """The notice of an expired certificate is not held back by the one of a late renewal, sent the day before."""
        # GIVEN
        bench = Bench(_certificate(days_left=1))
        bench.tick()
        bench.now += timedelta(days=1)
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus(expires_in_days=0, renewal_late=True)
        assert _kinds() == [NotificationKind.CERTIFICATE_LATE, NotificationKind.CERTIFICATE_EXPIRED]

    def test_a_few_hours_left_is_late_not_expired(self) -> None:
        """A certificate that ends in a few hours is late: only a certificate past its end is expired."""
        # GIVEN
        bench = Bench(_certificate(days_left=0.2))
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus(expires_in_days=0, renewal_late=True)
        assert _kinds() == [NotificationKind.CERTIFICATE_LATE]

    def test_healthy_certificate_says_nothing(self) -> None:
        """A certificate with most of its life left is given in days, not late, and nothing is sent."""
        # GIVEN
        bench = Bench(_certificate(days_left=40))
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus(expires_in_days=40, renewal_late=False)
        assert _kinds() == []

    def test_unreadable_certificate_says_nothing(self) -> None:
        """A certificate that cannot be read is unknown, and nothing is sent."""
        # GIVEN
        bench = Bench(None)
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus()
        assert _kinds() == []

    def test_before_its_start_says_nothing(self) -> None:
        """A certificate that starts in the future (wrong clock of the Pi) is unknown, even after the quiet time."""
        # GIVEN
        bench = Bench(_certificate(days_left=64, now=NOW + timedelta(days=3)))
        # WHEN
        status = bench.tick()
        # THEN
        assert status == CertificateStatus()
        assert _kinds() == []

    def test_forget_is_unknown(self) -> None:
        """A watcher that forgets (another web service runs the loop) falls back to unknown."""
        # GIVEN
        bench = Bench(_certificate(days_left=40))
        bench.tick()
        # WHEN
        bench.watcher.forget()
        # THEN
        assert bench.watcher.status() == CertificateStatus()


class TestMakeCertificateWatcher:
    def test_simulation_reads_the_simulation_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """In simulation the watcher follows the days of the simulation file, every second, without a quiet time."""
        # GIVEN
        monkeypatch.setattr(certificate_module, "notify_certificate", lambda kind, now: True)
        write_simulation(tmp_path, replace(read_simulation(tmp_path), certificate_days=0))
        # WHEN
        watcher = make_certificate_watcher(True, tmp_path, "http://localhost:8000", FakeBootClock(uptime_s=0.0))
        # THEN
        assert watcher is not None
        assert watcher.every_s == 1.0
        asyncio.run(watcher.tick())
        assert watcher.status() == CertificateStatus(expires_in_days=0, renewal_late=True)

    @pytest.mark.parametrize(("days", "late"), [(1, True), (5, True), (13, False)])
    def test_simulation_shows_the_days_asked(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, days: int, late: bool
    ) -> None:
        """With the real clock, a few moments pass between the reading and the judgement: the days are still whole."""
        # GIVEN
        monkeypatch.setattr(certificate_module, "notify_certificate", lambda kind, now: True)
        write_simulation(tmp_path, replace(read_simulation(tmp_path), certificate_days=days))
        watcher = make_certificate_watcher(True, tmp_path, "http://localhost:8000", FakeBootClock(uptime_s=0.0))
        assert watcher is not None
        # WHEN
        asyncio.run(watcher.tick())
        # THEN
        assert watcher.status() == CertificateStatus(expires_in_days=days, renewal_late=late)

    @pytest.mark.parametrize(
        ("app_url", "port"), [("https://marmotte.example", 443), ("https://marmotte.example:8443", 8443)]
    )
    def test_https_reads_the_certificate_served_at_the_address(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app_url: str, port: int
    ) -> None:
        """With an address in https the watcher reads what is served for its name, at its port or at 443."""
        # GIVEN
        asked: list[tuple[str, int]] = []

        async def fake_read(host: str, port: int = 443) -> Certificate | None:
            asked.append((host, port))
            return None

        monkeypatch.setattr(certificate_module, "read_served_certificate", fake_read)
        # WHEN
        watcher = make_certificate_watcher(False, tmp_path, app_url, FakeBootClock())
        # THEN
        assert watcher is not None
        assert watcher.every_s == CERTIFICATE_POLL_S
        asyncio.run(watcher.tick())
        assert asked == [(HOST, port)]

    def test_http_has_no_certificate_to_watch(self, tmp_path: Path) -> None:
        """With an address in http (the PC) nothing serves a certificate: there is no watcher."""
        # WHEN / THEN
        assert make_certificate_watcher(False, tmp_path, "http://localhost:8000", FakeBootClock()) is None
