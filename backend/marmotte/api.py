"""HTTP API of Marmotte: gathers the router of each module."""

from ninja import NinjaAPI
from ninja.operation import Operation

from marmotte.__version__ import __version__
from marmotte.base.api_urls import router as base_router
from marmotte.live.api_urls import router as live_router
from marmotte.modes.api_urls import router as modes_router
from marmotte.notifications.api_urls import router as notifications_router
from marmotte.phones.api_urls import router as phones_router
from marmotte.preferences.api_urls import router as preferences_router
from marmotte.status.api_urls import router as status_router


class MarmotteApi(NinjaAPI):
    """The API, with the name of each view as the operation id of its route (``get_state``, not the module path)."""

    def get_openapi_operation_id(self, operation: Operation) -> str:
        """Name the operation after its view, so that the client generated from the schema has short method names."""
        return operation.view_func.__name__


api = MarmotteApi(title="Marmotte", version=__version__)
api.add_router("", base_router)
api.add_router("/notifications", notifications_router)
api.add_router("", preferences_router)
api.add_router("", phones_router)
api.add_router("", status_router)
api.add_router("", live_router)
api.add_router("/modes", modes_router)
