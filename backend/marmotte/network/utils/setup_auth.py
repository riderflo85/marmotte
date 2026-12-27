"""Who calls the routes of the setup page: a phone on the setup Wi-Fi, paired or not."""

from django.http import HttpRequest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.network.constants import SETUP_ADDRESS
from marmotte.network.utils.require_watcher import require_watcher

SETUP_HEADER = "X-Marmotte-Setup"
"""Header that nginx sets on the setup Wi-Fi only, and erases everywhere else."""
SETUP_ORIGIN = f"http://{SETUP_ADDRESS}"
"""The ``Origin`` of the writes of the setup page."""


class SetupWifiAuth:
    """The authentication of the setup page: no key, but the open setup Wi-Fi, and its own origin for a write."""

    def __call__(self, request: HttpRequest) -> bool:
        closed = ActionRefused(RefusalCode.SETUP_WIFI_CLOSED, "The setup Wi-Fi is not open.")
        if request.headers.get(SETUP_HEADER) != "1":
            raise closed
        if not require_watcher().setup_open:
            raise closed
        # A read needs none: a browser sends no ``Origin`` when a page reads its own address.
        if request.method not in ("GET", "HEAD") and request.headers.get("Origin") != SETUP_ORIGIN:
            raise ActionRefused(RefusalCode.CROSS_SITE, "This request does not come from the setup page.")
        return True
