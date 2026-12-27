from collections.abc import Sequence
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import replace

import pytest

from marmotte.network.utils.decide import CableState
from marmotte.network.utils.decide import NetworkAction
from marmotte.network.utils.decide import NetworkMemory
from marmotte.network.utils.decide import NetworkView
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.decide import decide
from marmotte.network.utils.decide import opened

KEEP = NetworkAction.KEEP
OPEN = NetworkAction.OPEN_SETUP
SEARCH = NetworkAction.SEARCH
OFF = NetworkAction.WIFI_OFF

NEW = NetworkMemory(boot_id="boot")
"""Memory of a Pi that has just started."""
JOIN_S = 3
"""Time a searching radio of the scenarios takes to join a known Wi-Fi."""


def _view(
    uptime_s: float,
    *,
    cable: CableState = CableState.NONE,
    wifi: WifiState = WifiState.SEARCHING,
    online: bool | None = None,
    in_service: bool = False,
    phone: float | None = None,
    touch: float | None = None,
    known_seen: bool | None = None,
) -> NetworkView:
    """A view of the network at ``uptime_s``."""
    return NetworkView(uptime_s, cable, wifi, online, in_service, phone, touch, known_seen)


@dataclass(frozen=True)
class Step:
    """What the world around the Pi is during one second of a scenario."""

    cable: CableState = CableState.NONE
    """State of the cable."""
    home: bool = False
    """Whether a known Wi-Fi is in range."""
    online: bool | None = None
    """What the internet test through the joined Wi-Fi says."""
    in_service: bool = False
    """Whether the sieste or the monitoring is running."""
    phone: bool = False
    """Whether a phone is on the setup Wi-Fi, if it is open."""
    touch: bool = False
    """Whether a parent touches the screen of that phone."""
    known_seen: bool | None = None
    """What the searches with the setup Wi-Fi open say."""


@dataclass
class Pi:
    """The radio and the memory of the Pi, carried from one second to the next."""

    memory: NetworkMemory = NEW
    """Memory given back to ``decide``."""
    wifi: WifiState = WifiState.SEARCHING
    """State of the radio, changed by the actions."""
    uptime_s: int = 0
    """Seconds since the boot."""
    seen_since_s: int | None = None
    """Since when a searching radio sees a known Wi-Fi."""
    last_phone_s: int | None = None
    """Last second a phone was on the setup Wi-Fi."""
    last_touch_s: int | None = None
    """Last gesture of a parent."""


def play(steps: Sequence[Step], pi: Pi | None = None) -> list[NetworkAction]:
    """Run ``decide`` once a second, one step per second, and return the action of each second."""
    pi = pi or Pi()
    actions = []
    for step in steps:
        now = pi.uptime_s
        if pi.wifi in (WifiState.SEARCHING, WifiState.CONNECTED):
            if not step.home:
                pi.wifi, pi.seen_since_s = WifiState.SEARCHING, None
            else:
                pi.seen_since_s = now if pi.seen_since_s is None else pi.seen_since_s
                if now - pi.seen_since_s >= JOIN_S:
                    pi.wifi = WifiState.CONNECTED
        if pi.wifi == WifiState.SETUP:
            pi.last_phone_s = now if step.phone else pi.last_phone_s
            pi.last_touch_s = now if step.touch else pi.last_touch_s
        view = _view(
            now,
            cable=step.cable,
            wifi=pi.wifi,
            online=step.online if pi.wifi == WifiState.CONNECTED else None,
            in_service=step.in_service,
            phone=pi.last_phone_s,
            touch=pi.last_touch_s,
            known_seen=step.known_seen,
        )
        action, pi.memory = decide(view, pi.memory)
        match action:
            case NetworkAction.OPEN_SETUP:
                pi.wifi = WifiState.SETUP
            case NetworkAction.SEARCH:
                pi.wifi, pi.seen_since_s = WifiState.SEARCHING, None
            case NetworkAction.WIFI_OFF:
                pi.wifi = WifiState.OFF
        actions.append(action)
        pi.uptime_s += 1
    return actions


def _done(actions: list[NetworkAction]) -> list[tuple[int, NetworkAction]]:
    """The seconds where something was done, with what."""
    return [(second, action) for second, action in enumerate(actions) if action != KEEP]


class TestOpened:
    def test_starts_the_alternation(self) -> None:
        """An opening of the setup Wi-Fi starts the alternation from now."""
        # WHEN
        memory = opened(NEW, 45.0)
        # THEN
        assert memory == replace(NEW, alternating=True, phase_since_s=45.0)


