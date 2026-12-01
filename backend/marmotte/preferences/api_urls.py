"""Routes of the preferences module: /api/preferences, mounted at the root by marmotte/api.py.

The prefix is given here, not in marmotte/api.py: ninja joins the prefixes of nested routers with a slash, so the empty
path of the view would end up as ``/api/preferences/``, which Django answers with a redirect.
"""

from ninja import Router

from marmotte.preferences.views import preferences_router

router = Router()
router.add_router("/preferences", preferences_router)
