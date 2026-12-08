"""The built app: a file of ``frontend/dist/`` as it is, or ``index.html`` for a route of the app.

A plain Django view, not a django-ninja route: it gives files, not an API. It is served by ``marmotte-web`` itself, on
the same address as the API, so that the app and the API share one origin. No WhiteNoise: its middleware is synchronous,
and would sit in front of the SSE stream.
"""

import logging
import mimetypes
from pathlib import Path

from django.conf import settings
from django.http import Http404
from django.http import HttpRequest
from django.http import HttpResponse
from django.http import HttpResponseBase
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)

INDEX_FILE = "index.html"
"""Name of the page of the app, given for every address that is no file."""

ASSETS_FOLDER = "assets"
"""Folder of the files with a hash in their name (``app-abc123.js``): they never change, so they are kept a year."""

ASSETS_CACHE_CONTROL = "public, max-age=31536000, immutable"
"""``Cache-Control`` of the files of ``ASSETS_FOLDER``."""

OTHER_CACHE_CONTROL = "no-cache"
"""``Cache-Control`` of every other file (``index.html``, ``sw.js``, the manifest): checked again at each visit."""

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript",
    ".webmanifest": "application/manifest+json",
}
"""Content type by extension, where the one guessed from the system tables could be missing or different."""

DEFAULT_CONTENT_TYPE = "application/octet-stream"
"""Content type of a file whose extension is known neither by ``CONTENT_TYPES`` nor by the system tables."""

NOT_BUILT_MESSAGE = "L'app n'est pas construite : lancer `npm run build` dans `frontend/`"
"""Plain-text answer when ``index.html`` is missing."""


def _resolve(root: Path, url_path: str) -> Path:
    """The path asked for, resolved, whether it exists or not.

    Raises ``Http404`` when it leads outside ``root``: ``..`` (encoded or not), a null byte, or a symbolic link to
    another folder.
    """
    try:
        candidate = (root / url_path.lstrip("/")).resolve()
    except OSError, ValueError:
        raise Http404("Not a path of the app.") from None
    if not candidate.is_relative_to(root):
        raise Http404("Not a path of the app.")
    return candidate


def _in_assets(root: Path, path: Path) -> bool:
    """Whether ``path`` (resolved, inside ``root``) is ``ASSETS_FOLDER`` or something under it."""
    return path.relative_to(root).parts[:1] == (ASSETS_FOLDER,)


def _file_response(root: Path, file: Path) -> HttpResponse:
    """Give ``file``, with the content type of its extension and the cache rule of its folder.

    The file is read whole, not streamed: the files of the app are small, and Django warns about (and buffers) a
    synchronous stream under ASGI. Raises ``Http404`` when it cannot be read: it may have gone since it was found,
    while a deployment replaces the build.
    """
    try:
        content = file.read_bytes()
    except OSError:
        logger.warning("Cannot read %s", file, exc_info=True)
        raise Http404("The file cannot be read.") from None
    content_type = CONTENT_TYPES.get(file.suffix) or mimetypes.guess_type(file.name)[0] or DEFAULT_CONTENT_TYPE
    response = HttpResponse(content, content_type=content_type)
    response["Cache-Control"] = ASSETS_CACHE_CONTROL if _in_assets(root, file) else OTHER_CACHE_CONTROL
    return response


@require_safe
def app_file(request: HttpRequest) -> HttpResponseBase:
    """Serve the file of the built app at this address, else ``index.html``; answer 503 when the app is not built.

    GET and HEAD only. A path outside ``settings.FRONTEND_DIR`` is a 404, never ``index.html``. So is a path under
    ``assets/`` that is no file: a stale hashed file asked for by an old tab must not get a page as a script.
    ``index.html`` is always given with ``no-cache``, whatever the address.
    """
    root = Path(settings.FRONTEND_DIR).resolve()
    candidate = _resolve(root, request.path_info)
    if candidate.is_file():
        return _file_response(root, candidate)
    if _in_assets(root, candidate):
        raise Http404("No such file in assets.")
    # The same check for index.html: a link of the build that leads outside it is never followed either.
    index = _resolve(root, INDEX_FILE)
    if not index.is_file():
        return HttpResponse(NOT_BUILT_MESSAGE, status=503, content_type="text/plain; charset=utf-8")
    return _file_response(root, index)
