import asyncio
import logging
import socket

import pytest

from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import Go2rtcUnavailable
from marmotte.naming.tests.fakes import FakeDns
from marmotte.naming.utils import name_watch
from marmotte.naming.utils.infomaniak import RECORD_TTL_S
from marmotte.naming.utils.infomaniak import DnsRecord
from marmotte.naming.utils.infomaniak import DnsRefused
from marmotte.naming.utils.infomaniak import DnsUnavailable
from marmotte.naming.utils.infomaniak import RecordType
from marmotte.naming.utils.name_watch import SYNC_TIMEOUT_S
from marmotte.naming.utils.name_watch import NameWatcher

SOURCE = "sentinelle"
"""The name of the babyphone, relative to its zone."""
HOST = "sentinelle.marmotte.example"
"""The full name of the babyphone, the one that is resolved."""
START = 1000.0
"""The instant of the first round on the fake clock, in seconds."""
OLD = "192.168.1.10"
"""The IPv4 address of the Pi before a change."""
NEW = "192.168.1.20"
"""The IPv4 address of the Pi after a change."""
V6 = "2001:db8:1:2::10"
"""The IPv6 address of the Pi."""
V6_ROTATED = "2001:db8:1:2:abcd::99"
"""Another IPv6 address of the same network (the same first 64 bits): the box rotates the address of the Pi."""
V6_OTHER = "2001:db8:1:3::10"
"""An IPv6 address of another network than ``V6``."""


def _record(type: RecordType, target: str, record_id: int = 1, ttl: int = RECORD_TTL_S) -> DnsRecord:
    """A record of the name as the API holds it."""
    return DnsRecord(id=record_id, type=type, target=target, ttl=ttl)


class HangingDns(FakeDns):
    """A DNS API that never answers the read of the records: a slow Infomaniak."""

    async def records(self, source: str) -> list[DnsRecord]:
        self._enter("records", source)
        await asyncio.sleep(3600)  # the deadline of the round ends it
        return []


class HangingAaaaDns(FakeDns):
    """A DNS API that never answers the creation of an ``AAAA`` record while ``hangs`` is true: the ``A`` is written."""

    def __init__(self) -> None:
        super().__init__([])
        self.hangs = True
        """Whether the creation of an ``AAAA`` record hangs."""

    async def create(self, source: str, type: RecordType, target: str) -> None:
        if self.hangs and type == "AAAA":
            self._enter("create", source, type, target)
            await asyncio.sleep(3600)  # the deadline of the round ends it
        await super().create(source, type, target)