class TestDecide:
    def test_cable_notes(self) -> None:
        """The cable notes since when it is online, and when it was lost, only once."""
        # GIVEN
        _, online = decide(_view(10, cable=CableState.ONLINE), NEW)
        # WHEN
        _, gone = decide(_view(20), online)
        _, still_gone = decide(_view(30, cable=CableState.OFFLINE), gone)
        _, never_online = decide(_view(5, cable=CableState.OFFLINE), NEW)
        # THEN
        assert online.cable_online_since_s == 10
        assert (gone.cable_online_since_s, gone.cable_lost_at_s) == (None, 20)
        assert still_gone.cable_lost_at_s == 20
        assert never_online.cable_lost_at_s == 5
        assert decide(_view(5), NEW)[1].cable_lost_at_s is None

    @pytest.mark.parametrize(("wifi", "action"), [(WifiState.SEARCHING, OFF), (WifiState.OFF, KEEP)])
    def test_rule_1_and_2_cable_online(self, wifi: WifiState, action: NetworkAction) -> None:
        """A cable online for a minute turns the Wi-Fi off and forgets the losses; before that, nothing."""
        # GIVEN
        memory = replace(NEW, cable_online_since_s=100, cable_lost_at_s=50, wifi_lost_at_s=60, alternating=True)
        # WHEN
        early = decide(_view(159, cable=CableState.ONLINE, wifi=wifi), memory)
        due = decide(_view(160, cable=CableState.ONLINE, wifi=wifi), memory)
        # THEN
        assert early == (KEEP, memory)
        assert due == (action, replace(NEW, cable_online_since_s=100, connected_once=True))

    @pytest.mark.parametrize(("cable", "online"), [(CableState.NONE, None), (CableState.OFFLINE, True)])
    def test_rule_3_connected(self, cable: CableState, online: bool | None) -> None:
        """A joined Wi-Fi that serves counts as connected."""
        # GIVEN
        memory = replace(NEW, cable_lost_at_s=50, wifi_lost_at_s=60, alternating=True)
        # WHEN
        result = decide(_view(1000, cable=cable, wifi=WifiState.CONNECTED, online=online), memory)
        # THEN
        assert result == (KEEP, replace(NEW, connected_once=True))

    def test_rule_4_waits_for_the_test_of_the_wifi(self) -> None:
        """With a cable without internet, a Wi-Fi not tested yet changes nothing."""
        # GIVEN
        memory = replace(NEW, cable_lost_at_s=50)
        # WHEN
        result = decide(_view(1000, cable=CableState.OFFLINE, wifi=WifiState.CONNECTED), memory)
        # THEN
        assert result == (KEEP, memory)

    @pytest.mark.parametrize(
        ("in_service", "phone", "touch", "due_s"),
        [
            (False, None, None, 400),
            (False, 200, None, 500),
            (False, 50, None, 400),
            (True, 10_000, None, 700),
            (True, 10_000, 200, 800),
        ],
    )
    def test_rule_5_and_6_setup_closes(
        self, in_service: bool, phone: float | None, touch: float | None, due_s: int
    ) -> None:
        """The setup Wi-Fi closes when no phone stays, or in service when nobody touches it."""
        # GIVEN
        memory = opened(NEW, 100)

        def at(uptime_s: float) -> tuple[NetworkAction, NetworkMemory]:
            seen = None if phone is None else min(phone, uptime_s)
            return decide(_view(uptime_s, wifi=WifiState.SETUP, in_service=in_service, phone=seen, touch=touch), memory)

        # WHEN / THEN
        assert at(due_s - 1) == (KEEP, memory)
        assert at(due_s) == (SEARCH, replace(memory, phase_since_s=due_s))

    @pytest.mark.parametrize(("wifi", "due_s"), [(WifiState.SEARCHING, 160), (WifiState.CONNECTING, 205)])
    def test_rule_7_alternation_reopens(self, wifi: WifiState, due_s: int) -> None:
        """A search of the alternation lasts a minute, more while a connection is being made."""
        # GIVEN
        memory = opened(NEW, 100)
        # WHEN / THEN
        assert decide(_view(due_s - 1, wifi=wifi), memory) == (KEEP, memory)
        assert decide(_view(due_s, wifi=wifi), memory) == (OPEN, opened(memory, due_s))

    def test_rule_8_cable_without_internet(self) -> None:
        """Five minutes after the internet of the cable was lost, the Pi searches and starts to alternate."""
        # GIVEN
        memory = replace(NEW, cable_lost_at_s=100)
        # WHEN / THEN
        assert decide(_view(399, cable=CableState.OFFLINE, wifi=WifiState.OFF), memory) == (KEEP, memory)
        assert decide(_view(400, cable=CableState.OFFLINE, wifi=WifiState.OFF), memory) == (
            SEARCH,
            replace(memory, alternating=True, phase_since_s=400),
        )

    def test_rule_9_unplugged_turns_the_wifi_on(self) -> None:
        """A cable unplugged brings the Wi-Fi back at once."""
        # GIVEN
        memory = replace(NEW, cable_lost_at_s=100)
        # WHEN / THEN
        assert decide(_view(100, wifi=WifiState.OFF), memory) == (SEARCH, memory)

    @pytest.mark.parametrize(("wifi", "due_s"), [(WifiState.SEARCHING, 400), (WifiState.CONNECTING, 445)])
    def test_rule_10_unplugged_opens(self, wifi: WifiState, due_s: int) -> None:
        """Five minutes after the cable was unplugged with nothing to replace it, the setup Wi-Fi opens."""
        # GIVEN
        memory = replace(NEW, connected_once=True, cable_lost_at_s=100)
        # WHEN / THEN
        assert decide(_view(due_s - 1, wifi=wifi), memory) == (KEEP, memory)
        assert decide(_view(due_s, wifi=wifi), memory) == (OPEN, opened(memory, due_s))

    def test_rule_11_retries_a_known_wifi(self) -> None:
        """Once connected, a lost Wi-Fi is searched for every two minutes, and nothing opens."""
        # GIVEN
        memory = replace(NEW, connected_once=True)
        # WHEN
        _, noted = decide(_view(1000), memory)
        # THEN
        assert noted == replace(memory, wifi_lost_at_s=1000)
        assert decide(_view(1119), noted) == (KEEP, noted)
        assert decide(_view(1120, wifi=WifiState.CONNECTING), noted) == (KEEP, noted)
        assert decide(_view(1120), noted) == (SEARCH, replace(noted, wifi_lost_at_s=1120))

    @pytest.mark.parametrize(("wifi", "due_s"), [(WifiState.SEARCHING, 45), (WifiState.CONNECTING, 90)])
    def test_rule_12_opens_after_the_boot(self, wifi: WifiState, due_s: int) -> None:
        """45 s after the boot without a connection, the setup Wi-Fi opens, more while one is being made."""
        # WHEN / THEN
        assert decide(_view(due_s - 1, wifi=wifi), NEW) == (KEEP, NEW)
        assert decide(_view(due_s, wifi=wifi), NEW) == (OPEN, opened(NEW, due_s))


