"""The network of the Pi until the ``nmcli`` version replaces it: nothing can be read, so nothing is ever changed."""

from marmotte.network.utils.control import InternetProbe
from marmotte.network.utils.control import NetworkControl
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork


class PendingNetworkControl(NetworkControl, InternetProbe):
    """Replaced by the ``nmcli`` version. It reads nothing and lists nothing; without a reading, nothing is changed."""

    async def read(self) -> NetworkReading:
        raise NetworkUnavailable("the network of the Pi is not read yet")

    async def saved(self) -> list[SavedNetwork]:
        raise NetworkUnavailable("the network of the Pi is not read yet")

    async def reachable(self, interface: str) -> bool:
        return False
