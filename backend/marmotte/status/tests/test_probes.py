from dataclasses import replace
from pathlib import Path

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation
from marmotte.status.utils.probes import AssumedNetworkProbe
from marmotte.status.utils.probes import SimulatedCameraProbe
from marmotte.status.utils.probes import SimulatedNetworkProbe
from marmotte.status.utils.probes import UncheckedCameraProbe
from marmotte.status.utils.probes import make_probes


class TestProbes:
    def test_simulated_camera_follows_file(self, tmp_path: Path) -> None:
        """The simulated camera says what the simulation file says, each time it is asked."""
        # GIVEN
        state = read_simulation(tmp_path)
        probe = SimulatedCameraProbe(tmp_path)
        # WHEN
        before = probe.status()
        write_simulation(tmp_path, replace(state, camera=ComponentStatus.FAILED))
        # THEN
        assert before is ComponentStatus.OK
        assert probe.status() is ComponentStatus.FAILED

    def test_simulated_network_follows_file(self, tmp_path: Path) -> None:
        """The simulated network says what the simulation file says, each time it is asked."""
        # GIVEN
        state = read_simulation(tmp_path)
        probe = SimulatedNetworkProbe(tmp_path)
        # WHEN
        before = probe.status()
        write_simulation(tmp_path, replace(state, network=ComponentStatus.UNKNOWN))
        # THEN
        assert before is ComponentStatus.OK
        assert probe.status() is ComponentStatus.UNKNOWN

    def test_unchecked_camera_is_unknown(self) -> None:
        """Until the camera lot, the real camera is not checked: unknown."""
        # WHEN / THEN
        assert UncheckedCameraProbe().status() is ComponentStatus.UNKNOWN

    def test_assumed_network_is_ok(self) -> None:
        """Until the network lot, the network is taken for working: ok."""
        # WHEN / THEN
        assert AssumedNetworkProbe().status() is ComponentStatus.OK

    def test_make_probes_in_simulation(self, tmp_path: Path) -> None:
        """In simulation, the probes are the simulated ones."""
        # WHEN
        camera, network = make_probes(True, tmp_path)
        # THEN
        assert isinstance(camera, SimulatedCameraProbe)
        assert isinstance(network, SimulatedNetworkProbe)

    def test_make_probes_outside_simulation(self, tmp_path: Path) -> None:
        """Outside simulation, the camera is unchecked and the network assumed, and no file is read."""
        # WHEN
        camera, network = make_probes(False, tmp_path)
        # THEN
        assert isinstance(camera, UncheckedCameraProbe)
        assert isinstance(network, AssumedNetworkProbe)
        assert list(tmp_path.iterdir()) == []
