"""The name of the babyphone: kept on the address of the Pi, round after round.

The phones open the babyphone at ``sentinelle.<zone>``, and the Pi moves between networks (the box of the house, the
hotspot of a phone). The web service reads the addresses of the Pi every ``NAME_POLL_S`` seconds, and when the network
really changed it writes the ``A`` record of the name at Infomaniak (the ``AAAA`` one too on a network with a DNS64).
When the IPv4 address is a new one it also restarts go2rtc, which opens its UDP sockets at its start. A name that cannot
be written for ``NAME_FAILED_AFTER_S`` seconds is told to the parents, unless the resolver shows that the name already
gives the addresses of the Pi. The rules are in the design of lot 7 (« Le nom »).
"""

import asyncio
import logging
import socket
import time
from collections.abc import Awaitable
from collections.abc import Callable
from ipaddress import IPv6Network

from marmotte.common.local_address import read_ipv4
from marmotte.common.local_address import read_ipv6
from marmotte.common.log_limit import LogLimiter
from marmotte.naming.utils.dns64 import has_dns64
from marmotte.naming.utils.infomaniak import RECORD_TTL_S
from marmotte.naming.utils.infomaniak import DnsApi
from marmotte.naming.utils.infomaniak import DnsRecord
from marmotte.naming.utils.infomaniak import DnsRefused
from marmotte.naming.utils.infomaniak import DnsUnavailable
from marmotte.naming.utils.infomaniak import RecordType
from marmotte.naming.utils.resolve import resolve_name

logger = logging.getLogger(__name__)

NAME_POLL_S = 2.0
"""Seconds between two readings of the addresses of the Pi."""

RETRY_FIRST_S = 5.0
"""Seconds before the second attempt to write the name; each failure after it doubles the wait."""

RETRY_MAX_S = 60.0
"""The longest wait between two attempts to write the name."""

SYNC_TIMEOUT_S = 15.0
"""Seconds an attempt to write the name has, DNS64 test and calls to Infomaniak together, before it is a failure."""

NAME_FAILED_AFTER_S = 300.0
"""Seconds of failures in a row after which the parents are told that the name is not updated."""

RESOLVE_TIMEOUT_S = 5.0
"""Seconds the resolver has to say what the name gives; past them there is no answer."""

type Network = tuple[str | None, str | None, str | None]
"""What tells two networks apart: the IPv4 address, the first 64 bits of the IPv6 address (its network), and the whole
IPv6 address when the network has a DNS64 (it is published then, so its change is a change of the name). A box that
rotates the IPv6 address of the Pi inside its network is not a change of network."""


