from django.conf import settings
from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.network.schemas import ChooseNetworkIn
from marmotte.network.schemas import ChosenOut
from marmotte.network.schemas import SetupWifiOut
from marmotte.network.utils.require_watcher import require_watcher
from marmotte.network.utils.setup_auth import SetupWifiAuth
from marmotte.network.views.network import choose_network
from marmotte.network.views.network import failure_out
from marmotte.network.views.network import nearby_out
from marmotte.status.runtime import get_runtime

router = Router(tags=["network"], auth=SetupWifiAuth())


@router.get("", response={200: SetupWifiOut, 403: ErrorOut, 503: ErrorOut})
async def get_setup_wifi(request: HttpRequest) -> SetupWifiOut:
    """Give what the setup page shows: nothing about the nest, the devices or the networks out of range."""
    watcher = require_watcher()
    certificates = get_runtime().certificate_watcher
    return SetupWifiOut(
        networks=nearby_out(watcher),
        scanning=watcher.scanning,
        joining=watcher.joining,
        last_failure=failure_out(watcher),
        app_url=settings.APP_URL,
        certificate_ends_at=None if certificates is None else certificates.not_after(),
    )


@router.post("/scan", response={202: None, 403: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_setup_wifi_scan(request: HttpRequest) -> Status[None]:
    """Start a search and answer at once: the setup Wi-Fi is cut while it lasts."""
    require_watcher().scan()
    return Status(202, None)


@router.post("/touch", response={204: None, 403: ErrorOut, 503: ErrorOut})
async def post_setup_wifi_touch(request: HttpRequest) -> Status[None]:
    """Note that a parent just touched the setup page."""
    require_watcher().touch()
    return Status(204, None)


@router.post("/join", response={202: ChosenOut, 403: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_setup_wifi_join(request: HttpRequest, payload: ChooseNetworkIn) -> Status[ChosenOut]:
    """Join the chosen network: the answer comes first, then the setup Wi-Fi closes."""
    return await choose_network(payload)
