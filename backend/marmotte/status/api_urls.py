"""Routes of the status module: the state and its events, the noise test, the camera and the reboot.

They are mounted by marmotte/api.py, the prefixes being given here and not there: ninja joins the prefixes of nested
routers with a slash, so the empty path of a view would end up as ``/api/state/``, which Django answers with a redirect.
"""

from ninja import Router

from marmotte.status.views import camera_router
from marmotte.status.views import events_router
from marmotte.status.views import mic_test_router
from marmotte.status.views import reboot_router
from marmotte.status.views import state_router

router = Router()
router.add_router("/state", state_router)
router.add_router("/state/events", events_router)
router.add_router("/mic-test", mic_test_router)
router.add_router("/camera", camera_router)
router.add_router("/reboot", reboot_router)