class NameWatcher:
    """Keeps the name ``source`` of the zone on the address of the Pi, round after round.

    One task runs ``tick`` every ``every_s`` seconds. A network is confirmed when it is read twice in a row (the first
    one of the start, once), and a confirmed one that is not the one before is a change: the name is written at once,
    and ``on_change`` is called (go2rtc is restarted) if it has an IPv4 address that the one before did not have. A
    write that fails (Infomaniak, the DNS64 test, the deadline of ``sync_timeout_s``) is tried again after 5, 10, 20,
    40, then 60 seconds. Once the failures have gone on for ``NAME_FAILED_AFTER_S`` seconds, each failed attempt asks
    ``resolve`` what ``host`` gives, and ``notify`` is called, once, when the answer lacks an address of the Pi.
    ``ipv4``, ``ipv6``, ``dns64``, ``resolve`` and ``monotonic`` are injected so that a test never waits.
    """

    name = "name watcher"
    """What the task that runs it calls it in its log."""
    every_s = NAME_POLL_S
    """Seconds between two rounds."""

    def __init__(
        self,
        dns: DnsApi,
        source: str,
        *,
        host: str,
        on_change: Callable[[], Awaitable[None]],
        notify: Callable[[], Awaitable[None]],
        ipv4: Callable[[], str | None] = read_ipv4,
        ipv6: Callable[[], str | None] = read_ipv6,
        dns64: Callable[[], Awaitable[bool]] = has_dns64,
        resolve: Callable[[str, socket.AddressFamily], Awaitable[set[str]]] = resolve_name,
        monotonic: Callable[[], float] = time.monotonic,
        sync_timeout_s: float = SYNC_TIMEOUT_S,
    ) -> None:
        self._dns = dns
        self.source = source
        """The name it keeps, relative to the zone (``sentinelle``)."""
        self.host = host
        """The full name, the one the phones resolve."""
        self._on_change = on_change
        self._notify = notify
        self._ipv4 = ipv4
        self._ipv6 = ipv6
        self._dns64 = dns64
        self._resolve = resolve
        self._monotonic = monotonic
        self._sync_timeout_s = sync_timeout_s
        self._limiter = LogLimiter(clock=monotonic)
        self.forget()

    def forget(self) -> None:
        """Start over: the next round is like the very first one, and an incident in progress is dropped."""
        self._previous: Network | None = None
        """The network of the last reading; ``None`` before the first round."""
        self._confirmed: Network | None = None
        """The network the name was last brought to (or is being); ``None`` before the first round."""
        self._dns64_known = False
        """Whether the last DNS64 test found one."""
        self._pending = False
        """Whether the name still has to be written for ``_confirmed``."""
        self._retry_at = 0.0
        """The instant, on ``monotonic``, before which the name is not written again."""
        self._failures = 0
        """Failures in a row that double the wait before the next attempt, up to ``RETRY_MAX_S``."""
        self._failing_since: float | None = None
        """The instant of the first failure of the incident in progress; ``None`` when there is none."""
        self._told = False
        """Whether the incident in progress was told to the parents."""

    async def aclose(self) -> None:
        """Close the connections to the DNS API."""
        await self._dns.aclose()

    async def tick(self) -> None:
        """Run one round: read the addresses, follow a change of network, write the name, tell a long failure.

        A failure of Infomaniak, of the DNS64 test, of the resolver or of the deadline is counted and logged, and does
        not come out. Any other error does (a notification that cannot be queued): the caller logs it and goes on.
        """
        ipv4, ipv6 = self._ipv4(), self._ipv6()
        network = self._network(ipv4, ipv6)
        first_round = self._previous is None
        seen_twice = first_round or network == self._previous
        self._previous = network
        if not seen_twice or (ipv4 is None and ipv6 is None):
            return
        if network != self._confirmed:
            old = self._confirmed or (None, None, None)
            self._confirmed = network
            self._pending = True
            self._retry_at = 0.0
            # No IPv6 value in the log, on any network: the IPv6 network of a home identifies the household.
            ipv6_text = "changed" if network[1:] != old[1:] else "unchanged"
            logger.info("The network of the Pi is now IPv4 %s (was %s), IPv6 network %s", network[0], old[0], ipv6_text)
            # go2rtc has UDP on IPv4 only and its TCP listens on every address: an IPv6 change needs no restart.
            if not first_round and ipv4 is not None and ipv4 != old[0]:
                try:
                    await self._on_change()
                except Exception:
                    logger.exception("go2rtc could not be restarted for the new network")
        if self._pending and self._monotonic() >= self._retry_at:
            await self._write(ipv4, ipv6)
            await self._tell_long_failure(ipv4, ipv6)

    async def _tell_long_failure(self, ipv4: str | None, ipv6: str | None) -> None:
        """After an attempt to write: tell an incident that lasts, once, unless the name is right all the same."""
        if (
            self._failing_since is None  # the attempt succeeded
            or self._told
            or self._monotonic() - self._failing_since < NAME_FAILED_AFTER_S
        ):
            return
        # The addresses ``_write`` would publish, by family.
        expected: dict[socket.AddressFamily, str] = {}
        if ipv4 is not None:
            expected[socket.AF_INET] = ipv4
        if self._dns64_known and ipv6 is not None:
            expected[socket.AF_INET6] = ipv6
        if expected:
            try:
                async with asyncio.timeout(RESOLVE_TIMEOUT_S):
                    right = all(
                        [address in await self._resolve(self.host, family) for family, address in expected.items()]
                    )
            except OSError:  # no answer (no internet, the deadline): asked again after the next failed attempt
                return
            if right:
                if self._limiter.allow("name right"):
                    logger.warning("The name already gives the addresses of the Pi: the parents are not told")
                return
        await self._notify()
        self._told = True

    def _network(self, ipv4: str | None, ipv6: str | None) -> Network:
        """Return the network of the addresses read: see ``Network``."""
        prefix = None if ipv6 is None else str(IPv6Network((ipv6, 64), strict=False))
        return (ipv4, prefix, ipv6 if self._dns64_known else None)

    async def _write(self, ipv4: str | None, ipv6: str | None) -> None:
        """Bring the records of the name to the addresses read, within ``sync_timeout_s``; count a failure."""
        try:
            async with asyncio.timeout(self._sync_timeout_s):
                with_dns64 = await self._dns64()
                records = await self._dns.records(self.source)
                if ipv4 is not None:  # no IPv4 address on this network: the record of the last one stays
                    await self._align("A", ipv4, records)
                # A DNS64 network whose IPv6 address is not there yet (it often comes seconds after the IPv4):
                # the record stays.
                if ipv6 is not None or not with_dns64:
                    await self._align("AAAA", ipv6 if with_dns64 else None, records)
        except (DnsUnavailable, DnsRefused, OSError) as error:  # the deadline is a TimeoutError, an OSError
            self._fail(error)
            return
        self._dns64_known = with_dns64
        # Learning that the network has a DNS64 is not a change of network: the network is taken again with it.
        self._confirmed = self._network(ipv4, ipv6)
        self._pending = False
        self._failures = 0
        self._failing_since = None
        self._told = False

    async def _align(self, type: RecordType, target: str | None, records: list[DnsRecord]) -> None:
        """Make the records of ``type`` one record that gives ``target``, or none if ``target`` is ``None``."""
        found = [record for record in records if record.type == type]
        if target is not None:
            if not found:
                await self._dns.create(self.source, type, target)
            elif (found[0].target, found[0].ttl) != (target, RECORD_TTL_S):
                await self._dns.update(found[0].id, target)
            found = found[1:]
        for record in found:
            await self._dns.delete(record.id)

    def _fail(self, error: Exception) -> None:
        """Count a failed attempt: fix the wait before the next, start the incident, and log (once a minute)."""
        failed_at = self._monotonic()
        delay_s = min(RETRY_FIRST_S * 2**self._failures, RETRY_MAX_S)
        self._retry_at = failed_at + delay_s
        if delay_s < RETRY_MAX_S:  # the count stops at the cap: a failure that lasts for days never overflows it
            self._failures += 1
        if self._failing_since is None:
            self._failing_since = failed_at
        if self._limiter.allow(type(error).__name__):
            logger.warning("The name could not be written: %s: %s", type(error).__name__, error)