class TestScenarios:
    def test_night_power_cut(self) -> None:
        """The box comes back after the Pi: the setup Wi-Fi closes, the box is joined, it never opens again."""
        # GIVEN
        pi = Pi()
        # WHEN
        actions = play([Step(home=t >= 200, in_service=True) for t in range(4000)], pi)
        # THEN
        assert _done(actions) == [(45, OPEN), (345, SEARCH)]
        assert pi.wifi == WifiState.CONNECTED

    def test_sleeping_parent_phone(self) -> None:
        """A phone that joined alone, never touched, does not keep the Pi on its own Wi-Fi."""
        # GIVEN
        pi = Pi()
        # WHEN
        actions = play([Step(home=t >= 200, in_service=True, phone=True) for t in range(4000)], pi)
        # THEN
        assert _done(actions) == [(45, OPEN), (645, SEARCH)]
        assert pi.wifi == WifiState.CONNECTED

    def test_phone_in_use_keeps_it_open(self) -> None:
        """A gesture every 9 minutes keeps the setup Wi-Fi open."""
        # WHEN
        actions = play([Step(in_service=True, phone=True, touch=t % 540 == 0) for t in range(7200)])
        # THEN
        assert _done(actions) == [(45, OPEN)]

    def test_nothing_in_service_keeps_it_open(self) -> None:
        """Nothing in service, no saved network seen or none can be told: a connected phone keeps it open."""
        # WHEN
        actions = play([Step(phone=True)] * 7200)
        # THEN
        assert _done(actions) == [(45, OPEN)]

    def test_phone_that_drops_for_a_second(self) -> None:
        """A phone that drops for a second does not close the setup Wi-Fi."""
        # WHEN
        actions = play([Step(phone=t != 645) for t in range(3000)])
        # THEN
        assert _done(actions) == [(45, OPEN)]

    @pytest.mark.parametrize(("known_seen", "closed_at"), [(False, None), (True, 345), (None, 345)])
    def test_deserted_closes_unless_no_known_network_is_seen(
        self, known_seen: bool | None, closed_at: int | None
    ) -> None:
        """Nobody there: closed after 5 minutes, never while the searches see no known network."""
        # WHEN
        actions = play([Step(known_seen=known_seen)] * 346)
        # THEN
        assert _done(actions) == [(45, OPEN)] + ([(closed_at, SEARCH)] if closed_at else [])

    @pytest.mark.parametrize(
        ("in_service", "known_seen", "closed_at"),
        [
            (True, True, 645),
            (True, None, 645),
            (True, False, None),
            (False, True, 645),
            (False, None, None),
            (False, False, None),
        ],
    )
    def test_untouched_phone(self, in_service: bool, known_seen: bool | None, closed_at: int | None) -> None:
        """A phone never touched is left after 10 minutes, in service or when a known network is seen."""
        # WHEN
        actions = play([Step(in_service=in_service, phone=True, known_seen=known_seen)] * 646)
        # THEN
        assert _done(actions) == [(45, OPEN)] + ([(closed_at, SEARCH)] if closed_at else [])

    @pytest.mark.parametrize("in_service", [True, False])
    @pytest.mark.parametrize("known_seen", [False, True, None])
    def test_touched_phone_keeps_it_open(self, in_service: bool, known_seen: bool | None) -> None:
        """A phone in use keeps it open in every case."""
        # GIVEN
        steps = [
            Step(in_service=in_service, phone=True, touch=t % 540 == 0, known_seen=known_seen) for t in range(7200)
        ]
        # WHEN
        actions = play(steps)
        # THEN
        assert _done(actions) == [(45, OPEN)]

    def test_known_network_seen_again_closes_at_once(self) -> None:
        """Deserted for long with nothing known around, then one is seen: closed right away."""
        # WHEN
        actions = play([Step(known_seen=t >= 2000) for t in range(2001)])
        # THEN
        assert _done(actions) == [(45, OPEN), (2000, SEARCH)]

    def test_box_restarted_in_wifi(self) -> None:
        """A box lost for 20 minutes is searched for, and the setup Wi-Fi stays closed."""
        # GIVEN
        pi = Pi()
        # WHEN
        actions = play([Step(home=not 100 <= t < 1300) for t in range(3000)], pi)
        # THEN
        assert {action for _, action in _done(actions)} == {SEARCH}
        assert pi.wifi == WifiState.CONNECTED

    def test_box_restarted_on_the_cable(self) -> None:
        """A box restarted in 4 minutes opens nothing, and the Wi-Fi is off since the first minute."""
        # GIVEN
        steps = [
            Step(cable=CableState.OFFLINE if 300 <= t < 540 else CableState.ONLINE, home=True) for t in range(1500)
        ]
        pi = Pi()
        # WHEN
        actions = play(steps, pi)
        # THEN
        assert _done(actions) == [(60, OFF)]
        assert pi.wifi == WifiState.OFF

    def test_cable_unplugged_near_a_known_wifi(self) -> None:
        """A known Wi-Fi joined after the cable replaces it: a later cut of that Wi-Fi opens nothing."""
        # GIVEN
        steps = [
            Step(cable=CableState.ONLINE if t < 300 else CableState.NONE, home=not 900 <= t < 1800) for t in range(3000)
        ]
        pi = Pi()
        # WHEN
        done = _done(play(steps, pi))
        # THEN
        assert done[:2] == [(60, OFF), (300, SEARCH)]
        assert {action for _, action in done[2:]} == {SEARCH}
        assert pi.memory.cable_lost_at_s is None
        assert pi.wifi == WifiState.CONNECTED

    def test_cable_unplugged_after_a_failed_search(self) -> None:
        """A box back after a failed search and an unplugged cable is found at the next search."""
        # GIVEN
        steps = [Step(cable=CableState.OFFLINE if t < 500 else CableState.NONE, home=t > 600) for t in range(3000)]
        pi = Pi()
        # WHEN
        actions = play(steps, pi)
        # THEN
        assert _done(actions) == [(300, SEARCH), (360, OPEN), (660, SEARCH)]
        assert pi.wifi == WifiState.CONNECTED

    def test_shared_connection_survives_a_failed_test(self) -> None:
        """A failed internet test, then a cut of a minute, do not move a shared connection that works."""
        # GIVEN
        steps = [
            Step(cable=CableState.OFFLINE, home=not 4000 <= t < 4060, online=not 3600 <= t < 3630) for t in range(9000)
        ]
        # WHEN
        actions = play(steps)
        # THEN
        assert _done(actions) == []

    def test_flapping_internet(self) -> None:
        """30 s of internet every 2 minutes do not keep the Wi-Fi from coming back."""
        # GIVEN
        steps = [Step(cable=CableState.ONLINE if t % 120 < 30 else CableState.OFFLINE) for t in range(1500)]
        # WHEN
        second, action = _done(play(steps))[0]
        # THEN
        assert action == SEARCH
        assert 300 <= second <= 360

    def test_memory_survives_a_restart(self) -> None:
        """A memory read back during the 5 minutes gives the same actions."""
        # GIVEN
        steps = [Step(cable=CableState.ONLINE if t < 300 else CableState.NONE) for t in range(1500)]
        before = Pi()
        first = play(steps[:450], before)
        read_back = NetworkMemory(**asdict(before.memory))
        after = replace(before, memory=read_back)
        # WHEN
        second = play(steps[450:], after)
        # THEN
        assert first + second == play(steps)
        assert (600, OPEN) in _done(first + second)
