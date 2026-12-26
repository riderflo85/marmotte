"""Probes of the camera and the network: what the web service cannot see for itself.

The camera is followed by the camera watcher (``marmotte/live/utils/camera_watch.py``), which reads go2rtc: it is a
``CameraProbe``, on the PC as on the Pi. The network has two placeholders until the network lot (9) brings the real
probe: on the PC the simulation file, on the Pi a network taken for working.
"""

from pathlib import Path
from typing import Protocol

from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import read_simulation


class CameraProbe(Protocol):
    """A way to know whether the camera works."""

    def status(self) -> CameraStatus:
        """Return the state of the camera."""
        ...


class NetworkProbe(Protocol):
    """A way to know whether the network works."""

    def status(self) -> ComponentStatus:
        """Return the state of the network."""
        ...


class SimulatedNetworkProbe:
    """The network of the PC, read at each call: failed only with the cable unplugged and no home Wi-Fi."""

    def __init__(self, run_dir: Path) -> None:
        self._run_dir = run_dir

    def status(self) -> ComponentStatus:
        state = read_simulation(self._run_dir)
        if state.cable == "unplugged" and not state.home_wifi:
            return ComponentStatus.FAILED
        return ComponentStatus.OK


class AssumedNetworkProbe:
    """The real network, not checked yet (lot 9): taken for working, since the parents reach the app through it."""

    def status(self) -> ComponentStatus:
        return ComponentStatus.OK


def make_network_probe(simulation: bool, run_dir: Path) -> NetworkProbe:
    """Return the network probe: the simulated one when ``simulation`` is on, the real one otherwise."""
    if simulation:
        return SimulatedNetworkProbe(run_dir)
    return AssumedNetworkProbe()
