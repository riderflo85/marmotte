"""Probes of the camera and the network: what the web service cannot see for itself.

On the PC they read the simulation file; on the Pi they are placeholders until the camera lot (5) and the network lot
(9) bring the real ones.
"""

from pathlib import Path
from typing import Protocol

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import read_simulation


class CameraProbe(Protocol):
    """A way to know whether the camera works."""

    def status(self) -> ComponentStatus:
        """Return the state of the camera."""
        ...


class NetworkProbe(Protocol):
    """A way to know whether the network works."""

    def status(self) -> ComponentStatus:
        """Return the state of the network."""
        ...


class SimulatedCameraProbe:
    """The camera of the PC: its state is the one of the simulation file, read at each call."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir

    def status(self) -> ComponentStatus:
        return read_simulation(self._run_dir).camera


class SimulatedNetworkProbe:
    """The network of the PC: its state is the one of the simulation file, read at each call."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir

    def status(self) -> ComponentStatus:
        return read_simulation(self._run_dir).network


class UncheckedCameraProbe:
    """The real camera, not checked yet (lot 5): its state is unknown."""

    def status(self) -> ComponentStatus:
        return ComponentStatus.UNKNOWN


class AssumedNetworkProbe:
    """The real network, not checked yet (lot 9): taken for working, since the parents reach the app through it."""

    def status(self) -> ComponentStatus:
        return ComponentStatus.OK


def make_probes(simulation: bool, run_dir: Path) -> tuple[CameraProbe, NetworkProbe]:
    """Return the camera and network probes: the simulated ones when ``simulation`` is on, the real ones otherwise."""
    if simulation:
        return SimulatedCameraProbe(run_dir), SimulatedNetworkProbe(run_dir)
    return UncheckedCameraProbe(), AssumedNetworkProbe()