class Rig:
    """A name watcher with all its doubles, and what the tests read: the writes, the attempts, what was told.

    The test sets ``ipv4``, ``ipv6``, ``with_dns64`` and the errors between two rounds, and moves ``now``: no wait.
    """

    def __init__(
        self,
        ipv4: str | None = OLD,
        ipv6: str | None = None,
        *,
        stored: list[DnsRecord] | None = None,
        with_dns64: bool = False,
        dns: FakeDns | None = None,
        sync_timeout_s: float = SYNC_TIMEOUT_S,
    ) -> None:
        self.ipv4 = ipv4
        """The IPv4 address the watcher reads."""
        self.ipv6 = ipv6
        """The IPv6 address the watcher reads."""
        self.with_dns64 = with_dns64
        """What the DNS64 test answers."""
        self.dns64_error: Exception | None = None
        """An error the DNS64 test raises instead of answering."""
        self.restart_error: Exception | None = None
        """An error ``on_change`` raises after it is counted."""
        self.resolved: dict[socket.AddressFamily, set[str]] = {}
        """What the name resolves to, by family; nothing for a family that is not there."""
        self.resolve_error: Exception | None = None
        """An error the resolution raises instead of answering."""
        self.resolve_hangs = False
        """Whether the resolution never answers."""
        self.resolutions: list[float] = []
        """The instant of each resolution of the name, in seconds from ``START``."""
        self.now = START
        """The fake clock, in seconds."""
        self.attempts: list[float] = []
        """The instant of each attempt to write the name (each one asks the DNS64 first), in seconds from ``START``."""
        self.changes = 0
        """Calls to ``on_change``."""
        self.notices = 0
        """Calls to ``notify``."""
        self.dns = FakeDns([_record("A", OLD)] if stored is None else stored) if dns is None else dns
        self.watcher = NameWatcher(
            self.dns,
            SOURCE,
            host=HOST,
            on_change=self._on_change,
            notify=self._notify,
            ipv4=lambda: self.ipv4,
            ipv6=lambda: self.ipv6,
            dns64=self._dns64,
            resolve=self._resolve,
            monotonic=lambda: self.now,
            sync_timeout_s=sync_timeout_s,
        )

    async def _on_change(self) -> None:
        self.changes += 1
        if self.restart_error is not None:
            raise self.restart_error

    async def _notify(self) -> None:
        self.notices += 1

    async def _dns64(self) -> bool:
        self.attempts.append(self.now - START)
        if self.dns64_error is not None:
            raise self.dns64_error
        return self.with_dns64

    async def _resolve(self, host: str, family: socket.AddressFamily) -> set[str]:
        assert host == HOST
        self.resolutions.append(self.now - START)
        if self.resolve_hangs:
            await asyncio.sleep(3600)
        if self.resolve_error is not None:
            raise self.resolve_error
        return self.resolved.get(family, set())

    def tick(self, times: int = 1, *, step_s: float = 0.0) -> None:
        """Run ``times`` rounds, the clock moving ``step_s`` seconds after each."""

        async def scenario() -> None:
            for _ in range(times):
                await self.watcher.tick()
                self.now += step_s

        asyncio.run(scenario())

    def run_to(self, offset_s: int) -> None:
        """Run a round every second from now until ``START + offset_s`` included."""
        self.tick(int(START + offset_s - self.now) + 1, step_s=1.0)

    def held(self) -> list[tuple[str, str]]:
        """The records the DNS holds, as (type, target)."""
        return [(record.type, record.target) for record in self.dns.stored]


