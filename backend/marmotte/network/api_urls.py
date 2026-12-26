"""Routes of the network module: /api/networks and /api/setup-wifi, mounted at the root by marmotte/api.py.

The prefixes are given here, not in marmotte/api.py: ninja would add a trailing slash to the empty paths.
"""

from ninja import Router

from marmotte.network.views import network_router
from marmotte.network.views import setup_wifi_router

router = Router()
router.add_router("/networks", network_router)
router.add_router("/setup-wifi", setup_wifi_router)
