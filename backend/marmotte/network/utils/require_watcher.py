"""The network watcher that the routes drive."""

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.network.utils.watcher import NetworkWatcher
from marmotte.status.runtime import get_runtime


def require_watcher() -> NetworkWatcher:
    """Return the watcher of the runtime, or refuse (``network_unavailable``) when there is none."""
    watcher = get_runtime().network_watcher
    if watcher is None:
        raise ActionRefused(RefusalCode.NETWORK_UNAVAILABLE, "the network cannot be asked")
    return watcher
