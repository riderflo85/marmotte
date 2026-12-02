"""Routes of the status module: /api/state, /api/mic-test and /api/camera, mounted at the root by marmotte/api.py.

The prefixes are given here, not in marmotte/api.py: ninja joins the prefixes of nested routers with a slash, so the
empty path of a view would end up as ``/api/state/``, which Django answers with a redirect.
"""

from ninja import Router

from marmotte.status.views import camera_router
from marmotte.status.views import mic_test_router
from marmotte.status.views import state_router

router = Router()
router.add_router("/state", state_router)
router.add_router("/mic-test", mic_test_router)
router.add_router("/camera", camera_router)
