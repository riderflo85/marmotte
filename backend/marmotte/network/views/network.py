from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.network.schemas import ChooseNetworkIn
from marmotte.network.schemas import ChosenOut
from marmotte.network.schemas import JoinFailureOut
from marmotte.network.schemas import NearbyNetworkOut
from marmotte.network.schemas import NearbyOut
from marmotte.network.schemas import NetworksOut
from marmotte.network.schemas import SavedNetworkOut
from marmotte.network.utils.require_watcher import require_watcher
from marmotte.network.utils.watcher import NetworkWatcher

# Every view is ``async``: the operations of the watcher are tasks of the event loop of the web service.
router = Router(tags=["network"])


def nearby_out(watcher: NetworkWatcher) -> list[NearbyNetworkOut]:
    """Give the networks of the last search as the API shows them."""
    return [NearbyNetworkOut.from_orm(network) for network in watcher.nearby()]


def failure_out(watcher: NetworkWatcher) -> JoinFailureOut | None:
    """Give the last failed choice as the API shows it."""
    failure = watcher.last_failure
    return None if failure is None else JoinFailureOut.from_orm(failure)


async def choose_network(payload: ChooseNetworkIn) -> Status[ChosenOut]:
    """Join or save the chosen network, as the watcher decides."""
    joining = await require_watcher().choose(payload.ssid, payload.password, hidden=payload.hidden)
    return Status(202, ChosenOut(joining=joining))


@router.get("", response={200: NetworksOut, 401: ErrorOut, 503: ErrorOut})
async def get_networks(request: HttpRequest) -> NetworksOut:
    """Give the saved networks, the one in use first then by name, and what became of the last choice."""
    watcher = require_watcher()
    used = watcher.status().ssid
    saved = sorted(await watcher.saved(), key=lambda network: (network.ssid != used, network.ssid.casefold()))
    return NetworksOut(
        saved=[SavedNetworkOut(id=network.id, ssid=network.ssid, in_use=network.ssid == used) for network in saved],
        setup_open=watcher.setup_open,
        joining=watcher.joining,
        last_failure=failure_out(watcher),
    )


@router.get("/nearby", response={200: NearbyOut, 401: ErrorOut, 503: ErrorOut})
async def get_nearby_networks(request: HttpRequest) -> NearbyOut:
    """Give the networks of the last search, without starting one."""
    watcher = require_watcher()
    return NearbyOut(networks=nearby_out(watcher), scanning=watcher.scanning)


@router.post("/scan", response={202: None, 401: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_network_scan(request: HttpRequest) -> Status[None]:
    """Start a search and answer at once: it lasts longer than the app waits, and may cut the Wi-Fi of the phone."""
    require_watcher().scan()
    return Status(202, None)


@router.post("/touch", response={204: None, 401: ErrorOut, 503: ErrorOut})
async def post_network_touch(request: HttpRequest) -> Status[None]:
    """Note that a parent just touched the screen of the networks."""
    require_watcher().touch()
    return Status(204, None)


@router.post("", response={202: ChosenOut, 401: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_network(request: HttpRequest, payload: ChooseNetworkIn) -> Status[ChosenOut]:
    """Join the network when the setup Wi-Fi is open (the answer comes first), else save it without trying it."""
    return await choose_network(payload)


@router.post("/{network_id}/remove", response={204: None, 401: ErrorOut, 404: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_network_removal(request: HttpRequest, network_id: str) -> Status[None] | Status[ErrorOut]:
    """Delete a saved network; refused (409, ``network_in_use``) for the one the babyphone is on."""
    if not await require_watcher().remove(network_id):
        return Status(404, ErrorOut(detail="No network has this identifier.", code="not_found"))
    return Status(204, None)
