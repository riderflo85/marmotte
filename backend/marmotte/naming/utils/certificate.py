"""The certificate of the babyphone: the one that is really served, how long it has left, and what is told about it.

The web service reads, every ``CERTIFICATE_POLL_S`` seconds, the certificate that answers on its own port at
``127.0.0.1`` (Uvicorn, then nginx): a renewal that succeeded but that nothing loaded is seen too. The state shows the
days left and whether the renewal is late; a late renewal and an expired certificate are told by a notification, once a
week at most. The rules are in the design of lot 7 (« Le certificat »).
"""

import asyncio
import ssl
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from cryptography import x509
from django.db import transaction
from django.utils import timezone

from marmotte.common.boot import BootClock
from marmotte.common.enums import NotificationKind
from marmotte.common.simulation import read_simulation
from marmotte.notifications.models import Notification
from marmotte.notifications.utils.queue import enqueue

CERTIFICATE_POLL_S = 600.0
"""Seconds between two readings of the certificate that is served."""

CERTIFICATE_QUIET_S = 900.0
"""Seconds after the boot during which nothing is said: a Pi that stayed off for weeks renews first, and must not worry
the parents for nothing."""

CERTIFICATE_TIMEOUT_S = 5.0
"""Seconds given to the connection, the handshake included, before the certificate is taken for unreadable."""

LATE_DIVISOR = 5
"""The renewal is late when less than the lifetime of the certificate divided by this is left (a fifth). certbot
renews at a third: it has failed for days, or the Pi was not plugged in. Independent of the lifetime, which shrinks."""

NOTICE_EVERY = timedelta(days=7)
"""The least time between two notifications of the same kind."""

SIMULATED_LIFETIME = timedelta(days=64)
"""Lifetime of the simulated certificate, as the ones Let's Encrypt issues from 2027."""

SIMULATED_MARGIN = timedelta(minutes=1)
"""What the simulated certificate lasts beyond its whole days: the days are rounded down a moment after the reading, so
without it ``simulate certificate 5`` would show 4. Not added to 0, which is an expired certificate."""

SIMULATED_POLL_S = 1.0
"""Seconds between two readings of the simulated certificate: a change made with ``simulate`` shows at once."""


@dataclass(frozen=True)
class Certificate:
    """The dates of a certificate."""

    not_before: datetime
    """Start of its validity."""
    not_after: datetime
    """End of its validity."""


@dataclass(frozen=True)
class CertificateStatus:
    """What the state of the babyphone says about the certificate."""

    expires_in_days: int | None = None
    """Whole days left, rounded down, 0 once expired; ``None`` when not known."""
    renewal_late: bool = False
    """Whether less than a fifth of the lifetime is left."""


def judge_certificate(certificate: Certificate | None, now: datetime) -> CertificateStatus:
    """Return the days left of ``certificate`` at ``now`` and whether its renewal is late.

    Nothing is known without a certificate, or before its start: a Pi that starts with a wrong clock does not know the
    time, and says nothing rather than something false. An expired certificate has 0 days left and is late.
    """
    if certificate is None or now < certificate.not_before:
        return CertificateStatus()
    left = certificate.not_after - now
    if left <= timedelta(0):
        return CertificateStatus(expires_in_days=0, renewal_late=True)
    lifetime = certificate.not_after - certificate.not_before
    return CertificateStatus(expires_in_days=left.days, renewal_late=left < lifetime / LATE_DIVISOR)


async def read_served_certificate(host: str, port: int = 443) -> Certificate | None:
    """Read the certificate served at ``127.0.0.1:port`` for the name ``host``; ``None`` if it cannot be read.

    Nothing listening, a handshake that fails or hangs (``CERTIFICATE_TIMEOUT_S``), an answer that is not a certificate:
    all give ``None``.
    """
    # The certificate is not checked on purpose: an expired one must be read, that is what is looked for here.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        async with asyncio.timeout(CERTIFICATE_TIMEOUT_S):
            _reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=context, server_hostname=host)
        try:
            ssl_object = writer.get_extra_info("ssl_object")
            if ssl_object is None:
                return None
            der = ssl_object.getpeercert(binary_form=True)
        finally:
            writer.transport.abort()  # only the certificate is wanted: no wait for the end of the TLS session
        if der is None:
            return None
        parsed = x509.load_der_x509_certificate(der)
    except OSError, ValueError:  # a timeout is an OSError
        return None
    return Certificate(not_before=parsed.not_valid_before_utc, not_after=parsed.not_valid_after_utc)


