import asyncio
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from pytest_django import Settings

from marmotte.__version__ import __version__
from marmotte.climate.tests.fakes import FakeSensor
from marmotte.climate.utils.sensor import RoomReading
from marmotte.climate.utils.watcher import MEASURE_MAX_AGE_S
from marmotte.climate.utils.watcher import ClimateWatcher
from marmotte.common import clock_sync
from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ClimateLevel
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import MicTestState
from marmotte.common.enums import Mode
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.common.enums import WatchedPart
from marmotte.common.enums import WifiBand
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import set_mode_state
from marmotte.naming.utils import certificate as certificate_module
from marmotte.naming.utils.certificate import Certificate
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.notifications.tests.factories import make_phone
from marmotte.preferences.models import Preferences
from marmotte.status.runtime import WebRuntime
from marmotte.status.tests.fakes import UPTIME_S
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import FakeCameraProbe
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.mic_test import MicTester
from marmotte.status.utils.state import LATEST_STATE_MAX_AGE_S
from marmotte.status.utils.state import build_state
from marmotte.status.utils.state import current_state
from marmotte.status.utils.state import sieste_blocked_by
from marmotte.status.utils.state import silent_blocked_by


@pytest.fixture
def clock() -> FakeBootClock:
    """The boot ``b``, ``UPTIME_S`` seconds after the Pi was switched on."""
    return FakeBootClock(uptime_s=UPTIME_S)


