import asyncio

import pytest

from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ClimateLevel
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import MicTestState
from marmotte.common.enums import Mode
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import Service
from marmotte.common.enums import WatchedPart
from marmotte.status.schemas import BoardOut
from marmotte.status.schemas import CameraOut
from marmotte.status.schemas import CertificateOut
from marmotte.status.schemas import ClimateOut
from marmotte.status.schemas import MicOut
from marmotte.status.schemas import MicTestOut
from marmotte.status.schemas import NetworkOut
from marmotte.status.schemas import PartOut
from marmotte.status.schemas import RepairedOut
from marmotte.status.schemas import StateOut
from marmotte.status.utils.stream import KEEPALIVE_S
from marmotte.status.utils.stream import comparable
from marmotte.status.utils.stream import state_stream
from marmotte.status.utils.web_loop import LOOP_EVERY_S


def _camera(day_night: DayNight = DayNight.DAY, last_image_age_s: float | None = None) -> CameraOut:
    """A camera that works."""
    return CameraOut(
        status=CameraStatus.OK, failure_accepted=False, day_night=day_night, last_image_age_s=last_image_age_s
    )


def _climate(age_s: float) -> ClimateOut:
    """A room at 19.4 °C and 48 %, measured ``age_s`` seconds ago."""
    return ClimateOut(
        temperature_c=19.4,
        temperature_level=ClimateLevel.GREEN,
        humidity=48,
        humidity_level=ClimateLevel.GREEN,
        age_s=age_s,
    )


def _state(**changes: object) -> StateOut:
    """Build a state of a babyphone in the Sieste, then change the given fields."""
    state = StateOut(
        mode=Mode.SIESTE,
        service=Service.SIESTE,
        countdown_remaining_s=None,
        startup_remaining_s=None,
        mic=MicOut(status=MicStatus.OK, level_db=None, warning=FailureNotice.NONE),
        mic_test=MicTestOut(state=MicTestState.IDLE, remaining_s=None),
        camera=_camera(),
        detection=PartOut(status=ComponentStatus.OK, warning=FailureNotice.NONE),
        sending=PartOut(status=ComponentStatus.OK, warning=FailureNotice.NONE),
        network=NetworkOut(
            status=ComponentStatus.OK, link=NetworkLink.ETHERNET, ssid=None, band=None, internet_lost=False
        ),
        climate=_climate(0.0),
        board=BoardOut(temperature_c=52, hot=False),
        clock_synced=True,
        last_repaired=None,
        reboot_allowed=False,
        certificate=CertificateOut(expires_in_days=None, renewal_late=False),
        recipients=[],
        sieste_blocked_by=[],
        silent_blocked_by=[],
        version="0.1.0",
    )
    return state.model_copy(update=changes)


class _EnoughSleepsError(Exception):
    """Raised by the sleep of the tests to end the stream, which never ends by itself."""


class FakeWorld:
    """The time, the sleep and the source of the tests: the stream sleeps on a clock that moves only by its sleeps."""

    def __init__(self, state: StateOut, max_sleeps: int) -> None:
        self.state = state
        """What the source gives now."""
        self.now = 1000.0
        """The monotonic clock, in seconds."""
        self.sleeps = 0
        self.max_sleeps = max_sleeps
        """Sleeps after which the stream is ended."""
        self.changes: dict[int, StateOut] = {}
        """The state the source gives from the sleep of this number on."""
        self.source_calls = 0
        self.removed_at_sleep: int | None = None
        """The sleep from which the device is no longer paired; ``None`` for never."""
        self.sent_at: list[float] = []
        """The time of each state the stream gave."""

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, delay_s: float) -> None:
        if self.sleeps >= self.max_sleeps:
            raise _EnoughSleepsError
        self.sleeps += 1
        self.now += delay_s
        if self.sleeps in self.changes:
            self.state = self.changes[self.sleeps]

    async def still_paired(self, state: StateOut) -> bool:
        return self.removed_at_sleep is None or self.sleeps < self.removed_at_sleep

    async def source(self) -> StateOut:
        self.source_calls += 1
        return self.state

    def sent(self, **options: float) -> list[StateOut]:
        """Run the stream until the sleeps run out, and return the states it gave."""

        async def drain() -> list[StateOut]:
            states: list[StateOut] = []
            try:
                async for state in state_stream(
                    self.source, still_paired=self.still_paired, monotonic=self.monotonic, sleep=self.sleep, **options
                ):
                    states.append(state)
                    self.sent_at.append(self.now)
            except _EnoughSleepsError:
                pass
            return states

        return asyncio.run(drain())


async def _paired(state: StateOut) -> bool:
    return True


