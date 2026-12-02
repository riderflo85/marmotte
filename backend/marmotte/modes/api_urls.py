"""Routes of the modes module: /api/modes/…, mounted under ``/modes`` by marmotte/api.py."""

from ninja import Router

from marmotte.modes.views import modes_router

router = Router()
router.add_router("", modes_router)
