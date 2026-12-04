"""Routes of the live module: the relay of the WebRTC negotiation, mounted by marmotte/api.py.

The prefix is given here, not in marmotte/api.py, like for the status module: the module is mounted under the empty
prefix, so that ninja does not add a slash to the paths of the routes.
"""

from ninja import Router

from marmotte.live.views import offer_router

router = Router()
router.add_router("/live", offer_router)
