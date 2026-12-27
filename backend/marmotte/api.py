"""HTTP API of Marmotte: gathers the router of each module."""

from django.http import HttpRequest
from django.http import HttpResponse
from ninja import NinjaAPI
from ninja.errors import AuthenticationError
from ninja.operation import Operation

from marmotte.__version__ import __version__
from marmotte.base.api_urls import router as base_router
from marmotte.base.schemas import ErrorOut
from marmotte.base.utils.errors import ActionRefused
from marmotte.base.utils.errors import refusal_status
from marmotte.common.enums import RefusalCode
from marmotte.live.api_urls import router as live_router
from marmotte.modes.api_urls import router as modes_router
from marmotte.nest.api_urls import router as nest_router
from marmotte.nest.utils.auth import DeviceKeyAuth
from marmotte.network.api_urls import router as network_router
from marmotte.notifications.api_urls import router as notifications_router
from marmotte.phones.api_urls import router as phones_router
from marmotte.preferences.api_urls import router as preferences_router
from marmotte.status.api_urls import router as status_router


class MarmotteApi(NinjaAPI):
    """The API, with the name of each view as the operation id of its route (``get_state``, not the module path)."""

    def get_openapi_operation_id(self, operation: Operation) -> str:
        """Name the operation after its view, so that the client generated from the schema has short method names."""
        return operation.view_func.__name__


# The authentication is on the whole API: a route is public only if it says so (``auth=``).
api = MarmotteApi(title="Marmotte", version=__version__, auth=DeviceKeyAuth())


@api.exception_handler(ActionRefused)
def refused(request: HttpRequest, refusal: ActionRefused) -> HttpResponse:
    """Answer a refusal that no view caught, such as one of the authentication."""
    return api.create_response(request, ErrorOut.from_refusal(refusal).model_dump(), status=refusal_status(refusal))


@api.exception_handler(AuthenticationError)
def not_paired(request: HttpRequest, error: AuthenticationError) -> HttpResponse:
    """Answer the same way to a missing key, an unknown one and the one of a removed device."""
    return refused(request, ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired."))


api.add_router("", base_router)
api.add_router("", nest_router)
api.add_router("/notifications", notifications_router)
api.add_router("", preferences_router)
api.add_router("", phones_router)
api.add_router("", status_router)
api.add_router("", live_router)
api.add_router("/modes", modes_router)
api.add_router("", network_router)
