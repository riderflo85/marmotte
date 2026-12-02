import pytest

from marmotte.common.boot import BootReading
from marmotte.common.enums import Mode
from marmotte.common.enums import Service
from marmotte.modes.utils.machine import STARTUP_MAX_S
from marmotte.modes.utils.machine import ModeSnapshot
from marmotte.modes.utils.machine import countdown_remaining_s
from marmotte.modes.utils.machine import effective_mode
from marmotte.modes.utils.machine import in_service
from marmotte.modes.utils.machine import startup_remaining_s

CURRENT_BOOT = "b2"
"""Identifier of the boot the tests are running in."""


def _snapshot(
    service: Service,
    boot_id: str = CURRENT_BOOT,
    countdown_ends_at_s: float | None = None,
    countdown_s: int = 30,
    maintenance: bool = False,
) -> ModeSnapshot:
    """Build a snapshot of the mode state, by default with the start of the current boot done."""
    return ModeSnapshot(
        service=service,
        boot_id=boot_id,
        countdown_ends_at_s=countdown_ends_at_s,
        countdown_s=countdown_s,
        maintenance=maintenance,
    )


class TestEffectiveMode:
    @pytest.mark.parametrize(
        ("state", "uptime_s", "expected"),
        [
            # Maintenance wins over everything, whatever the service and the boot.
            (_snapshot(Service.NONE, maintenance=True), 10.0, Mode.MAINTENANCE),
            (_snapshot(Service.SIESTE, maintenance=True), 500.0, Mode.MAINTENANCE),
            (_snapshot(Service.SILENT, boot_id="b1", maintenance=True), 10.0, Mode.MAINTENANCE),
            # The start of this boot is not done (the state was written during another boot).
            (_snapshot(Service.SILENT, boot_id="b1"), 10.0, Mode.SILENT),
            (_snapshot(Service.SIESTE, boot_id="b1"), 10.0, Mode.STARTING),
            (_snapshot(Service.SIESTE, boot_id="b1", countdown_s=30), 149.9, Mode.STARTING),
            (_snapshot(Service.SIESTE, boot_id="b1", countdown_s=30), 150.0, Mode.SIESTE),
            (_snapshot(Service.NONE, boot_id="b1"), 500.0, Mode.STARTING),
            # The start of this boot is done.
            (_snapshot(Service.NONE), 10.0, Mode.SETUP),
            (_snapshot(Service.SILENT), 10.0, Mode.SILENT),
            (_snapshot(Service.SIESTE, countdown_ends_at_s=100.0), 99.9, Mode.COUNTDOWN),
            (_snapshot(Service.SIESTE, countdown_ends_at_s=100.0), 100.0, Mode.SIESTE),
            (_snapshot(Service.SIESTE), 10.0, Mode.SIESTE),
        ],
        ids=[
            "maintenance-none",
            "maintenance-sieste-late",
            "maintenance-silent-before-start",
            "silent-before-start",
            "sieste-before-start",
            "sieste-just-before-fallback",
            "sieste-at-fallback",
            "none-before-start-never-resumes",
            "none-after-start",
            "silent-after-start",
            "sieste-in-countdown",
            "sieste-countdown-over",
            "sieste-without-end",
        ],
    )
    def test_cases(self, state: ModeSnapshot, uptime_s: float, expected: Mode) -> None:
        """The mode follows the service, the boot handled by the web and the time since the boot."""
        # GIVEN
        boot = BootReading(boot_id=CURRENT_BOOT, uptime_s=uptime_s)
        # WHEN
        mode = effective_mode(state, boot)
        # THEN
        assert mode == expected

    def test_fallback_follows_the_countdown_duration(self) -> None:
        """Without the web, the detection resumes the sieste STARTUP_MAX_S plus the countdown after the boot."""
        # GIVEN
        state = _snapshot(Service.SIESTE, boot_id="b1", countdown_s=60)
        # WHEN
        before = effective_mode(state, BootReading(CURRENT_BOOT, STARTUP_MAX_S + 59.9))
        after = effective_mode(state, BootReading(CURRENT_BOOT, STARTUP_MAX_S + 60.0))
        # THEN
        assert before == Mode.STARTING
        assert after == Mode.SIESTE


class TestRemaining:
    def test_countdown_remaining(self) -> None:
        """The countdown has seconds left only while the mode is the countdown."""
        # GIVEN
        in_countdown = _snapshot(Service.SIESTE, countdown_ends_at_s=100.0)
        boot = BootReading(boot_id=CURRENT_BOOT, uptime_s=75.5)
        # WHEN
        remaining = countdown_remaining_s(in_countdown, boot)
        # THEN
        assert remaining == pytest.approx(24.5)

    def test_countdown_remaining_is_none_outside_the_countdown(self) -> None:
        """Once the countdown is over, the sieste has no seconds left to count."""
        # GIVEN
        in_sieste = _snapshot(Service.SIESTE, countdown_ends_at_s=100.0)
        boot = BootReading(boot_id=CURRENT_BOOT, uptime_s=100.0)
        # WHEN / THEN
        assert countdown_remaining_s(in_sieste, boot) is None

    @pytest.mark.parametrize(("uptime_s", "expected"), [(30.0, 90.0), (130.0, 0.0)], ids=["waiting", "overdue"])
    def test_startup_remaining(self, uptime_s: float, expected: float) -> None:
        """The wait for the start never goes below zero."""
        # GIVEN
        state = _snapshot(Service.SIESTE, boot_id="b1")
        boot = BootReading(boot_id=CURRENT_BOOT, uptime_s=uptime_s)
        # WHEN
        remaining = startup_remaining_s(state, boot)
        # THEN
        assert remaining == pytest.approx(expected)

    def test_startup_remaining_is_none_outside_the_start(self) -> None:
        """Once the web has done the start, there is no wait left to show."""
        # GIVEN
        state = _snapshot(Service.NONE)
        boot = BootReading(boot_id=CURRENT_BOOT, uptime_s=30.0)
        # WHEN / THEN
        assert startup_remaining_s(state, boot) is None


class TestInService:
    @pytest.mark.parametrize(
        ("service", "expected"),
        [(Service.NONE, False), (Service.SIESTE, True), (Service.SILENT, True)],
    )
    def test_cases(self, service: Service, expected: bool) -> None:
        """A phone launched a mode, kept across a reboot, as soon as the service is not none."""
        # GIVEN / WHEN / THEN
        assert in_service(_snapshot(service)) is expected
