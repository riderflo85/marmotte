import asyncio
import warnings
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any
from typing import cast

import pytest
from django.core.handlers.asgi import ASGIHandler
from django.http import HttpResponse
from django.http import HttpResponseBase
from django.http import StreamingHttpResponse
from django.test import Client
from pytest_django import Settings

INDEX_HTML = "<!doctype html><title>Marmotte</title>"
"""Content of the ``index.html`` of the test build."""

OUTSIDE_TEXT = "not for the app"
"""Content of a file next to the test build, which the app must never serve."""


def body(response: HttpResponseBase) -> bytes:
    """The whole body of a response, streamed (a file) or not (an error page)."""
    if response.streaming:
        return b"".join(cast(StreamingHttpResponse, response).streaming_content)  # pyright: ignore[reportArgumentType]
    return cast(HttpResponse, response).content


@pytest.fixture
def build(tmp_path: Path, settings: Settings) -> Path:
    """A small built front (index, a hashed asset, the service worker, the manifest) that the setting points at."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX_HTML)
    (folder / "assets" / "app-abc123.js").write_text("console.log('app');")
    (folder / "sw.js").write_text("self.skipWaiting();")
    (folder / "manifest.webmanifest").write_text('{"name": "Marmotte"}')
    (tmp_path / "secret.txt").write_text(OUTSIDE_TEXT)
    settings.FRONTEND_DIR = folder
    return folder


class TestAppFile:
    def test_serves_an_existing_file(self, client: Client, build: Path) -> None:
        """A file of the build is served as it is, with the content type of its extension."""
        # WHEN
        response = client.get("/assets/app-abc123.js")
        # THEN
        assert response.status_code == 200
        assert body(response) == b"console.log('app');"
        assert response["Content-Type"] == "text/javascript"

    def test_root_gives_index(self, client: Client, build: Path) -> None:
        """The root of the site gives index.html, as an HTML page in UTF-8."""
        # WHEN
        response = client.get("/")
        # THEN
        assert response.status_code == 200
        assert body(response) == INDEX_HTML.encode()
        assert response["Content-Type"] == "text/html; charset=utf-8"

    @pytest.mark.parametrize(
        "url", ["/live", "/live/", "/setup?step=mic", "/some/deep/route", "/asset", "/assets-live"]
    )
    def test_app_route_gives_index(self, client: Client, build: Path, url: str) -> None:
        """An address that is no file (a route of the app) gives index.html, for the router of the app."""
        # WHEN
        response = client.get(url)
        # THEN
        assert response.status_code == 200
        assert body(response) == INDEX_HTML.encode()

    def test_api_is_never_hidden(self, client: Client, build: Path) -> None:
        """The API keeps its routes: /api/health answers in JSON, not with index.html."""
        # WHEN
        response = client.get("/api/health")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json; charset=utf-8"
        assert response.json()

    def test_unknown_api_route_is_not_the_app(self, client: Client, build: Path) -> None:
        """An unknown address under /api/ is Django's own 404 page, never the page of the app."""
        # WHEN
        response = client.get("/api/does-not-exist")
        # THEN
        assert response.status_code == 404
        assert INDEX_HTML.encode() not in response.content

    @pytest.mark.parametrize("name", ["api", "push-test", "live-test"])
    def test_prefix_without_slash_is_redirected(self, client: Client, build: Path, name: str) -> None:
        """/api, /push-test and /live-test, with no final slash, are sent to their own address (APPEND_SLASH)."""
        # WHEN
        response = client.get(f"/{name}")
        # THEN
        assert response.status_code == 301
        assert response["Location"] == f"/{name}/"

    @pytest.mark.parametrize("url", ["/admin", "/admin/", "/admin/login"])
    def test_admin_is_never_the_app(self, client: Client, build: Path, url: str) -> None:
        """/admin, with or without a final slash, is a 404 (there is no admin site): never the page of the app."""
        # WHEN
        response = client.get(url)
        # THEN
        assert response.status_code == 404
        assert INDEX_HTML.encode() not in response.content

    def test_other_test_pages_are_never_hidden(self, client: Client, build: Path, settings: Settings) -> None:
        """/live-test/ and /push-test/ keep answering for themselves: their 404 when off is not the app's index."""
        # GIVEN
        settings.LIVE_TEST_PAGE = False
        settings.PUSH_TEST_PAGE = False
        # WHEN
        live_test = client.get("/live-test/")
        push_test = client.get("/push-test/")
        # THEN
        assert live_test.status_code == 404
        assert push_test.status_code == 404

    @pytest.mark.parametrize(
        "url",
        ["/..%2fsecret.txt", "/../secret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt", "/%00", "/a%00b"],
    )
    def test_path_outside_the_folder_is_refused(self, client: Client, build: Path, url: str) -> None:
        """A path that leaves the folder of the build (encoded or not, or with a null byte) gives 404."""
        # WHEN
        response = client.get(url)
        # THEN
        assert response.status_code == 404
        assert OUTSIDE_TEXT.encode() not in response.content

    def test_symlink_to_outside_the_folder_is_refused(self, client: Client, build: Path) -> None:
        """A symbolic link inside the build that points outside it is not followed: 404."""
        # GIVEN
        (build / "link.txt").symlink_to(build.parent / "secret.txt")
        # WHEN
        response = client.get("/link.txt")
        # THEN
        assert response.status_code == 404
        assert OUTSIDE_TEXT.encode() not in response.content

    def test_index_linking_outside_the_folder_is_refused(self, client: Client, build: Path) -> None:
        """An index.html that is a link to a file outside the build is not served either: 404."""
        # GIVEN
        (build / "index.html").unlink()
        (build / "index.html").symlink_to(build.parent / "secret.txt")
        # WHEN
        response = client.get("/live")
        # THEN
        assert response.status_code == 404
        assert OUTSIDE_TEXT.encode() not in response.content

    def test_file_removed_during_the_read_gives_404(
        self, client: Client, build: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A file that disappears between the check and the read (a deployment in progress) gives 404, not 500."""
        # GIVEN
        read_bytes = Path.read_bytes

        def vanished(path: Path) -> bytes:
            if path.name == "app-abc123.js":
                raise FileNotFoundError(path)
            return read_bytes(path)

        monkeypatch.setattr(Path, "read_bytes", vanished)
        # WHEN
        response = client.get("/assets/app-abc123.js")
        # THEN
        assert response.status_code == 404

    def test_symlink_inside_the_folder_is_served(self, client: Client, build: Path) -> None:
        """A symbolic link that stays inside the build is served like the file it points at."""
        # GIVEN
        (build / "alias.js").symlink_to(build / "sw.js")
        # WHEN
        response = client.get("/alias.js")
        # THEN
        assert response.status_code == 200
        assert body(response) == b"self.skipWaiting();"

    def test_assets_are_cached_for_a_year(self, client: Client, build: Path) -> None:
        """A file of /assets/ has a hash in its name: the browser keeps it for a year, without asking again."""
        # WHEN
        response = client.get("/assets/app-abc123.js")
        # THEN
        assert response["Cache-Control"] == "public, max-age=31536000, immutable"

    def test_service_worker_and_index_are_not_cached(self, client: Client, build: Path) -> None:
        """sw.js, index.html, the manifest and every route of the app are checked again at each visit."""
        # WHEN
        responses = [client.get(url) for url in ("/sw.js", "/index.html", "/", "/live", "/manifest.webmanifest")]
        # THEN
        assert [response["Cache-Control"] for response in responses] == ["no-cache"] * 5

    @pytest.mark.parametrize(
        "url",
        [
            "/assets/missing.js",
            "/assets/old-abc123.js",
            "/assets/sub/missing.css",
            "/assets/../assets/missing.js",
            "/assets/",
            "/assets",
        ],
    )
    def test_missing_asset_gives_404(self, client: Client, build: Path, url: str) -> None:
        """A file or folder under /assets/ that does not exist is a 404, never index.html (stale files of old tabs)."""
        # WHEN
        response = client.get(url)
        # THEN
        assert response.status_code == 404
        assert INDEX_HTML.encode() not in response.content
        assert "immutable" not in response.get("Cache-Control", "")

    def test_missing_asset_gives_404_even_without_index(self, client: Client, build: Path) -> None:
        """Under /assets/, a missing file is a 404 whether or not the app is built (not a 503)."""
        # GIVEN
        (build / "index.html").unlink()
        # WHEN
        response = client.get("/assets/missing.js")
        # THEN
        assert response.status_code == 404

    @pytest.mark.parametrize(
        "url", ["/", "/live", "/live/", "/setup?step=mic", "/some/deep/route", "/asset", "/assets-live"]
    )
    def test_index_fallback_is_never_cached(self, client: Client, build: Path, url: str) -> None:
        """The index.html given for a route of the app carries no-cache, whatever the address asked for."""
        # WHEN
        response = client.get(url)
        # THEN
        assert response.status_code == 200
        assert body(response) == INDEX_HTML.encode()
        assert response["Cache-Control"] == "no-cache"

    def test_manifest_content_type(self, client: Client, build: Path) -> None:
        """The manifest is served as application/manifest+json."""
        # WHEN
        response = client.get("/manifest.webmanifest")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == "application/manifest+json"

    @pytest.mark.parametrize(
        ("name", "content_type"),
        [
            ("logo.svg", "image/svg+xml"),
            ("page.css", "text/css"),
            ("font.woff2", "font/woff2"),
            ("data.marmotte", "application/octet-stream"),
        ],
    )
    def test_other_files_get_their_guessed_content_type(
        self, client: Client, build: Path, name: str, content_type: str
    ) -> None:
        """A file with no rule of its own gets the type of its extension, or a generic one when it is unknown."""
        # GIVEN
        (build / name).write_text("x")
        # WHEN
        response = client.get(f"/{name}")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == content_type

    def test_service_worker_content_type(self, client: Client, build: Path) -> None:
        """The service worker is served as text/javascript."""
        # WHEN
        response = client.get("/sw.js")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == "text/javascript"

    def test_missing_build_gives_503(self, client: Client, tmp_path: Path, settings: Settings) -> None:
        """Without index.html, the page says in plain text to build the app."""
        # GIVEN
        settings.FRONTEND_DIR = tmp_path / "not-built"
        # WHEN
        response = client.get("/live")
        # THEN
        assert response.status_code == 503
        assert response["Content-Type"] == "text/plain; charset=utf-8"
        assert response.content.decode() == "L'app n'est pas construite : lancer `npm run build` dans `frontend/`"

    def test_missing_index_still_serves_the_other_files(self, client: Client, build: Path) -> None:
        """A folder without index.html still serves its files: only the routes of the app give 503."""
        # GIVEN
        (build / "index.html").unlink()
        # WHEN
        asset = client.get("/assets/app-abc123.js")
        route = client.get("/live")
        # THEN
        assert asset.status_code == 200
        assert route.status_code == 503

    def test_head_gives_the_headers_only(self, client: Client, build: Path) -> None:
        """HEAD works like GET, with no body."""
        # WHEN
        response = client.head("/live")
        # THEN
        assert response.status_code == 200
        assert response["Content-Type"] == "text/html; charset=utf-8"
        assert response["Content-Length"] == str(len(INDEX_HTML))
        assert body(response) == b""

    @pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
    def test_post_is_refused(self, client: Client, build: Path, method: str) -> None:
        """The app is read only: any method but GET and HEAD answers 405."""
        # WHEN
        response = getattr(client, method)("/live")
        # THEN
        assert response.status_code == 405


async def _asgi_get(path: str) -> list[MutableMapping[str, Any]]:
    """Send a GET to Django's ASGI handler, as Uvicorn does, and return the messages it sends back.

    The test ``Client`` never goes through ``ASGIHandler.send_response``: this is the way to see how a response is
    written to the server.
    """
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    sent: list[MutableMapping[str, Any]] = []

    request_sent = False

    async def receive() -> MutableMapping[str, Any]:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        # Like a connection that stays open: the handler listens for a disconnect while it answers, and stops listening.
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    await ASGIHandler()(scope, receive, send)  # pyright: ignore[reportArgumentType]
    return sent


class TestAppFileUnderAsgi:
    @pytest.mark.parametrize(
        ("url", "content"),
        [("/live", INDEX_HTML), ("/assets/app-abc123.js", "console.log('app');"), ("/sw.js", "self.skipWaiting();")],
    )
    def test_file_is_sent_without_a_warning(self, build: Path, url: str, content: str) -> None:
        """Under ASGI, a file is sent whole and with no warning (Django warns about a synchronous stream)."""
        # WHEN
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            sent = asyncio.run(_asgi_get(url))
        # THEN
        assert [str(warning.message) for warning in caught] == []
        assert sent[0]["type"] == "http.response.start"
        assert sent[0]["status"] == 200
        assert b"".join(message.get("body", b"") for message in sent[1:]) == content.encode()
