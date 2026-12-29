import logging

from asgiref.sync import sync_to_async
from django.http import HttpRequest
from ninja import Router
from ninja import Status

from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import effective_mode
from marmotte.nest.utils.auth import calling_phone
from marmotte.status.runtime import get_runtime
from marmotte.status.utils.reboot import REBOOT_ONCE_S
from marmotte.status.utils.reboot import reboot_refusal
from marmotte.status.utils.systemctl import SystemctlFailed

logger = logging.getLogger(__name__)

router = Router(tags=["status"])


@router.post("", response={202: None, 401: ErrorOut, 409: ErrorOut, 503: ErrorOut})
async def post_reboot(request: HttpRequest) -> Status[None] | Status[ErrorOut]:
    """Restart the Pi: 202 once systemd was asked, the live then drops until the babyphone is back.

    Refused when nothing that a reboot may repair is failing (409, ``reboot_not_needed``) and during an update (409,
    ``maintenance``); 503 (``reboot_unavailable``) when systemd could not be asked. A request that follows an accepted
    one of the same boot within ``REBOOT_ONCE_S`` is 202 and asks nothing.
    """
    runtime = get_runtime()
    phone = calling_phone(request)
    boot = runtime.boot_clock.read()
    mode = await sync_to_async(lambda: effective_mode(ModeState.load().snapshot(), boot))()
    # No await from here to the note below: two requests that arrive together ask systemd once.
    asked = runtime.reboot_asked
    if asked is not None and asked.boot_id == boot.boot_id and boot.uptime_s - asked.uptime_s < REBOOT_ONCE_S:
        logger.warning("Reboot already under way, asked again by device %s", phone.pk)
        return Status(202, None)
    code = reboot_refusal(mode, runtime.failures)
    if code is not None:
        return refusal_response(ActionRefused(code, "The babyphone cannot be restarted now."))
    runtime.reboot_asked = boot
    # Before the command: the shutdown may stop this process as soon as it is run.
    logger.warning("Reboot asked by device %s", phone.pk)
    done = False
    try:
        await runtime.reboot()
        done = True
    except SystemctlFailed as error:
        logger.error("The reboot could not be asked: %s", error)
        return refusal_response(ActionRefused(RefusalCode.REBOOT_UNAVAILABLE, "systemd did not accept the reboot."))
    finally:
        # A failed command, or one cancelled because the phone left, can be tried again.
        if not done:
            runtime.reboot_asked = None
    return Status(202, None)
