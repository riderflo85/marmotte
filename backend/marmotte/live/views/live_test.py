"""The test page of the live: one static file served as it is, when the setting is on.

A plain Django view, not a django-ninja route: it gives a page, not an API. The file lives in
``marmotte/live/live_test/`` and is hand-written, with no template and no build step. It stands in for the screen of
the live of the app (lot 6): it opens the live in a phone or PC browser and shows how long the first image takes.
"""

from pathlib import Path

from django.conf import settings
from django.http import Http404
from django.http import HttpRequest
from django.http import HttpResponse
from django.views.decorators.http import require_safe

LIVE_TEST_DIR = Path(__file__).resolve().parent.parent / "live_test"
"""Folder of the file of the test page, next to the ``views`` folder."""


@require_safe
def live_test_index(request: HttpRequest) -> HttpResponse:
    """Serve the page that opens the live and follows the state, or answer 404 when ``LIVE_TEST_PAGE`` is off."""
    if not settings.LIVE_TEST_PAGE:
        raise Http404("The live test page is off.")
    return HttpResponse((LIVE_TEST_DIR / "index.html").read_bytes(), content_type="text/html; charset=utf-8")
