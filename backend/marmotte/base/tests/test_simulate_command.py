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
        """The "camera failed" command breaks the simulated camera and leaves the network alone."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("camera", "failed")
        # THEN
        state = read_simulation(_run_dir(settings))
        assert state.camera is ComponentStatus.FAILED
        assert state.network is ComponentStatus.OK

    def test_network_failed_then_ok(self, settings: Settings) -> None:
        """The "network failed" command breaks the simulated network, "network ok" repairs it."""
        # GIVEN
        settings.SIMULATION = True
        # WHEN
        _simulate("network", "failed")
        broken = read_simulation(_run_dir(settings)).network
        _simulate("network", "ok")
        repaired = read_simulation(_run_dir(settings)).network
        # THEN
        assert broken is ComponentStatus.FAILED
        assert repaired is ComponentStatus.OK

    def test_show_prints_the_state(self, settings: Settings) -> None:
        """The "show" command prints the boot identifier, the time since the boot, the camera and the network."""
        # GIVEN: a boot that started 42 s ago, and a broken camera.
        settings.SIMULATION = True
        write_simulation(
            _run_dir(settings),
            SimulationState(
                boot_id="d" * 32,
                boot_monotonic_s=time.monotonic() - 42.0,
                camera=ComponentStatus.FAILED,
                network=ComponentStatus.OK,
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
        assert "network: ok" in out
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
