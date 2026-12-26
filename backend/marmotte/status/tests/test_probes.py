from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.status.utils.probes import AssumedNetworkProbe
from marmotte.status.utils.probes import SimulatedNetworkProbe
from marmotte.status.utils.probes import make_network_probe


class TestNetworkProbes:
    @pytest.mark.parametrize(
        ("cable", "home_wifi", "expected"),
        [
            ("online", False, ComponentStatus.OK),
            ("offline", False, ComponentStatus.OK),
            ("unplugged", True, ComponentStatus.OK),
            ("unplugged", False, ComponentStatus.FAILED),
        ],
    )
    def test_simulated_network_follows_file(
        self, tmp_path: Path, cable: str, home_wifi: bool, expected: ComponentStatus
    ) -> None:
        """The simulated network fails only with the cable unplugged and no home Wi-Fi, as the file says now."""
        # GIVEN
        state = read_simulation(tmp_path)
        probe = SimulatedNetworkProbe(tmp_path)
        # WHEN
        write_simulation(tmp_path, replace(state, cable=cable, home_wifi=home_wifi))
        # THEN
        assert probe.status() is expected

    def test_assumed_network_is_ok(self) -> None:
        """Until the network lot, the network is taken for working: ok."""
        # WHEN / THEN
        assert AssumedNetworkProbe().status() is ComponentStatus.OK

    def test_make_network_probe_in_simulation(self, tmp_path: Path) -> None:
        """In simulation, the network probe is the simulated one."""
        # WHEN
        network = make_network_probe(True, tmp_path)
        # THEN
        assert isinstance(network, SimulatedNetworkProbe)

    def test_make_network_probe_outside_simulation(self, tmp_path: Path) -> None:
        """Outside simulation, the network is assumed, and no file is read."""
        # WHEN
        network = make_network_probe(False, tmp_path)
        # THEN
        assert isinstance(network, AssumedNetworkProbe)
        assert list(tmp_path.iterdir()) == []
