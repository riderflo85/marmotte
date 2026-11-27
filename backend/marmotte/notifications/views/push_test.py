"""The test page of the Web Push notifications: three static files served as they are, when the setting is on.

Plain Django views, not django-ninja routes: they give a page and its service worker, not an API. The files live in
``marmotte/notifications/push_test/`` and are hand-written, with no template and no build step.
"""

from pathlib import Path

from django.conf import settings
from django.http import Http404
from django.http import HttpRequest
from django.http import HttpResponse
from django.views.decorators.http import require_safe

PUSH_TEST_DIR = Path(__file__).resolve().parent.parent / "push_test"
"""Folder of the three files of the test page, next to the ``views`` folder."""


def _serve(name: str, content_type: str, *, cache: bool = True) -> HttpResponse:
    """Return the file ``name`` of the test page, or raise a 404 when the setting ``PUSH_TEST_PAGE`` is off."""
    if not settings.PUSH_TEST_PAGE:
        raise Http404("The push test page is off.")
    response = HttpResponse((PUSH_TEST_DIR / name).read_bytes(), content_type=content_type)
    if not cache:
        # A service worker that the browser keeps would hide an update of the page, hence of the worker.
        response["Cache-Control"] = "no-cache"
    return response


@require_safe
def push_test_index(request: HttpRequest) -> HttpResponse:
    """Serve the page that subscribes a phone to the notifications and sends it a test."""
    return _serve("index.html", "text/html; charset=utf-8")


@require_safe
def push_test_service_worker(request: HttpRequest) -> HttpResponse:
    """Serve the service worker that shows the notifications; it is never cached, so an update is seen at once."""
    return _serve("sw.js", "text/javascript; charset=utf-8", cache=False)


@require_safe
def push_test_manifest(request: HttpRequest) -> HttpResponse:
    """Serve the manifest that lets a phone install the test page on its home screen."""
    return _serve("manifest.webmanifest", "application/manifest+json")