class TestComparable:
    def test_ignores_the_remaining_durations(self) -> None:
        """The durations that go down at every round do not count: the same state a second later is the same."""
        # GIVEN
        before = _state(mode=Mode.COUNTDOWN, countdown_remaining_s=20.0, startup_remaining_s=90.0)
        later = before.model_copy(
            update={
                "countdown_remaining_s": 19.5,
                "startup_remaining_s": 89.5,
                "mic_test": MicTestOut(state=MicTestState.IDLE, remaining_s=3.0),
            }
        )
        # WHEN
        compared = comparable(before)
        # THEN
        assert compared == comparable(later)
        assert "countdown_remaining_s" not in compared
        assert "startup_remaining_s" not in compared
        assert compared["mic_test"] == {"state": MicTestState.IDLE}

    def test_differs_when_something_else_changes(self) -> None:
        """A change of the mode, of the micro, of the test or of the day and night makes a different state."""
        # GIVEN
        state = _state()
        # THEN
        assert comparable(state) != comparable(_state(mode=Mode.SILENT))
        assert comparable(state) != comparable(
            _state(mic=MicOut(status=MicStatus.OK, level_db=-30.0, warning=FailureNotice.NONE))
        )
        assert comparable(state) != comparable(_state(mic_test=MicTestOut(state=MicTestState.PASSED, remaining_s=None)))
        assert comparable(state) != comparable(_state(camera=_camera(DayNight.NIGHT)))
        failed = _camera().model_copy(update={"status": CameraStatus.FAILED})
        assert comparable(state) != comparable(_state(camera=failed))
        warmer = _climate(0.0).model_copy(update={"temperature_c": 19.5})
        assert comparable(state) != comparable(_state(climate=warmer))

    def test_ignores_the_ages(self) -> None:
        """The ages of the last image, of the measure and of the repair grow at every look: they are not a change."""
        # GIVEN
        before = _state(
            camera=_camera(last_image_age_s=10.0),
            climate=_climate(5.0),
            last_repaired=RepairedOut(part=WatchedPart.DETECTION, age_s=60.0),
        )
        later = _state(
            camera=_camera(last_image_age_s=10.5),
            climate=_climate(5.5),
            last_repaired=RepairedOut(part=WatchedPart.DETECTION, age_s=60.5),
        )
        # WHEN / THEN
        assert comparable(before) == comparable(later)

    def test_a_repair_that_appears_is_a_change(self) -> None:
        """The first word of a repair is sent at once."""
        # GIVEN
        repaired = _state(last_repaired=RepairedOut(part=WatchedPart.DETECTION, age_s=0.0))
        # WHEN / THEN
        assert comparable(_state()) != comparable(repaired)


class TestStateStream:
    def test_first_state_at_once(self) -> None:
        """The first state is given without waiting: the app shows something as soon as it connects."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=0)
        # WHEN
        states = world.sent()
        # THEN
        assert states == [world.state]
        assert world.sleeps == 0

    def test_no_resend_when_unchanged(self) -> None:
        """A state that does not change is not sent again before the sign of life."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=10)
        # WHEN
        states = world.sent()
        # THEN
        assert len(states) == 1
        assert world.source_calls == 11

    def test_resend_on_change(self) -> None:
        """A state that changes is sent at the next look, once, and the same one is not sent again."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=10)
        silent = _state(mode=Mode.SILENT, service=Service.SILENT)
        world.changes[4] = silent
        # WHEN
        states = world.sent()
        # THEN
        assert states == [_state(), silent]
        assert world.sent_at == [1000.0, 1000.0 + 4 * LOOP_EVERY_S]

    def test_countdown_ticking_is_not_a_change(self) -> None:
        """A countdown that goes down at every look is not sent each time; the sign of life carries the fresh value."""
        # GIVEN
        world = FakeWorld(_state(mode=Mode.COUNTDOWN, countdown_remaining_s=30.0), max_sleeps=2 * 30)
        for number in range(1, 2 * 30 + 1):
            world.changes[number] = _state(mode=Mode.COUNTDOWN, countdown_remaining_s=30.0 - number * LOOP_EVERY_S)
        # WHEN
        states = world.sent()
        # THEN
        assert [state.countdown_remaining_s for state in states] == [30.0, 15.0, 0.0]
        assert world.sent_at == [1000.0, 1015.0, 1030.0]

    def test_keepalive_after_fifteen_seconds(self) -> None:
        """An unchanged state is sent again every 15 seconds: the sign of life that keeps the connection open."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=100)
        # WHEN
        states = world.sent()
        # THEN
        assert KEEPALIVE_S == 15.0
        assert len(states) == 4
        assert world.sent_at == [1000.0, 1015.0, 1030.0, 1045.0]

    def test_keepalive_counts_from_the_last_send(self) -> None:
        """A change resets the wait for the sign of life: it comes 15 seconds after the change, not after the start."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=80)
        world.changes[10] = _state(mode=Mode.SILENT)
        # WHEN
        world.sent()
        # THEN
        assert world.sent_at == [1000.0, 1005.0, 1020.0, 1035.0]

    def test_stops_when_cancelled(self) -> None:
        """A client that leaves cancels the stream where it waits, and nothing is left to clean."""
        # GIVEN
        calls: list[int] = []

        async def source() -> StateOut:
            calls.append(1)
            return _state()

        async def sleep_for_ever(delay_s: float) -> None:
            await asyncio.Event().wait()

        async def scenario() -> tuple[bool, list[StateOut]]:
            received: list[StateOut] = []

            async def consume() -> None:
                async for state in state_stream(source, still_paired=_paired, sleep=sleep_for_ever):
                    received.append(state)

            task = asyncio.create_task(consume())
            for _ in range(100):
                if received:
                    break
                await asyncio.sleep(0)
            task.cancel()
            await asyncio.wait({task}, timeout=5)
            return task.cancelled(), received

        # WHEN
        cancelled, received = asyncio.run(scenario())
        # THEN
        assert cancelled is True
        assert len(received) == 1
        assert len(calls) == 1

    @pytest.mark.parametrize("keepalive_s", [1.0, 5.0])
    def test_keepalive_is_a_parameter(self, keepalive_s: float) -> None:
        """The delay of the sign of life can be changed: the stream follows it."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=30)
        # WHEN
        world.sent(keepalive_s=keepalive_s)
        # THEN
        assert world.sent_at[1] - world.sent_at[0] == keepalive_s

    def test_a_removed_phone_ends_the_stream(self) -> None:
        """The stream of a removed device ends at the next look, even when nothing else changes."""
        # GIVEN
        world = FakeWorld(_state(), max_sleeps=100)
        world.removed_at_sleep = 3
        # WHEN
        states = world.sent()
        # THEN
        assert states == [_state()]
        assert world.sleeps == 3