class TestNameWatcher:
    def test_first_network_is_checked_once(self) -> None:
        """At the start one reading is enough: the name is read once, right, and nothing is written nor restarted."""
        # GIVEN
        rig = Rig()
        # WHEN
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE)]
        assert rig.changes == 0

    def test_address_read_once_is_ignored(self) -> None:
        """An address that is read once and gone the next time is not a new network: nothing is asked."""
        # GIVEN
        rig = Rig()
        rig.tick()
        # WHEN
        rig.ipv4 = NEW
        rig.tick()
        rig.ipv4 = OLD
        rig.tick(3)
        # THEN
        assert rig.dns.calls == [("records", SOURCE)]
        assert rig.changes == 0

    def test_new_address_is_written_after_two_readings(self) -> None:
        """A new address read twice in a row is written to the name, and go2rtc is restarted once."""
        # GIVEN
        rig = Rig()
        rig.tick()
        rig.ipv4 = NEW
        # WHEN
        rig.tick()
        calls_after_one_reading = list(rig.dns.calls)
        rig.tick()
        # THEN
        assert calls_after_one_reading == [("records", SOURCE)]
        assert rig.dns.calls == [("records", SOURCE), ("records", SOURCE), ("update", "1", NEW)]
        assert rig.held() == [("A", NEW)]
        assert rig.changes == 1

    def test_network_arriving_later_corrects_the_name_and_tells_the_change(self) -> None:
        """A Pi that started without a network corrects the name when one arrives, and go2rtc is restarted."""
        # GIVEN
        rig = Rig(ipv4=None)
        rig.tick(3, step_s=2.0)
        # WHEN
        rig.ipv4 = NEW
        rig.tick(2, step_s=2.0)
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("update", "1", NEW)]
        assert rig.changes == 1

    def test_missing_record_is_created(self) -> None:
        """A name without an ``A`` record gets one."""
        # GIVEN
        rig = Rig(stored=[])
        # WHEN
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("create", SOURCE, "A", OLD)]
        assert rig.dns.stored == [_record("A", OLD)]

    def test_extra_records_are_deleted(self) -> None:
        """The first record is corrected and the others are deleted: the name ends with one record."""
        # GIVEN
        rig = Rig(stored=[_record("A", "192.168.1.99", 1), _record("A", OLD, 2), _record("A", NEW, 3)])
        # WHEN
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("update", "1", OLD), ("delete", "2"), ("delete", "3")]
        assert rig.dns.stored == [_record("A", OLD, 1)]

    def test_wrong_ttl_is_corrected(self) -> None:
        """A record with the right address and another TTL is corrected too."""
        # GIVEN
        rig = Rig(stored=[_record("A", OLD, ttl=3600)])
        # WHEN
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("update", "1", OLD)]
        assert rig.dns.stored == [_record("A", OLD)]

    def test_nothing_goes_out_while_the_address_stays(self) -> None:
        """While the network does not change, the DNS is asked once, at the start, and never again."""
        # GIVEN
        rig = Rig()
        # WHEN
        rig.tick(100, step_s=2.0)
        # THEN
        assert rig.dns.calls == [("records", SOURCE)]
        assert rig.attempts == [0.0]
        assert rig.changes == 0

    def test_no_address_asks_nothing(self) -> None:
        """Without any address (no network), nothing is asked of the DNS, and nothing is restarted."""
        # GIVEN
        rig = Rig(ipv4=None)
        # WHEN
        rig.tick(5, step_s=2.0)
        # THEN
        assert rig.dns.calls == []
        assert rig.attempts == []
        assert rig.changes == 0

    def test_missing_ipv4_leaves_the_a_record(self) -> None:
        """A network with an IPv6 address only does not touch the ``A`` record: only the ``AAAA`` is kept."""
        # GIVEN
        rig = Rig(ipv4=None, ipv6=V6, with_dns64=True)
        # WHEN
        rig.tick()
        # THEN
        assert rig.held() == [("A", OLD), ("AAAA", V6)]

    def test_dns64_publishes_the_ipv6(self) -> None:
        """On a network with a DNS64, the name gets the IPv6 address of the Pi as well."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=True, stored=[])
        # WHEN
        rig.tick()
        # THEN
        assert rig.held() == [("A", OLD), ("AAAA", V6)]

    def test_learning_dns64_is_not_a_change(self) -> None:
        """The whole IPv6 address that joins the network once a DNS64 is known is not a change: no restart, no write."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=True, stored=[])
        # WHEN
        rig.tick(5, step_s=2.0)
        # THEN
        assert rig.dns.calls == [
            ("records", SOURCE),
            ("create", SOURCE, "A", OLD),
            ("create", SOURCE, "AAAA", V6),
        ]
        assert rig.changes == 0

    def test_aaaa_is_removed_without_dns64(self) -> None:
        """Without a DNS64 the ``AAAA`` record is deleted: the IPv6 address of a home is never published."""
        # GIVEN
        rig = Rig(ipv6=V6, stored=[_record("A", OLD, 1), _record("AAAA", V6, 2)])
        # WHEN
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("delete", "2")]
        assert rig.held() == [("A", OLD)]

    def test_ipv6_arriving_after_ipv4_is_published(self) -> None:
        """An IPv6 address that arrives on a network with a DNS64 is written; go2rtc is not restarted for it."""
        # GIVEN
        rig = Rig(with_dns64=True)
        rig.tick()
        # WHEN
        rig.ipv6 = V6
        rig.tick(2)
        # THEN
        assert rig.held() == [("A", OLD), ("AAAA", V6)]
        assert rig.changes == 0

    def test_ipv6_missing_for_a_moment_keeps_the_aaaa(self) -> None:
        """On a DNS64 network the IPv6 address that comes after the IPv4 one does not cost the ``AAAA`` record."""
        # GIVEN
        held = [_record("A", OLD, 1), _record("AAAA", V6, 2)]
        rig = Rig(ipv6=V6, with_dns64=True, stored=list(held))
        rig.tick()
        # WHEN
        rig.ipv6 = None
        rig.tick(2)
        rig.ipv6 = V6
        rig.tick(2)
        # THEN
        assert [call for call in rig.dns.calls if call[0] == "delete"] == []
        assert rig.dns.stored == held
        assert rig.changes == 0

    @pytest.mark.parametrize(
        "steps",
        [
            pytest.param([(NEW, V6), (NEW, V6_OTHER)], id="ipv4-then-ipv6"),
            pytest.param([(NEW, None), (NEW, V6_OTHER)], id="ipv6-gone-then-back"),
            pytest.param([(NEW, V6)], id="ipv4-only-changes"),
        ],
    )
    def test_a_new_network_restarts_go2rtc_once(self, steps: list[tuple[str, str | None]]) -> None:
        """The addresses of a new network arrive one after the other: go2rtc is restarted once."""
        # GIVEN
        rig = Rig(ipv6=V6)
        rig.tick()
        # WHEN
        for ipv4, ipv6 in steps:
            rig.ipv4, rig.ipv6 = ipv4, ipv6
            rig.tick(2)
        # THEN
        assert rig.held()[0] == ("A", NEW)
        assert rig.changes == 1

    @pytest.mark.parametrize(
        ("with_dns64", "address"),
        [pytest.param(False, V6_OTHER, id="new-prefix"), pytest.param(True, V6_ROTATED, id="rotation-with-dns64")],
    )
    def test_ipv6_change_alone_corrects_the_name_only(self, with_dns64: bool, address: str) -> None:
        """A change of the IPv6 address alone brings the name up to date without a restart of go2rtc."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=with_dns64, stored=[])
        rig.tick()
        attempts = len(rig.attempts)
        # WHEN
        rig.ipv6 = address
        rig.tick(2)
        # THEN
        assert len(rig.attempts) == attempts + 1
        assert rig.held() == [("A", OLD)] + ([("AAAA", address)] if with_dns64 else [])
        assert rig.changes == 0

    def test_ipv4_coming_back_restarts_go2rtc(self) -> None:
        """An IPv4 address that comes back after a network with IPv6 only restarts go2rtc, once, at its return."""
        # GIVEN
        rig = Rig(ipv6=V6)
        rig.tick()
        # WHEN
        rig.ipv4 = None
        rig.tick(2)
        changes_without_ipv4 = rig.changes
        rig.ipv4 = OLD
        rig.tick(2)
        # THEN
        assert changes_without_ipv4 == 0
        assert rig.changes == 1

    def test_aaaa_is_removed_without_dns64_and_without_ipv6(self) -> None:
        """Without a DNS64 the ``AAAA`` record is deleted, even when the Pi has no IPv6 address."""
        # GIVEN
        rig = Rig(stored=[_record("A", OLD, 1), _record("AAAA", V6, 2)])
        # WHEN
        rig.tick()
        # THEN
        assert rig.held() == [("A", OLD)]

    def test_rotating_ipv6_at_home_does_nothing(self) -> None:
        """At home the IPv6 address of the box rotates inside its network: nothing is asked, nothing is restarted."""
        # GIVEN
        rig = Rig(ipv6=V6)
        rig.tick()
        # WHEN
        rig.ipv6 = V6_ROTATED
        rig.tick(3)
        rig.ipv6 = V6
        rig.tick(3)
        # THEN
        assert rig.dns.calls == [("records", SOURCE)]
        assert rig.changes == 0

    def test_dns64_failure_is_a_failure(self) -> None:
        """A DNS64 test that fails writes nothing, and is tried again later like a failed write."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=True, stored=[])
        rig.dns64_error = socket.gaierror(socket.EAI_AGAIN, "try again")
        # WHEN
        rig.run_to(4)
        # THEN
        assert rig.attempts == [0.0]
        assert rig.dns.calls == []
        # WHEN
        rig.dns64_error = None
        rig.run_to(5)
        # THEN
        assert rig.attempts == [0.0, 5.0]
        assert rig.held() == [("A", OLD), ("AAAA", V6)]

    def test_retries_later_and_later(self) -> None:
        """After a failure the next attempt comes in 5, 10, 20, 40, then 60 seconds."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        # WHEN
        rig.run_to(200)
        # THEN
        assert rig.attempts == [0.0, 5.0, 15.0, 35.0, 75.0, 135.0, 195.0]

    def test_wait_stays_at_the_cap_after_thousands_of_failures(self) -> None:
        """A name that cannot be written for days is still tried every 60 seconds, without an error from the count."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        # WHEN
        rig.tick(1100, step_s=60.0)  # an attempt at each round: 1100 failures in a row
        rig.tick(step_s=59.0)  # an attempt, the next one is due in 60 s
        rig.tick(step_s=1.0)  # 59 s later: none
        # THEN
        assert len(rig.attempts) == 1101
        # WHEN
        rig.tick()  # 60 s later
        # THEN
        assert len(rig.attempts) == 1102

    def test_wait_starts_again_after_a_success(self) -> None:
        """Once the name is written the failures are forgotten: the next incident is tried again after 5 seconds."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.run_to(35)  # four failures in a row: the next attempt is due 40 s later
        rig.dns.error = None
        rig.run_to(75)  # the attempt at 75 s succeeds
        # WHEN
        rig.dns.error = DnsUnavailable("down again")
        rig.ipv4 = NEW
        rig.run_to(77)  # the new network, read twice, is tried and fails
        # THEN
        assert rig.attempts[-2:] == [75.0, 77.0]
        # WHEN
        rig.run_to(81)
        # THEN
        assert rig.attempts[-1] == 77.0
        # WHEN
        rig.run_to(82)
        # THEN
        assert rig.attempts[-2:] == [77.0, 82.0]

    def test_new_network_is_tried_at_once(self) -> None:
        """A new network does not wait for the delay of the failures: it is tried as soon as it is read twice."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.tick()
        rig.now += 1.0
        # WHEN
        rig.ipv4 = NEW
        rig.tick(2, step_s=1.0)
        # THEN
        assert rig.attempts == [0.0, 2.0]

    def test_told_once_after_5_minutes(self) -> None:
        """The parents are told after 5 minutes of failures, once, whatever the time that goes on."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        # WHEN / THEN
        rig.run_to(314)  # the attempts are at 255 s, then at 315 s: the name is resolved after a failed one
        assert rig.notices == 0
        rig.run_to(315)
        assert rig.notices == 1
        rig.run_to(900)
        assert rig.notices == 1

    def test_told_again_for_a_new_incident(self) -> None:
        """Once the name is written again the incident is over: a new one is told again after its own 5 minutes."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.run_to(315)
        rig.dns.error = None
        rig.run_to(400)
        # WHEN
        rig.dns.error = DnsUnavailable("down again")
        rig.ipv4 = NEW
        rig.run_to(716)
        # THEN
        assert rig.notices == 1
        # WHEN
        rig.run_to(717)
        # THEN
        assert rig.notices == 2

    def test_not_told_while_the_name_gives_the_address_of_the_pi(self, caplog: pytest.LogCaptureFixture) -> None:
        """Writes that fail on a name that is right tell nothing; once it gives another address, told, once."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.resolved = {socket.AF_INET: {OLD}}
        # WHEN
        with caplog.at_level(logging.WARNING):
            rig.run_to(500)
        # THEN
        assert rig.notices == 0
        assert rig.resolutions == [315.0, 375.0, 435.0, 495.0]  # after a failed attempt only, not at each round
        assert any("the parents are not told" in record.message for record in caplog.records)
        # WHEN
        rig.resolved = {socket.AF_INET: {NEW}}
        rig.run_to(900)
        # THEN
        assert rig.notices == 1

    def test_not_told_while_the_name_cannot_be_resolved(self) -> None:
        """Without an answer of the resolver nothing is told yet; once the name gives another address, it is."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.resolve_error = socket.gaierror(socket.EAI_AGAIN, "try again")
        # WHEN
        rig.run_to(500)
        # THEN
        assert rig.notices == 0
        # WHEN
        rig.resolve_error = None
        rig.resolved = {socket.AF_INET: {NEW}}
        rig.run_to(600)
        # THEN
        assert rig.notices == 1

    def test_a_resolver_that_never_answers_is_given_up(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A resolution that hangs is ended by its deadline: nothing is told, and the round finishes."""
        # GIVEN
        monkeypatch.setattr(name_watch, "RESOLVE_TIMEOUT_S", 0.01)
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.resolve_hangs = True
        rig.run_to(314)

        async def next_round() -> None:
            await asyncio.wait_for(rig.watcher.tick(), 5)  # fails here if the watcher has no deadline of its own

        # WHEN
        asyncio.run(next_round())
        # THEN
        assert rig.resolutions == [315.0]
        assert rig.notices == 0

    @pytest.mark.parametrize(("aaaa", "notices"), [(V6, 0), (V6_OTHER, 1)])
    def test_dns64_network_needs_the_ipv6_too(self, aaaa: str, notices: int) -> None:
        """On a DNS64 network the name is right only if its ``AAAA`` gives the IPv6 address of the Pi as well."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=True)
        rig.tick()
        rig.dns.error = DnsUnavailable("down")
        rig.resolved = {socket.AF_INET: {NEW}, socket.AF_INET6: {aaaa}}
        # WHEN
        rig.ipv4 = NEW
        rig.run_to(400)
        # THEN
        assert rig.notices == notices

    def test_told_when_the_name_still_gives_the_old_address(self) -> None:
        """A new address that cannot be written (a wrong token) is told after 5 minutes, once."""
        # GIVEN
        rig = Rig()
        rig.tick()
        rig.dns.error = DnsRefused(401)
        rig.resolved = {socket.AF_INET: {OLD}}
        # WHEN
        rig.ipv4 = NEW
        rig.run_to(299)
        # THEN
        assert rig.notices == 0
        # WHEN
        rig.run_to(900)
        # THEN
        assert rig.notices == 1

    def test_told_without_resolving_when_there_is_no_address_to_publish(self) -> None:
        """With an IPv6 address only and no DNS64 known there is nothing to compare: told as before."""
        # GIVEN
        rig = Rig(ipv4=None, ipv6=V6)
        rig.dns.error = DnsUnavailable("down")
        # WHEN
        rig.run_to(400)
        # THEN
        assert rig.notices == 1
        assert rig.resolutions == []

    def test_slow_api_is_a_failure(self) -> None:
        """An API that does not answer in time ends the attempt, which counts as a failure: later, another attempt."""
        # GIVEN
        rig = Rig(dns=HangingDns(), sync_timeout_s=0)
        # WHEN
        rig.run_to(4)
        # THEN
        assert rig.attempts == [0.0]
        # WHEN
        rig.run_to(5)
        # THEN
        assert rig.attempts == [0.0, 5.0]

    def test_deadline_after_a_first_write_is_a_failure_and_the_next_attempt_completes(self) -> None:
        """A round cut short after the ``A`` was written is a failure: the next one adds the ``AAAA`` only."""
        # GIVEN
        dns = HangingAaaaDns()
        rig = Rig(ipv6=V6, with_dns64=True, dns=dns, sync_timeout_s=0)
        # WHEN
        rig.run_to(4)
        # THEN
        assert rig.attempts == [0.0]
        assert rig.held() == [("A", OLD)]
        # WHEN
        dns.hangs = False
        rig.run_to(5)
        # THEN
        assert rig.attempts == [0.0, 5.0]
        assert rig.held() == [("A", OLD), ("AAAA", V6)]
        assert [call[:3] for call in dns.calls if call[0] == "create"] == [
            ("create", SOURCE, "A"),
            ("create", SOURCE, "AAAA"),
            ("create", SOURCE, "AAAA"),
        ]

    @pytest.mark.parametrize(
        "error", [Go2rtcRefused(500, "no"), Go2rtcUnavailable("timed out")], ids=["refused", "stall"]
    )
    def test_failed_restart_does_not_stop_the_name(self, error: Exception, caplog: pytest.LogCaptureFixture) -> None:
        """A go2rtc that does not restart is logged once, not asked again, and the name is written all the same."""
        # GIVEN
        rig = Rig()
        rig.restart_error = error
        rig.tick()
        rig.ipv4 = NEW
        # WHEN
        with caplog.at_level(logging.ERROR):
            rig.tick(20)
        # THEN
        assert rig.changes == 1
        assert rig.held() == [("A", NEW)]
        assert [record.message for record in caplog.records] == ["go2rtc could not be restarted for the new network"]

    def test_forget_starts_over(self) -> None:
        """After ``forget`` the first network seen is not a change: the name is checked at once, go2rtc left alone."""
        # GIVEN
        rig = Rig()
        rig.tick()
        rig.ipv4 = NEW
        rig.tick(2)
        assert rig.changes == 1
        rig.watcher.forget()
        rig.dns.calls.clear()
        # WHEN
        rig.ipv4 = "192.168.1.30"
        rig.tick()
        # THEN
        assert rig.dns.calls == [("records", SOURCE), ("update", "1", "192.168.1.30")]
        assert rig.changes == 1

    def test_forget_drops_the_incident(self) -> None:
        """After ``forget`` the failures so far do not count: the 5 minutes start again."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        rig.run_to(250)
        # WHEN
        rig.watcher.forget()
        rig.run_to(565)
        # THEN
        assert rig.notices == 0
        # WHEN
        rig.run_to(566)
        # THEN
        assert rig.notices == 1

    def test_network_change_is_logged_without_the_ipv6_of_the_home(self, caplog: pytest.LogCaptureFixture) -> None:
        """The log tells the IPv4 addresses, and whether the IPv6 network changed, not its value."""
        # GIVEN
        rig = Rig(ipv6=V6)
        # WHEN
        with caplog.at_level(logging.INFO):
            rig.tick()
            rig.ipv4 = NEW
            rig.tick(2)
            rig.ipv6 = V6_OTHER
            rig.tick(2)
        # THEN
        messages = [record.message for record in caplog.records]
        assert messages == [
            f"The network of the Pi is now IPv4 {OLD} (was None), IPv6 network changed",
            f"The network of the Pi is now IPv4 {NEW} (was {OLD}), IPv6 network unchanged",
            f"The network of the Pi is now IPv4 {NEW} (was {NEW}), IPv6 network changed",
        ]
        assert "2001:db8" not in " ".join(messages)  # the prefix of every IPv6 address of these tests

    def test_network_change_never_logs_an_ipv6_value_even_with_a_dns64(self, caplog: pytest.LogCaptureFixture) -> None:
        """On a DNS64 network, and on leaving it for another, the log still has no IPv6 value, only the change."""
        # GIVEN
        rig = Rig(ipv6=V6, with_dns64=True)
        # WHEN
        with caplog.at_level(logging.INFO):
            rig.tick()
            rig.ipv4 = NEW
            rig.tick(2)
            rig.ipv4 = "192.168.1.30"
            rig.ipv6 = V6_OTHER
            rig.with_dns64 = False
            rig.tick(2)
        # THEN
        messages = [record.message for record in caplog.records]
        assert messages == [
            f"The network of the Pi is now IPv4 {OLD} (was None), IPv6 network changed",
            f"The network of the Pi is now IPv4 {NEW} (was {OLD}), IPv6 network unchanged",
            f"The network of the Pi is now IPv4 192.168.1.30 (was {NEW}), IPv6 network changed",
        ]
        assert "2001:db8" not in " ".join(messages)

    def test_failure_is_logged_once_a_minute(self, caplog: pytest.LogCaptureFixture) -> None:
        """A failure that goes on is logged once a minute, with the type of the error."""
        # GIVEN
        rig = Rig()
        rig.dns.error = DnsUnavailable("down")
        # WHEN
        with caplog.at_level(logging.WARNING):
            rig.run_to(130)
        # THEN
        assert len(rig.attempts) == 5
        assert [record.message for record in caplog.records] == [
            "The name could not be written: DnsUnavailable: down",
            "The name could not be written: DnsUnavailable: down",
        ]

    def test_aclose_closes_the_dns_client(self) -> None:
        """Closing the watcher closes the connections to the DNS API."""
        # GIVEN
        rig = Rig()
        # WHEN
        asyncio.run(rig.watcher.aclose())
        # THEN
        assert rig.dns.calls == [("aclose",)]
