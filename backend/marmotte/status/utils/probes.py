"""Probes of the camera and the network: what the web service cannot see for itself.

The camera is followed by the camera watcher (``marmotte/live/utils/camera_watch.py``), which reads go2rtc: it is a
``CameraProbe``, on the PC as on the Pi. The network is followed by the network watcher
(``marmotte/network/utils/watcher.py``): it is a ``NetworkProbe``.
"""

from typing import Protocol

from marmotte.common.enums import CameraStatus
from marmotte.network.utils.watcher import NetworkStatus


class CameraProbe(Protocol):
    """A way to know whether the camera works."""

    def status(self) -> CameraStatus:
        """Return the state of the camera."""
        ...

    def last_image_age_s(self) -> float | None:
        """Return the seconds since the last image of a failed camera; ``None`` otherwise."""
        ...


class NetworkProbe(Protocol):
    """A way to know whether the network works, and how the babyphone is reached."""

    def status(self) -> NetworkStatus:
        """Return the state of the network."""
        ...
