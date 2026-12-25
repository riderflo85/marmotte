"""Routes of the nest module: /api/pairing and /api/nest, mounted at the root by marmotte/api.py.

The prefixes are given here, not in marmotte/api.py: ninja would add a trailing slash to the empty paths.
"""

from ninja import Router

from marmotte.nest.views import invitation_router
from marmotte.nest.views import nest_router
from marmotte.nest.views import pairing_router

router = Router()
router.add_router("/pairing", pairing_router)
router.add_router("/nest", nest_router)
router.add_router("/nest/invitations", invitation_router)
