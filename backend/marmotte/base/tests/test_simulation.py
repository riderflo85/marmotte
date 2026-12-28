from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SIMULATION_FILE_NAME
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation


class TestSimulation:
    def test_creates_a_default_state(self, tmp_path: Path) -> None:
        """Without a file, a state is created and kept: new boot now, camera ok, cable online, home Wi-Fi saved."""
        # WHEN
        state = read_simulation(tmp_path)
        # THEN
        assert state.camera is ComponentStatus.OK
        assert (state.cable, state.home_wifi, state.setup_phones) == ("online", True, 0)
        assert state.saved_wifi == ("Maison",)
        assert len(state.boot_id) == 32
        assert (tmp_path / SIMULATION_FILE_NAME).is_file()
        assert read_simulation(tmp_path) == state

    def test_round_trip(self, tmp_path: Path) -> None:
        """A written state is read back as it was."""
        # GIVEN
        state = SimulationState(
            boot_id="a" * 32,
            boot_monotonic_s=12.5,
            camera=ComponentStatus.FAILED,
            certificate_days=7,
            cable="unplugged",
            home_wifi=False,
            setup_phones=1,
            saved_wifi=("Maison", "Café"),
            clock_synced=False,
        )
        # WHEN
        write_simulation(tmp_path, state)
        # THEN
        assert read_simulation(tmp_path) == state

    def test_new_boot_changes_id_and_instant(self) -> None:
        """A new boot has another identifier and a later instant, and keeps the rest."""
        # GIVEN
        state = SimulationState(boot_id="a" * 32, boot_monotonic_s=0.0, camera=ComponentStatus.FAILED, cable="offline")
        # WHEN
        rebooted = new_boot(state)
        # THEN
        assert rebooted.boot_id != state.boot_id
        assert len(rebooted.boot_id) == 32
        assert rebooted.boot_monotonic_s > state.boot_monotonic_s
        assert replace(rebooted, boot_id=state.boot_id, boot_monotonic_s=0.0) == state

    def test_unreadable_file_is_replaced(self, tmp_path: Path) -> None:
        """A file that is not valid JSON is replaced by a default state."""
        # GIVEN
        (tmp_path / SIMULATION_FILE_NAME).write_text("{not json", encoding="utf-8")
        # WHEN
        state = read_simulation(tmp_path)
        # THEN
        assert state.camera is ComponentStatus.OK
        assert read_simulation(tmp_path) == state

    def test_file_with_a_wrong_content_is_replaced(self, tmp_path: Path) -> None:
        """A file with a missing key or an unknown status is replaced by a default state."""
        # GIVEN
        path = tmp_path / SIMULATION_FILE_NAME
        path.write_text('{"boot_id": "x", "boot_monotonic_s": 1.0, "camera": "broken", "network": "ok"}', "utf-8")
        # WHEN
        first = read_simulation(tmp_path)
        path.write_text('{"boot_id": "x"}', encoding="utf-8")
        second = read_simulation(tmp_path)
        # THEN
        assert first.camera is ComponentStatus.OK
        assert second.camera is ComponentStatus.OK
        assert len(second.boot_id) == 32

    def test_file_without_certificate_keeps_its_boot(self, tmp_path: Path) -> None:
        """A file written before the certificate existed is kept as it is: same boot, no certificate simulated."""
        # GIVEN
        path = tmp_path / SIMULATION_FILE_NAME
        path.write_text(
            '{"boot_id": "x", "boot_monotonic_s": 1.5, "camera": "failed", "network": "ok"}', encoding="utf-8"
        )
        # WHEN
        state = read_simulation(tmp_path)
        # THEN
        assert state == SimulationState(
            boot_id="x",
            boot_monotonic_s=1.5,
            camera=ComponentStatus.FAILED,
            certificate_days=None,
        )
        assert '"boot_id": "x"' in path.read_text(encoding="utf-8")

    def test_wrong_network_values_keep_the_boot(self, tmp_path: Path) -> None:
        """A wrong value of a network field gives its default, without starting the simulated boot again."""
        # GIVEN
        path = tmp_path / SIMULATION_FILE_NAME
        path.write_text(
            '{"boot_id": "x", "boot_monotonic_s": 1.5, "camera": "ok", "cable": "cut", "home_wifi": "no",'
            ' "setup_phones": "two", "saved_wifi": "Maison", "clock_synced": "no"}',
            encoding="utf-8",
        )
        # WHEN
        state = read_simulation(tmp_path)
        # THEN
        assert state == SimulationState(boot_id="x", boot_monotonic_s=1.5, camera=ComponentStatus.OK)

    @pytest.mark.parametrize(
        ("field", "expected"),
        [
            ("", None),
            (', "reset_button_until_s": 12.5', 12.5),
            (', "reset_button_until_s": "soon"', None),
            (', "reset_button_until_s": [1]', None),
            (', "reset_button_until_s": null', None),
        ],
    )
    def test_reset_button_field(self, tmp_path: Path, field: str, expected: float | None) -> None:
        """A file without the field, or with a wrong value, keeps its boot; the button is not held."""
        # GIVEN
        path = tmp_path / SIMULATION_FILE_NAME
        path.write_text(
            f'{{"boot_id": "x", "boot_monotonic_s": 1.5, "camera": "failed", "network": "ok"{field}}}',
            encoding="utf-8",
        )
        # WHEN
        state = read_simulation(tmp_path)
        # THEN
        assert (state.boot_id, state.camera) == ("x", ComponentStatus.FAILED)
        assert state.reset_button_until_s == expected
