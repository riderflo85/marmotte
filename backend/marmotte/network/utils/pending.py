"""The network of the Pi until the ``nmcli`` version replaces it: nothing can be read, so nothing is ever changed."""

from marmotte.network.utils.control import InternetProbe
from marmotte.network.utils.control import NetworkControl
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable


class PendingNetworkControl(NetworkControl, InternetProbe):
    """Replaced by the ``nmcli`` version. Without a reading, the watcher calls nothing else of it."""

    async def read(self) -> NetworkReading:
        raise NetworkUnavailable("the network of the Pi is not read yet")

    async def reachable(self, interface: str) -> bool:
        return False
