"""HTTP API of Marmotte: gathers the router of each module."""

from ninja import NinjaAPI

from marmotte.__version__ import __version__
from marmotte.base.api_urls import router as base_router
from marmotte.live.api_urls import router as live_router
from marmotte.modes.api_urls import router as modes_router
from marmotte.notifications.api_urls import router as notifications_router
from marmotte.phones.api_urls import router as phones_router
from marmotte.preferences.api_urls import router as preferences_router
from marmotte.status.api_urls import router as status_router

api = NinjaAPI(title="Marmotte", version=__version__)
api.add_router("", base_router)
api.add_router("/notifications", notifications_router)
api.add_router("", preferences_router)
api.add_router("", phones_router)
api.add_router("", status_router)
api.add_router("", live_router)
api.add_router("/modes", modes_router)