@pytest.mark.django_db
class TestBuildState:
    def test_setup_with_healthy_components(self, settings: Settings, clock: FakeBootClock) -> None:
        """With a micro that works, a recipient and nothing launched, the babyphone is in setup and nothing blocks."""
        # GIVEN
        set_mode_state()
        phone = make_phone("iPhone")
        write_live(settings.RUN_DIR, make_live(UPTIME_S))
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.mode == "setup"
        assert state.service == "none"
        assert state.countdown_remaining_s is None
        assert state.startup_remaining_s is None
        assert state.mic.status == "ok"
        assert state.mic.level_db is None
        assert state.mic_test.state == "idle"
        assert state.mic_test.remaining_s is None
        assert state.camera.status == "ok"
        assert state.camera.failure_accepted is False
        assert state.network.status == "ok"
        assert [(phone_out.id, phone_out.receives_alerts) for phone_out in state.recipients] == [(phone.pk, True)]
        assert state.sieste_blocked_by == []
        assert state.silent_blocked_by == []
        assert state.version == __version__

    def test_countdown_remaining_is_relative(self, clock: FakeBootClock) -> None:
        """The countdown is given as the seconds left on the boot clock, and goes down as it moves."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=UPTIME_S + 30.0)
        runtime = make_runtime(clock)
        # WHEN
        before = build_state(runtime)
        clock.uptime_s = UPTIME_S + 10.0
        after = build_state(runtime)
        # THEN
        assert before.mode == "countdown"
        assert before.service == "sieste"
        assert before.countdown_remaining_s == 30.0
        assert before.startup_remaining_s is None
        assert after.countdown_remaining_s == 20.0

    def test_countdown_gives_way_to_sieste(self, clock: FakeBootClock) -> None:
        """Once the countdown is over, the mode is the Sieste and there is no countdown to show."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=UPTIME_S - 1.0)
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.mode == "sieste"
        assert state.countdown_remaining_s is None

    def test_starting_gives_the_wait_left(self, clock: FakeBootClock) -> None:
        """Before the start-up is done, the mode is ``starting`` and the wait left is given, 120 s after the boot."""
        # GIVEN
        set_mode_state(boot_id="")
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.mode == "starting"
        assert state.startup_remaining_s == 20.0

    def test_sieste_blocked_by_failed_micro_and_no_recipient(self, clock: FakeBootClock) -> None:
        """A micro that failed its test and nobody to tell block the Sieste, and the lack of recipient the watch too."""
        # GIVEN
        set_mode_state()
        ModeState.objects.update(mic_test_failed=True)
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.mic.status == "test_failed"
        assert state.sieste_blocked_by == [RefusalCode.MIC_NOT_OK, RefusalCode.NO_RECIPIENT]
        assert state.silent_blocked_by == [RefusalCode.NO_RECIPIENT]

    def test_lists_every_phone_in_order(self, clock: FakeBootClock) -> None:
        """The recipients are all the phones, by identifier, each with whether it receives the alerts."""
        # GIVEN
        set_mode_state()
        first = make_phone("iPhone")
        second = make_phone("Pixel", receives_alerts=False)
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert [(phone.id, phone.name, phone.receives_alerts) for phone in state.recipients] == [
            (first.pk, "iPhone", True),
            (second.pk, "Pixel", False),
        ]

    def test_gives_camera_network_and_accepted_failure(self, clock: FakeBootClock) -> None:
        """The camera and the network are what the probes say, and the accepted failure comes from the row."""
        # GIVEN
        set_mode_state()
        ModeState.objects.update(camera_failure_accepted=True)
        camera = FakeCameraProbe(CameraStatus.FAILED)
        network = FakeProbe(ComponentStatus.UNKNOWN)
        # WHEN
        state = build_state(make_runtime(clock, camera, network))
        # THEN
        assert (state.camera.status, state.camera.failure_accepted) == ("failed", True)
        assert state.network.status == "unknown"

    @pytest.mark.parametrize(
        ("link", "ssid", "band"),
        [
            (NetworkLink.ETHERNET, None, None),
            (NetworkLink.WIFI, "Maison", WifiBand.GHZ_5),
            (NetworkLink.SETUP, None, None),
            (NetworkLink.NONE, None, None),
        ],
    )
    def test_gives_the_link_of_the_network(
        self, clock: FakeBootClock, link: NetworkLink, ssid: str | None, band: WifiBand | None
    ) -> None:
        """The state says how the babyphone is reached, with the name and the band of the joined Wi-Fi."""
        # GIVEN
        set_mode_state()
        network = FakeProbe(link=link, ssid=ssid, band=band)
        # WHEN
        state = build_state(make_runtime(clock, network=network))
        # THEN
        assert (state.network.link, state.network.ssid, state.network.band) == (link, ssid, band)
        assert (RefusalCode.SETUP_NETWORK in state.sieste_blocked_by) is (link == NetworkLink.SETUP)
        assert RefusalCode.SETUP_NETWORK not in state.silent_blocked_by

    def test_certificate_unknown_without_watcher(self, clock: FakeBootClock) -> None:
        """Without a watcher of the certificate (the PC, an address in http) nothing is known about it."""
        # GIVEN
        set_mode_state()
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.certificate.expires_in_days is None
        assert state.certificate.renewal_late is False

    def test_certificate_of_the_watcher(self, clock: FakeBootClock, monkeypatch: pytest.MonkeyPatch) -> None:
        """The days left and the lateness of the renewal are what the watcher of the certificate says."""
        # GIVEN
        set_mode_state()
        monkeypatch.setattr(certificate_module, "notify_certificate", lambda kind, now: True)
        runtime = make_runtime(clock)
        now = datetime(2027, 3, 1, tzinfo=UTC)
        ending = Certificate(not_before=now - timedelta(days=54), not_after=now + timedelta(days=10))

        async def read() -> Certificate | None:
            return ending

        runtime.certificate_watcher = CertificateWatcher(read, clock, now=lambda: now, quiet_s=0)
        asyncio.run(runtime.certificate_watcher.tick())
        # WHEN
        state = build_state(runtime)
        # THEN
        assert state.certificate.expires_in_days == 10
        assert state.certificate.renewal_late is True

    def test_standby_camera_in_state(self, clock: FakeBootClock) -> None:
        """A camera on demand that sleeps is shown as ``standby``, and a failure accepted before is still told."""
        # GIVEN
        set_mode_state()
        ModeState.objects.update(camera_failure_accepted=True)
        camera = FakeCameraProbe(CameraStatus.STANDBY)
        # WHEN
        state = build_state(make_runtime(clock, camera))
        # THEN
        assert (state.camera.status, state.camera.failure_accepted) == ("standby", True)

    def test_day_night_in_state(self, clock: FakeBootClock) -> None:
        """The state carries the choice of the parents, ``day`` by default: the app greys the image from it at night."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        # WHEN
        by_default = build_state(runtime)
        Preferences.objects.update(day_night=DayNight.NIGHT.value)
        at_night = build_state(runtime)
        # THEN
        assert by_default.camera.day_night == DayNight.DAY
        assert at_night.camera.day_night == DayNight.NIGHT

    def test_level_only_during_mic_test(self, settings: Settings, clock: FakeBootClock) -> None:
        """The level of the micro is given for the gauge during a noise test, and not outside it."""
        # GIVEN
        set_mode_state()
        live = make_live(UPTIME_S, level_db=-33.0)
        write_live(settings.RUN_DIR, live)
        tester = MicTester()
        runtime = make_runtime(clock, tester=tester)
        # WHEN
        before = build_state(runtime)
        tester.start(live, clock.read())
        during = build_state(runtime)
        # THEN
        assert before.mic.level_db is None
        assert before.mic_test.state == MicTestState.IDLE
        assert during.mic.level_db == -33.0
        assert during.mic_test.state == "running"
        assert during.mic_test.remaining_s == 5.0

    def test_writes_nothing(self, settings: Settings, clock: FakeBootClock) -> None:
        """Building the state only reads: no write to the database, and nothing new in the run folder."""
        # GIVEN
        set_mode_state()
        make_phone("iPhone")
        write_live(settings.RUN_DIR, make_live(UPTIME_S))
        runtime = make_runtime(clock)
        files_before = sorted(settings.RUN_DIR.iterdir())
        # WHEN
        with CaptureQueriesContext(connection) as queries:
            build_state(runtime)
        # THEN
        assert queries.captured_queries
        assert all(query["sql"].lstrip().upper().startswith("SELECT") for query in queries.captured_queries)
        assert sorted(settings.RUN_DIR.iterdir()) == files_before


def _runtime_with_climate(clock: FakeBootClock, sensor: FakeSensor) -> WebRuntime:
    """A runtime whose climate watcher has just measured what ``sensor`` reads."""
    runtime = make_runtime(clock)
    runtime.climate = ClimateWatcher(sensor, clock)
    asyncio.run(runtime.climate.tick())
    return runtime


def _observe(
    runtime: WebRuntime,
    uptime_s: float,
    *,
    detection: bool = True,
    sending: bool = True,
    mic: MicStatus = MicStatus.OK,
) -> None:
    """One round of the failure watch at ``uptime_s``, on a babyphone that has started."""
    runtime.failures.observe(
        BootReading("b", uptime_s),
        boot_done=True,
        maintenance=False,
        detection=detection,
        sending=sending,
        camera=CameraStatus.OK,
        mic=mic,
    )


@pytest.mark.django_db
class TestHealthInState:
    def test_gives_the_parts_and_the_right_to_reboot(self, clock: FakeBootClock) -> None:
        """A detection that stays down is said so, and the parents may restart the babyphone."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        _observe(runtime, 900.0)
        _observe(runtime, 940.0, detection=False)
        _observe(runtime, 990.0, detection=False)
        # WHEN
        state = build_state(runtime)
        # THEN
        assert (state.detection.status, state.detection.warning) == (ComponentStatus.FAILED, FailureNotice.FAILED)
        assert (state.sending.status, state.sending.warning) == (ComponentStatus.OK, FailureNotice.NONE)
        assert state.reboot_allowed is True
        assert state.last_repaired is None

    def test_an_unstable_micro_is_told_with_the_right_to_reboot(self, clock: FakeBootClock) -> None:
        """Three short silences leave the micro ``ok`` now: its warning says why the restart is offered."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        _observe(runtime, 800.0)
        for start_s in (840.0, 880.0, 920.0):
            _observe(runtime, start_s, mic=MicStatus.SILENT)
            _observe(runtime, start_s + 10.0)
        # WHEN
        state = build_state(runtime)
        # THEN
        assert state.mic.warning == FailureNotice.UNSTABLE
        assert state.reboot_allowed is True

    @pytest.mark.parametrize("maintenance", [False, True])
    def test_no_reboot_without_a_reason_to(self, clock: FakeBootClock, maintenance: bool) -> None:
        """Nothing failing, or a maintenance under way: the restart is not offered."""
        # GIVEN
        set_mode_state(maintenance=maintenance)
        runtime = make_runtime(clock)
        _observe(runtime, 900.0)
        if maintenance:
            _observe(runtime, 940.0, sending=False)
            _observe(runtime, 990.0, sending=False)
        # WHEN
        state = build_state(runtime)
        # THEN
        assert state.reboot_allowed is False

    def test_gives_the_last_repair_and_its_age(self, clock: FakeBootClock) -> None:
        """The part repaired last is given with the seconds since, on the boot clock."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        _observe(runtime, 900.0)
        _observe(runtime, 940.0, sending=False)
        _observe(runtime, 960.0)
        clock.uptime_s = 1000.0
        # WHEN
        state = build_state(runtime)
        # THEN
        assert state.last_repaired is not None
        assert (state.last_repaired.part, state.last_repaired.age_s) == (WatchedPart.SENDING, 40.0)

    def test_gives_the_last_image_and_the_lost_internet(self, clock: FakeBootClock) -> None:
        """The age of the last image comes from the camera, the loss of internet from the network."""
        # GIVEN
        set_mode_state()
        camera = FakeCameraProbe(CameraStatus.FAILED)
        camera.image_age_s = 40.0
        network = FakeProbe(internet_lost=True)
        # WHEN
        state = build_state(make_runtime(clock, camera, network))
        # THEN
        assert state.camera.last_image_age_s == 40.0
        assert state.network.internet_lost is True

    def test_correction_applies_at_once_and_changes_the_colour(self, clock: FakeBootClock) -> None:
        """The last measure is corrected without waiting for a new one, and coloured as it is then shown."""
        # GIVEN
        set_mode_state()
        sensor = FakeSensor()
        sensor.room_value = RoomReading(20.0, 48.0)
        runtime = _runtime_with_climate(clock, sensor)
        clock.uptime_s += 30.0
        # WHEN
        before = build_state(runtime).climate
        Preferences.objects.update(temperature_offset_c=0.1)
        after = build_state(runtime).climate
        # THEN
        assert (before.temperature_c, before.temperature_level, before.age_s) == (20.0, ClimateLevel.GREEN, 30.0)
        assert (after.temperature_c, after.temperature_level) == (20.1, ClimateLevel.YELLOW)

    def test_colours_judge_the_value_that_is_shown(self, clock: FakeBootClock) -> None:
        """A tenth of a degree and a whole % are sent, and the colour is the one of what is sent."""
        # GIVEN
        set_mode_state()
        sensor = FakeSensor()
        sensor.room_value = RoomReading(20.04, 39.6)
        # WHEN
        climate = build_state(_runtime_with_climate(clock, sensor)).climate
        # THEN
        assert (climate.temperature_c, climate.temperature_level) == (20.0, ClimateLevel.GREEN)
        assert (climate.humidity, climate.humidity_level) == (40, ClimateLevel.GREEN)

    def test_a_temperature_near_zero_has_no_minus_sign(self, clock: FakeBootClock) -> None:
        """A measure that rounds to zero from below is sent as 0.0, never -0.0."""
        # GIVEN
        set_mode_state()
        sensor = FakeSensor()
        sensor.room_value = RoomReading(-0.04, 48.0)
        # WHEN
        climate = build_state(_runtime_with_climate(clock, sensor)).climate
        # THEN
        assert str(climate.temperature_c) == "0.0"

    @pytest.mark.parametrize("case", ["no watcher", "no reading", "too old"])
    def test_no_climate_without_a_recent_measure(self, clock: FakeBootClock, case: str) -> None:
        """Without a sensor, or with a measure too old, the five fields are ``null`` together."""
        # GIVEN
        set_mode_state()
        sensor = FakeSensor()
        if case == "no reading":
            sensor.room_value = None
        runtime = make_runtime(clock) if case == "no watcher" else _runtime_with_climate(clock, sensor)
        if case == "too old":
            clock.uptime_s += MEASURE_MAX_AGE_S + 1
        # WHEN
        climate = build_state(runtime).climate
        # THEN
        assert list(climate.model_dump().values()) == [None] * 5

    @pytest.mark.parametrize(
        ("board_c", "expected"), [(52.4, (52, False)), (79.4, (79, False)), (79.5, (80, True)), (None, (None, False))]
    )
    def test_hot_board_is_judged_on_the_shown_degree(
        self, clock: FakeBootClock, board_c: float | None, expected: tuple[int | None, bool]
    ) -> None:
        """The chip is given to the degree, and is hot once that degree reaches the limit."""
        # GIVEN
        set_mode_state()
        sensor = FakeSensor()
        sensor.board_value = board_c
        # WHEN
        board = build_state(_runtime_with_climate(clock, sensor)).board
        # THEN
        assert (board.temperature_c, board.hot) == expected

    @pytest.mark.parametrize("synced", [False, True])
    def test_says_whether_the_clock_is_set(
        self, clock: FakeBootClock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, synced: bool
    ) -> None:
        """The app is told whether the time of day of the babyphone can be trusted."""
        # GIVEN
        set_mode_state()
        monkeypatch.setattr(clock_sync, "TIMESYNC_DIR", tmp_path)
        if synced:
            (tmp_path / "synchronized").touch()
        # WHEN
        state = build_state(make_runtime(clock))
        # THEN
        assert state.clock_synced is synced

    def test_reads_the_boot_clock_and_the_settings_once(
        self, clock: FakeBootClock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One state reads the boot clock once and the settings of the parents once, so that its values agree."""
        # GIVEN
        set_mode_state()
        readings: list[BootReading] = []
        read = clock.read

        def counted() -> BootReading:
            readings.append(read())
            return readings[-1]

        monkeypatch.setattr(clock, "read", counted)
        runtime = make_runtime(clock)
        # WHEN
        with CaptureQueriesContext(connection) as queries:
            build_state(runtime)
        # THEN
        assert len(readings) == 1
        assert sum("preferences_preferences" in query["sql"] for query in queries.captured_queries) == 1


@pytest.mark.django_db
class TestCurrentState:
    def test_uses_latest_state_when_recent(self, clock: FakeBootClock) -> None:
        """A state built by the loop less than 2 s ago is given as it is, without reading everything again."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        latest = build_state(runtime)
        runtime.latest_state = latest
        runtime.latest_at_s = 10.0
        set_mode_state(Service.SILENT)
        # WHEN
        state = current_state(runtime, monotonic=lambda: 10.0 + LATEST_STATE_MAX_AGE_S - 0.1)
        # THEN
        assert state is latest
        assert state.mode == "setup"

    @pytest.mark.parametrize("age_s", [LATEST_STATE_MAX_AGE_S, 3.0])
    def test_rebuilds_when_old(self, clock: FakeBootClock, age_s: float) -> None:
        """A state kept for 2 s or more (the loop is late or stopped) is not trusted: everything is read again."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        latest = build_state(runtime)
        runtime.latest_state = latest
        runtime.latest_at_s = 10.0
        set_mode_state(Service.SILENT)
        # WHEN
        state = current_state(runtime, monotonic=lambda: 10.0 + age_s)
        # THEN
        assert state is not latest
        assert state.mode == "silent"

    def test_builds_without_latest_state(self, clock: FakeBootClock) -> None:
        """Before the loop has built a state, the state is read at once."""
        # GIVEN
        set_mode_state()
        runtime = make_runtime(clock)
        # WHEN
        state = current_state(runtime)
        # THEN
        assert state.mode == "setup"


class TestSiesteBlockedBy:
    @pytest.mark.parametrize(
        ("mode", "mic", "recipient_refusal", "expected"),
        [
            (Mode.SETUP, MicStatus.OK, None, []),
            (Mode.SILENT, MicStatus.OK, None, []),
            (Mode.MAINTENANCE, MicStatus.OK, None, [RefusalCode.MAINTENANCE]),
            (Mode.COUNTDOWN, MicStatus.OK, None, [RefusalCode.ALREADY_RUNNING]),
            (Mode.SIESTE, MicStatus.OK, None, [RefusalCode.ALREADY_RUNNING]),
            (Mode.STARTING, MicStatus.UNKNOWN, None, [RefusalCode.MIC_NOT_OK]),
            (
                Mode.SETUP,
                MicStatus.SILENT,
                RefusalCode.NO_RECIPIENT,
                [RefusalCode.MIC_NOT_OK, RefusalCode.NO_RECIPIENT],
            ),
            (Mode.SETUP, MicStatus.OK, RefusalCode.NO_VALID_RECIPIENT, [RefusalCode.NO_VALID_RECIPIENT]),
            (
                Mode.MAINTENANCE,
                MicStatus.TEST_FAILED,
                RefusalCode.NO_RECIPIENT,
                [RefusalCode.MAINTENANCE, RefusalCode.MIC_NOT_OK, RefusalCode.NO_RECIPIENT],
            ),
            (
                Mode.COUNTDOWN,
                MicStatus.OK,
                RefusalCode.NO_RECIPIENT,
                [RefusalCode.ALREADY_RUNNING, RefusalCode.NO_RECIPIENT],
            ),
        ],
    )
    def test_lists_every_reason_in_the_order_of_the_launch(
        self, mode: Mode, mic: MicStatus, recipient_refusal: RefusalCode | None, expected: list[RefusalCode]
    ) -> None:
        """Every reason the launch of the Sieste would be refused is listed, in the order the launch checks them."""
        # WHEN / THEN
        assert sieste_blocked_by(mode, mic, recipient_refusal, setup_open=False) == expected

    def test_setup_network_comes_after_already_running_and_before_the_micro(self) -> None:
        """The setup Wi-Fi is listed where the launch checks it."""
        # WHEN
        reasons = sieste_blocked_by(Mode.SIESTE, MicStatus.SILENT, None, setup_open=True)
        # THEN
        assert reasons == [RefusalCode.ALREADY_RUNNING, RefusalCode.SETUP_NETWORK, RefusalCode.MIC_NOT_OK]


class TestSilentBlockedBy:
    @pytest.mark.parametrize(
        ("mode", "recipient_refusal", "expected"),
        [
            (Mode.SETUP, None, []),
            (Mode.STARTING, None, []),
            (Mode.COUNTDOWN, None, []),
            (Mode.SIESTE, None, []),
            (Mode.SILENT, None, [RefusalCode.ALREADY_RUNNING]),
            (Mode.MAINTENANCE, None, [RefusalCode.MAINTENANCE]),
            (Mode.SETUP, RefusalCode.NO_RECIPIENT, [RefusalCode.NO_RECIPIENT]),
            (Mode.SETUP, RefusalCode.NO_VALID_RECIPIENT, [RefusalCode.NO_VALID_RECIPIENT]),
            (Mode.MAINTENANCE, RefusalCode.NO_RECIPIENT, [RefusalCode.MAINTENANCE, RefusalCode.NO_RECIPIENT]),
            (Mode.SILENT, RefusalCode.NO_RECIPIENT, [RefusalCode.ALREADY_RUNNING, RefusalCode.NO_RECIPIENT]),
        ],
    )
    def test_lists_every_reason_in_the_order_of_the_launch(
        self, mode: Mode, recipient_refusal: RefusalCode | None, expected: list[RefusalCode]
    ) -> None:
        """Every reason the launch of the silent watch would be refused is listed, in the order the launch checks them.

        The micro does not matter: the silent watch does not depend on it.
        """
        # WHEN / THEN
        assert silent_blocked_by(mode, recipient_refusal) == expected
