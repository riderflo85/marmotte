"""Routes of the phones module: /api/phones, mounted at the root by marmotte/api.py.

The prefix is given here, not in marmotte/api.py: ninja joins the prefixes of nested routers with a slash, so the empty
path of the list would end up as ``/api/phones/``, which Django answers with a redirect.
"""

from ninja import Router

from marmotte.phones.views import phones_router

router = Router()
router.add_router("/phones", phones_router)
