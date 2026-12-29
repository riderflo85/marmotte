from dataclasses import replace
from pathlib import Path

import pytest
from pytest_django import Settings

from marmotte.common.clock_sync import clock_synced
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation


@pytest.fixture
def timesync_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """An existing and empty folder in place of the one of ``systemd-timesyncd``."""
    folder = tmp_path / "systemd-timesync"
    folder.mkdir()
    monkeypatch.setattr("marmotte.common.clock_sync.TIMESYNC_DIR", folder)
    return folder


class TestClockSynced:
    def test_synced_once_the_file_exists(self, timesync_dir: Path) -> None:
        """The file that systemd creates at the first synchronisation of the boot says the clock is set."""
        # GIVEN
        (timesync_dir / "synchronized").touch()
        # WHEN / THEN
        assert clock_synced() is True

    def test_not_synced_without_the_file(self, timesync_dir: Path) -> None:
        """``systemd-timesyncd`` runs but has not synchronised yet: the clock is not set."""
        # WHEN / THEN
        assert clock_synced() is False

    def test_synced_without_timesyncd(self, timesync_dir: Path) -> None:
        """A machine without the folder sets its clock another way: it is taken as set."""
        # GIVEN
        timesync_dir.rmdir()
        # WHEN / THEN
        assert clock_synced() is True

    @pytest.mark.parametrize("synced", [True, False])
    def test_simulation_says_it(self, settings: Settings, timesync_dir: Path, synced: bool) -> None:
        """In simulation, the simulation file decides, whatever the machine says."""
        # GIVEN
        settings.SIMULATION = True
        state = read_simulation(settings.RUN_DIR)
        write_simulation(settings.RUN_DIR, replace(state, clock_synced=synced))
        # WHEN / THEN
        assert clock_synced() is synced