def read_simulated_certificate(run_dir: Path, now: datetime) -> Certificate | None:
    """Return the simulated certificate: ``SIMULATED_LIFETIME`` long, ending in the days of the simulation file.

    It ends ``SIMULATED_MARGIN`` after the days, so that the watcher shows them whole; 0 days is an expired certificate.
    ``None`` when the file simulates none (``simulate certificate none``).
    """
    days = read_simulation(run_dir).certificate_days
    if days is None:
        return None
    not_after = now if days == 0 else now + timedelta(days=days) + SIMULATED_MARGIN
    return Certificate(not_before=not_after - SIMULATED_LIFETIME, not_after=not_after)


def notify_certificate(kind: NotificationKind, now: datetime) -> bool:
    """Queue a notification of ``kind`` for the parents, unless one of this kind was made less than a week ago.

    The queue keeps its notifications 7 days, so a restart of the web service does not make it say it again. Return
    whether one was queued.
    """
    with transaction.atomic():
        if Notification.objects.filter(kind=kind, created_at__gt=now - NOTICE_EVERY).exists():
            return False
        enqueue(kind, now, now=now)
    return True


class CertificateWatcher:
    """Follows the certificate that is served, round after round.

    One task runs ``tick`` every ``every_s`` seconds; ``status`` may be read from any thread (it reads one attribute).
    ``read`` gives the certificate, ``boot_clock`` the time since the boot, and ``now`` the time of the day: they are
    injected so that a test never waits. During the first ``quiet_s`` seconds after the boot the days are given, but the
    renewal is not said late and nothing is notified.
    """

    name = "certificate watcher"
    """What the task that runs it calls it in its log."""

    def __init__(
        self,
        read: Callable[[], Awaitable[Certificate | None]],
        boot_clock: BootClock,
        *,
        now: Callable[[], datetime] = timezone.now,
        quiet_s: float = CERTIFICATE_QUIET_S,
        every_s: float = CERTIFICATE_POLL_S,
    ) -> None:
        self._read = read
        self._boot_clock = boot_clock
        self._now = now
        self._quiet_s = quiet_s
        self.every_s = every_s
        """Seconds between two rounds."""
        self._status = CertificateStatus()
        self._not_after: datetime | None = None

    def not_after(self) -> datetime | None:
        """Return the end of the certificate of the last reading; ``None`` before the first, or if unreadable."""
        return self._not_after

    def status(self) -> CertificateStatus:
        """Return what the last round saw; unknown before the first. No reading of the certificate."""
        return self._status

    def forget(self) -> None:
        """Forget everything and fall back to unknown: for a web service that does not run the loop (any more)."""
        self._status = CertificateStatus()
        self._not_after = None

    async def aclose(self) -> None:
        """Nothing to close: the connection of a reading is closed with it."""

    async def tick(self) -> None:
        """Run one round: read the certificate, judge it, and tell the parents if it is expired or its renewal late.

        A failure to write the notification comes out: the caller logs it and goes on.
        """
        certificate = await self._read()
        self._not_after = None if certificate is None else certificate.not_after
        now = self._now()
        status = judge_certificate(certificate, now)
        if self._boot_clock.read().uptime_s < self._quiet_s:
            self._status = CertificateStatus(status.expires_in_days)
            return
        self._status = status
        # Past its end, not "no day left": a certificate that ends in a few hours is late, not yet expired.
        if certificate is not None and now >= certificate.not_after:
            await sync_to_async(notify_certificate)(NotificationKind.CERTIFICATE_EXPIRED, now)
        elif status.renewal_late:
            await sync_to_async(notify_certificate)(NotificationKind.CERTIFICATE_LATE, now)


def make_certificate_watcher(
    simulation: bool, run_dir: Path, app_url: str, boot_clock: BootClock
) -> CertificateWatcher | None:
    """Return the watcher of the certificate: the simulated one in simulation, else the one of the address ``app_url``.

    Outside simulation only an address in ``https`` has a certificate to watch: its name and its port (443 without
    one) are the ones read. ``None`` for any other address (the PC, where nothing serves a certificate).
    """
    if simulation:

        async def read_simulated() -> Certificate | None:
            return read_simulated_certificate(run_dir, timezone.now())

        return CertificateWatcher(read_simulated, boot_clock, quiet_s=0, every_s=SIMULATED_POLL_S)
    address = urlsplit(app_url)
    if address.scheme != "https" or address.hostname is None:
        return None
    return CertificateWatcher(partial(read_served_certificate, address.hostname, address.port or 443), boot_clock)
