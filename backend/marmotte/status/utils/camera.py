"""Action of the parents on the camera: accepting its failure."""

import logging

from django.db import transaction

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState

logger = logging.getLogger(__name__)


def accept_camera_failure(camera: CameraStatus) -> ModeState:
    """Accept the failure of the camera (D104), so that the app stops warning about it; return the row as written.

    ``camera`` is the state of the camera now. Refused with ``CAMERA_NOT_FAILED`` unless it is ``FAILED``: there is no
    failure to accept when the camera works, sleeps (``STANDBY``, on demand) or is not known to fail. Accepting a
    failure that is accepted already leaves it so. The loop of the web clears it as soon as the camera is back (``OK``).
    An acceptance writes one INFO line in the log, a refusal none.
    """
    if camera != CameraStatus.FAILED:
        raise ActionRefused(RefusalCode.CAMERA_NOT_FAILED, f"The camera is not failed ({camera.value}).")
    with transaction.atomic():
        state = ModeState.load()
        state.camera_failure_accepted = True
        state.save()
    logger.info("Camera failure accepted")
    return state
