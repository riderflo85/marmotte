import re
import time
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django import Settings

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SIMULATION_FILE_NAME
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation


def _simulate(*args: str) -> tuple[str, str]:
    """Run ``manage.py simulate`` with ``args``; return what it wrote to stdout and to stderr."""
    out, err = StringIO(), StringIO()
    call_command("simulate", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def _run_dir(settings: Settings) -> Path:
    """The run folder of the test (placed in ``tmp_path`` by the automatic fixture)."""
    return Path(settings.RUN_DIR)


class TestSimulateCommand:
    def test_reboot_changes_boot_id(self, settings: Settings) -> None:
        """The "reboot" command gives the simulated boot a new identifier and a later instant."""
        # GIVEN
        settings.SIMULATION = True
        before = read_simulation(_run_dir(settings))
        # WHEN
        out, err = _simulate("reboot")
        # THEN
        after = read_simulation(_run_dir(settings))
        assert after.boot_id != before.boot_id
        assert after.boot_monotonic_s > before.boot_monotonic_s
        assert after.boot_id in out
        assert err == ""

    def test_camera_failed(self, settings: Settings) -> None:
        """The "camera failed" command breaks the simulated camera and leaves the cable alone."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("camera", "failed")
        # THEN
        state = read_simulation(_run_dir(settings))
        assert state.camera is ComponentStatus.FAILED
        assert state.cable == "online"

    @pytest.mark.parametrize("cable", ["offline", "unplugged", "online"])
    def test_cable(self, settings: Settings, cable: str) -> None:
        """The "cable" command sets the state of the simulated cable."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        out, _err = _simulate("cable", cable)
        # THEN
        assert read_simulation(_run_dir(settings)).cable == cable
        assert out.strip() == f"cable: {cable}"

    def test_clock(self, settings: Settings) -> None:
        """The "clock" command says whether the simulated clock is set, and "show" prints it."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        out, _err = _simulate("clock", "unsynced")
        unsynced = read_simulation(_run_dir(settings)).clock_synced
        shown, _err = _simulate("show")
        _simulate("clock", "synced")
        # THEN
        assert out.strip() == "clock: unsynced"
        assert unsynced is False
        assert "clock: unsynced" in shown
        assert read_simulation(_run_dir(settings)).clock_synced is True

    def test_home_wifi(self, settings: Settings) -> None:
        """The "home-wifi" command removes the simulated home network, or brings it back."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("home-wifi", "off")
        away = read_simulation(_run_dir(settings)).home_wifi
        _simulate("home-wifi", "on")
        # THEN
        assert away is False
        assert read_simulation(_run_dir(settings)).home_wifi is True

    def test_wifi_internet(self, settings: Settings) -> None:
        """The "wifi-internet" command cuts the internet of the simulated Wi-Fi, and "show" prints it."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        out, _err = _simulate("wifi-internet", "off")
        cut = read_simulation(_run_dir(settings)).wifi_internet
        shown, _err = _simulate("show")
        _simulate("wifi-internet", "on")
        # THEN
        assert out.strip() == "wifi internet: off"
        assert cut is False
        assert "wifi internet: off" in shown
        assert read_simulation(_run_dir(settings)).wifi_internet is True

    def test_setup_phone(self, settings: Settings) -> None:
        """The "setup-phone" command connects a phone to the simulated setup Wi-Fi, or disconnects it."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("setup-phone", "on")
        connected = read_simulation(_run_dir(settings)).setup_phones
        _simulate("setup-phone", "off")
        # THEN
        assert connected == 1
        assert read_simulation(_run_dir(settings)).setup_phones == 0

    def test_show_prints_the_state(self, settings: Settings) -> None:
        """The "show" command prints the boot, the uptime, the camera and the network values."""
        # GIVEN: a boot that started 42 s ago, and a broken camera.
        settings.SIMULATION = True
        write_simulation(
            _run_dir(settings),
            SimulationState(
                boot_id="d" * 32,
                boot_monotonic_s=time.monotonic() - 42.0,
                camera=ComponentStatus.FAILED,
                saved_wifi=("Maison", "Café"),
            ),
        )
        # WHEN
        out, err = _simulate("show")
        # THEN
        uptime = re.search(r"^uptime: (\d+) s$", out, re.MULTILINE)
        assert uptime is not None, out
        assert 42 <= int(uptime.group(1)) <= 60
        assert f"boot: {'d' * 32}" in out
        assert "camera: failed" in out
        assert "cable: online" in out
        assert "home wifi: on" in out
        assert "setup phone: off" in out
        assert "saved wifi: Maison, Café" in out
        assert err == ""

    def test_warns_when_simulation_is_off(self, settings: Settings) -> None:
        """Without MARMOTTE_SIMULATION, the command warns that nothing reads the simulation, but still acts."""
        # GIVEN
        settings.SIMULATION = False
        # WHEN
        _out, err = _simulate("camera", "failed")
        # THEN
        assert "MARMOTTE_SIMULATION" in err
        assert read_simulation(_run_dir(settings)).camera is ComponentStatus.FAILED

    def test_writes_in_the_run_dir(self, settings: Settings) -> None:
        """The simulation file lives in the run folder of the settings."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("reboot")
        # THEN
        assert (_run_dir(settings) / SIMULATION_FILE_NAME).is_file()

    def test_unknown_status_is_refused(self, settings: Settings) -> None:
        """A status other than ok or failed is refused, and nothing is written."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN / THEN
        with pytest.raises(CommandError):
            _simulate("camera", "unknown")
        assert not (_run_dir(settings) / SIMULATION_FILE_NAME).exists()

    def test_certificate(self, settings: Settings) -> None:
        """The "certificate" command sets the days left of the simulated certificate, or removes the certificate."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("certificate", "5")
        with_days = read_simulation(_run_dir(settings))
        shown_with_days, _err = _simulate("show")
        _simulate("certificate", "none")
        without = read_simulation(_run_dir(settings))
        shown_without, _err = _simulate("show")
        # THEN
        assert with_days.certificate_days == 5
        assert "certificate: 5 days" in shown_with_days
        assert without.certificate_days is None
        assert "certificate: none" in shown_without
        assert without.camera is with_days.camera
        assert without.boot_id == with_days.boot_id

    def test_certificate_says_one_day_in_the_singular(self, settings: Settings) -> None:
        """The command writes "1 day", and "0 days" for an expired certificate."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        one, _err = _simulate("certificate", "1")
        zero, _err = _simulate("certificate", "0")
        # THEN
        assert one.strip() == "certificate: 1 day"
        assert zero.strip() == "certificate: 0 days"

    @pytest.mark.parametrize("days", ["-1", "soon"])
    def test_certificate_refuses_what_is_not_a_number_of_days(self, settings: Settings, days: str) -> None:
        """A negative number or a word other than "none" is refused, and nothing is written."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN / THEN
        with pytest.raises(CommandError):
            _simulate("certificate", days)
        assert not (_run_dir(settings) / SIMULATION_FILE_NAME).exists()

    def test_reset_button_is_held_for_12_seconds(self, settings: Settings) -> None:
        """The "reset-button" command holds the simulated button for the next 12 seconds, and changes nothing else."""
        # GIVEN
        settings.SIMULATION = True
        before = read_simulation(_run_dir(settings))
        start_s = time.monotonic()
        # WHEN
        out, _ = _simulate("reset-button")
        # THEN
        after = read_simulation(_run_dir(settings))
        assert after.reset_button_until_s is not None
        assert start_s + 12.0 <= after.reset_button_until_s <= time.monotonic() + 12.0
        assert after.boot_id == before.boot_id
        assert "reset button" in out

    def test_climate(self, settings: Settings) -> None:
        """The "climate" command sets the simulated room, or removes its sensor, and "show" prints it."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        out, _err = _simulate("climate", "-5.5", "71")
        warm = read_simulation(_run_dir(settings))
        shown_warm, _err = _simulate("show")
        out_none, _err = _simulate("climate", "none")
        without = read_simulation(_run_dir(settings))
        shown_without, _err = _simulate("show")
        # THEN
        assert (warm.room_temperature_c, warm.room_humidity) == (-5.5, 71.0)
        assert out.strip() == "room: -5.5 °C, 71 %"
        assert "room: -5.5 °C, 71 %" in shown_warm
        assert "board: 52 °C" in shown_warm
        assert (without.room_temperature_c, without.room_humidity) == (None, None)
        assert out_none.strip() == "room: none"
        assert "room: none" in shown_without
        assert without.boot_id == warm.boot_id

    def test_board(self, settings: Settings) -> None:
        """The "board" command sets the temperature of the simulated chip."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        out, _err = _simulate("board", "81.5")
        # THEN
        assert read_simulation(_run_dir(settings)).board_temperature_c == 81.5
        assert out.strip() == "board: 81.5 °C"

    @pytest.mark.parametrize(
        "args",
        [
            ("climate", "warm", "48"),
            ("climate", "nan", "48"),
            ("climate", "19", "inf"),
            ("climate", "19"),
            ("climate", "none", "48"),
            ("climate", "19", "48", "1"),
            ("board", "hot"),
            ("board", "nan"),
            ("board", "none"),
        ],
    )
    def test_climate_refuses_what_is_not_a_number(self, settings: Settings, args: tuple[str, ...]) -> None:
        """A value that is not a finite number, or a wrong count of them, is refused, and nothing is written."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN / THEN
        with pytest.raises(CommandError):
            _simulate(*args)
        assert not (_run_dir(settings) / SIMULATION_FILE_NAME).exists()
