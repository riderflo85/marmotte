"""The ``nginx.conf`` of the repository, run for real with a fake web behind it.

One nginx for the whole file, and a second one for the setup Wi-Fi (``TestSetupWifi``).

Skipped where nginx cannot run (not Linux, or not installed): the CI and the Pi run it. Every test talks from its own
local address (``127.0.0.x``), since nginx counts by address: no test shares a limit with another.
"""

import asyncio
import re
import ssl
import time
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import httpx
import pytest

from marmotte.naming.tests.nginx_site import INDEX_HTML
from marmotte.naming.tests.nginx_site import NGINX_CONF
from marmotte.naming.tests.nginx_site import OUTSIDE_TEXT
from marmotte.naming.tests.nginx_site import SERVER_NAME
from marmotte.naming.tests.nginx_site import SETUP_ADDRESS
from marmotte.naming.tests.nginx_site import STREAM_PATH
from marmotte.naming.tests.nginx_site import WIFI_HTML
from marmotte.naming.tests.nginx_site import Site
from marmotte.naming.tests.nginx_site import needs_nginx
from marmotte.naming.tests.nginx_site import running_nginx
from marmotte.naming.utils.certificate import Certificate
from marmotte.naming.utils.certificate import read_served_certificate

pytestmark = needs_nginx

TOO_MANY_REQUESTS = {"detail": "Too many requests.", "code": "too_many_requests"}
"""The body of a refusal of nginx: the one of the refusals of the API, with the ``code`` that the app knows."""

VITE_CONFIG = NGINX_CONF.parents[2] / "frontend" / "vite.config.ts"
"""The configuration of the front, which holds the ``Content-Security-Policy`` of the preview of the app."""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Generator[Site]:
    """The nginx of the repository, running, for every test of the file."""
    with running_nginx(tmp_path_factory.mktemp("nginx")) as running:
        yield running


@pytest.fixture
def address(site: Site) -> str:
    """A local address of its own for the test."""
    return site.new_address()


@pytest.fixture
def client(site: Site, address: str) -> Generator[httpx.Client]:
    """A client of the site, talking from the address of the test."""
    with site.client(address) as opened:
        yield opened


@pytest.fixture(scope="module")
def setup_site(tmp_path_factory: pytest.TempPathFactory) -> Generator[Site]:
    """The same nginx, reached as through the setup Wi-Fi."""
    with running_nginx(tmp_path_factory.mktemp("setup"), setup_wifi=True) as running:
        yield running


@pytest.fixture
def phone(setup_site: Site) -> Generator[httpx.Client]:
    """A phone on the setup Wi-Fi, asking for ``10.42.0.1`` over http, from an address of its own."""
    with setup_site.client(setup_site.new_address(), https=False) as opened:
        opened.headers["Host"] = SETUP_ADDRESS
        yield opened


def _open_streams(stack: ExitStack, client: httpx.Client, count: int) -> list[httpx.Response]:
    """Open ``count`` streams of the state, held until ``stack`` closes: nginx counts each one once it has answered.

    Their body is not read. A half-read line iterator that is dropped (``next(response.iter_lines())``) is finalized at
    once: the ``GeneratorExit`` it throws reaches httpcore, which closes the connection, and nginx frees the place.
    """
    responses = []
    for _ in range(count):
        response = stack.enter_context(client.stream("GET", STREAM_PATH))
        assert response.status_code == 200
        responses.append(response)
    return responses


class TestAddresses:
    def test_http_goes_to_https(self, site: Site, address: str) -> None:
        """Port 80, for the name of the site, redirects to the same address in https, path and query kept."""
        # WHEN
        with site.client(address, https=False) as client:
            response = client.get("/live?step=mic")
        # THEN
        assert response.status_code == 301
        assert response.headers["Location"] == f"https://{SERVER_NAME}/live?step=mic"

    def test_unknown_name_gets_nothing(self, site: Site) -> None:
        """Another name or an IP address gets no answer on port 80 and no handshake on port 443."""
        # WHEN / THEN
        for host in ("other.example", "127.0.0.1"):
            assert site.raw("/", host=host, tls=False) == b""
        for server_name in ("other.example", None):
            with pytest.raises(ssl.SSLError):
                site.handshake(server_name)

    def test_asset_is_kept_a_year(self, client: httpx.Client) -> None:
        """A file of /assets/ has a hash in its name: it is kept a year, without asking again."""
        # WHEN
        response = client.get("/assets/app-abc123.js")
        # THEN
        assert response.status_code == 200
        assert response.text == "console.log('app');"
        assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"

    @pytest.mark.parametrize(
        "path", ["/assets/missing.js", "/assets/old-abc123.js", "/assets/sub/missing.css", "/assets/"]
    )
    def test_missing_asset_is_404_without_cache(self, client: httpx.Client, path: str) -> None:
        """A file that /assets/ does not hold is a 404, never the page, and is not kept (old tabs ask for old files)."""
        # WHEN
        response = client.get(path)
        # THEN
        assert response.status_code == 404
        assert INDEX_HTML not in response.text
        assert "immutable" not in response.headers.get("Cache-Control", "")

    @pytest.mark.parametrize("path", ["/", "/live", "/setup", "/some/deep/route", "/index.html"])
    def test_app_route_gives_the_page(self, client: httpx.Client, path: str) -> None:
        """An address that is no file (a route of the app) gives index.html, checked again at each visit."""
        # WHEN
        response = client.get(path)
        # THEN
        assert response.status_code == 200
        assert response.text == INDEX_HTML
        assert response.headers["Cache-Control"] == "no-cache"
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"

    def test_service_worker_and_manifest(self, client: httpx.Client) -> None:
        """The service worker and the manifest are checked again at each visit, with the right types."""
        # WHEN
        worker = client.get("/sw.js")
        manifest = client.get("/manifest.webmanifest")
        # THEN
        assert (worker.status_code, manifest.status_code) == (200, 200)
        assert worker.headers["Cache-Control"] == manifest.headers["Cache-Control"] == "no-cache"
        assert "javascript" in worker.headers["Content-Type"]
        assert manifest.headers["Content-Type"] == "application/manifest+json"

    @pytest.mark.parametrize(
        "path", ["/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"]
    )
    def test_path_outside_the_folder(self, site: Site, path: str) -> None:
        """A path that leaves the folder of the app (written as it is, encoded or not) never gives an outside file."""
        # WHEN
        answer = site.raw(path, host=SERVER_NAME, tls=True)
        # THEN
        assert answer.startswith(b"HTTP/1.1 ")
        assert OUTSIDE_TEXT.encode() not in answer

    @pytest.mark.parametrize(("path", "status"), [("/link.txt", 200), ("/assets/link.js", 404)])
    def test_link_out_of_the_build_is_not_followed(self, client: httpx.Client, path: str, status: int) -> None:
        """A symbolic link of the build that leads outside it never gives the file it points at."""
        # WHEN
        response = client.get(path)
        # THEN
        assert OUTSIDE_TEXT not in response.text
        # The link is refused: a path of the app falls back on index.html, one under /assets/ is a 404.
        assert response.status_code == status
        if status == 200:
            assert response.text == INDEX_HTML

    @pytest.mark.parametrize("path", ["/api/docs", "/api/docs/", "/api/openapi.json"])
    def test_api_docs_are_closed(self, client: httpx.Client, path: str) -> None:
        """The docs of the API and its schema are useless to the app: 404 from nginx, the web is not asked."""
        # WHEN
        response = client.get(path)
        # THEN
        assert response.status_code == 404
        assert "headers" not in response.text

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/health"),
            ("GET", "/api/state?step=1"),
            ("POST", "/api/modes/sieste"),
            ("PATCH", "/api/preferences"),
            ("GET", "/push-test/"),
            ("GET", "/live-test/"),
        ],
    )
    def test_api_and_test_pages_reach_the_web(self, client: httpx.Client, method: str, path: str) -> None:
        """The API and the test pages go to the web as they were asked for, and carry no cache rule of nginx."""
        # WHEN
        response = client.request(method, path)
        # THEN
        assert response.status_code == 200
        assert (response.json()["method"], response.json()["path"]) == (method, path)
        assert "Cache-Control" not in response.headers
        assert response.headers["Content-Type"] == "application/json"  # no charset added to what the web gives


class TestStream:
    @pytest.fixture(autouse=True)
    def held_streams(self, site: Site) -> Generator[None]:
        """The streams of the fake web wait for the test to let the second message go, and are let go at its end."""
        site.web.release.clear()
        yield
        site.web.release.set()

    def test_message_arrives_before_the_next_one(self, site: Site, client: httpx.Client) -> None:
        """A message of the stream reaches the client at once: nginx does not hold it in a buffer."""
        # WHEN
        with client.stream("GET", STREAM_PATH) as response:
            lines = response.iter_lines()
            first = next(lines)
            site.web.release.set()
            rest = [line for line in lines if line]
        # THEN
        assert first == "data: first"
        assert rest == ["data: second"]

    def test_eleventh_stream_is_refused(self, site: Site, client: httpx.Client) -> None:
        """An address holds 10 streams at most: the 11th is a 429 with the body of the refusals of the API."""
        # GIVEN
        with ExitStack() as stack:
            _open_streams(stack, client, 10)
            # WHEN
            # A stream: its status comes with the headers, so an 11th stream let through fails here, not at a timeout.
            response = stack.enter_context(client.stream("GET", STREAM_PATH))
            # THEN
            assert response.status_code == 429, site.log_tail()
            response.read()
            assert response.json() == TOO_MANY_REQUESTS
            # nginx writes the line before it answers, straight to the file: no wait. The trial log goes down to `info`,
            # so the level in brackets is what tells `warn` (the file) from `notice`.
            assert re.search(r"\[warn\].*limiting connections by zone", site.log_tail()), site.log_tail()

    def test_place_comes_back_when_a_stream_closes(self, site: Site, client: httpx.Client) -> None:
        """When a stream ends, its place is free again for the next one."""
        # GIVEN
        with ExitStack() as stack:
            streams = _open_streams(stack, client, 10)
            # The 10 places are taken: one more stream is refused (so the test fails if there is no limit).
            with client.stream("GET", STREAM_PATH) as refused:
                assert refused.status_code == 429, site.log_tail()
            # WHEN
            streams[0].close()
            deadline = time.monotonic() + 5
            while True:
                with client.stream("GET", STREAM_PATH) as again:
                    status = again.status_code
                if status != 429 or time.monotonic() > deadline:
                    break
                time.sleep(0.05)
        # THEN
        assert status == 200, site.log_tail()


class TestHeaders:
    def test_csp_on_pages_only(self, client: httpx.Client) -> None:
        """The pages and the files of the app carry the Content-Security-Policy; the API and the test pages do not."""
        # GIVEN
        pages = ["/", "/live", "/sw.js", "/assets/app-abc123.js"]
        others = ["/api/state", "/push-test/", "/live-test/"]
        # WHEN
        with_policy = [path for path in pages + others if "Content-Security-Policy" in client.get(path).headers]
        # THEN
        assert with_policy == pages

    @pytest.mark.parametrize("path", ["/live", "/api/state", "/assets/missing.js"])
    def test_security_headers(self, client: httpx.Client, path: str) -> None:
        """Every answer, the API and the errors too, says nosniff and no referrer, once (nginx's, not the web's)."""
        # WHEN
        response = client.get(path)
        # THEN
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"

    def test_csp_is_the_one_of_the_preview(self, client: httpx.Client) -> None:
        """The policy of nginx is the one of ``preview.headers``, under which the journeys of Playwright run."""
        # GIVEN
        vite = VITE_CONFIG.read_text()
        match = re.search(r'CONTENT_SECURITY_POLICY\s*=\s*"([^"]+)"', vite)
        # WHEN
        response = client.get("/live")
        # THEN
        assert match is not None
        assert '"Content-Security-Policy": CONTENT_SECURITY_POLICY' in vite
        assert response.headers["Content-Security-Policy"] == match[1]

    def test_forged_forwarded_for_is_replaced(self, client: httpx.Client, address: str) -> None:
        """The web gets the address of the client, never one that the client wrote, and the scheme https."""
        # WHEN
        response = client.get("/api/state", headers={"X-Forwarded-For": "6.6.6.6", "X-Forwarded-Proto": "http"})
        # THEN
        seen = response.json()["headers"]
        assert seen["x-forwarded-for"] == [address]
        assert seen["x-forwarded-proto"] == ["https"]
        assert seen["host"] == [SERVER_NAME]

    def test_no_version_and_no_hsts(self, client: httpx.Client) -> None:
        """The version of nginx is hidden, and the site does not ask browsers to refuse an expired certificate."""
        # WHEN
        page = client.get("/live")
        error = client.get("/assets/missing.js")
        # THEN
        assert page.headers["Server"] == "nginx"
        assert "Strict-Transport-Security" not in page.headers
        assert re.search(r"nginx/\d", error.text) is None


class TestLimits:
    def test_burst_is_refused_with_a_code(self, site: Site, client: httpx.Client) -> None:
        """300 reads in a row: the first 61 (1 and a reserve of 60) pass, then 429 with the refusal body of the API."""
        # WHEN
        # Many more than the reserve: a slow runner earns a few requests back (10 a second) while it sends them.
        responses = [client.get("/api/state") for _ in range(300)]
        # THEN
        assert [response.status_code for response in responses[:61]] == [200] * 61
        refused = [response for response in responses if response.status_code == 429]
        assert refused
        assert refused[0].json() == TOO_MANY_REQUESTS
        assert refused[0].headers["Content-Type"].startswith("application/json")
        # The last lines of the log are the refusals of the burst; the trial log goes down to `info`, so the level in
        # brackets is what tells `warn` (the file) from `notice`.
        assert re.search(r"\[warn\].*limiting requests, excess:", site.log_tail()), site.log_tail()

    def test_writes_have_their_own_limit(self, client: httpx.Client) -> None:
        """Writes (POST, PATCH) have a limit of their own: 21 pass, then 429, and reading is still allowed."""
        # WHEN
        # 40 writes, not 22: a slow runner earns one back a second while it sends them.
        codes = [
            client.request("POST" if number % 2 else "PATCH", "/api/preferences").status_code for number in range(40)
        ]
        # THEN
        assert codes[:21] == [200] * 21
        assert 429 in codes[21:]
        assert client.get("/api/state").status_code == 200

    def test_push_test_limit(self, client: httpx.Client) -> None:
        """The test notification passes 4 times at once (1 and a reserve of 3), and the 5th is a 429."""
        # WHEN
        codes = [client.post("/api/notifications/test").status_code for _ in range(5)]
        # THEN
        assert codes == [200, 200, 200, 200, 429]

    def test_large_body_is_413(self, client: httpx.Client) -> None:
        """A body of 64 KB passes; one byte more is a 413."""
        # WHEN
        allowed = client.post("/api/notifications/subscriptions", content=b"x" * 65536)
        too_large = client.post("/api/notifications/subscriptions", content=b"x" * 65537)
        # THEN
        assert (allowed.status_code, too_large.status_code) == (200, 413)

    @pytest.mark.parametrize("path", ["/api/phones/1", "/live"])
    def test_delete_is_405(self, client: httpx.Client, path: str) -> None:
        """Only GET, HEAD, POST and PATCH are answered: DELETE is a 405, whatever the address."""
        # WHEN
        response = client.delete(path)
        # THEN
        assert response.status_code == 405

    def test_four_first_visits_from_one_address_pass(self, site: Site, address: str) -> None:
        """Four devices behind one address, each at its first visit, all at once: nothing is refused."""

        # GIVEN
        def first_visit() -> list[int]:
            """What one device asks: every file of the app, then the state, the stream, and its first actions."""
            with site.client(address) as device:
                codes = [device.get(path).status_code for path in ["/", "/live", *site.files]]
                codes.append(device.get("/api/state").status_code)
                with device.stream("GET", STREAM_PATH) as stream:
                    codes.append(stream.status_code)
                codes.append(device.post("/api/notifications/subscriptions", json={}).status_code)
                codes.append(device.post("/api/notifications/test").status_code)
                codes.append(device.post("/api/mic-test").status_code)
                codes.append(device.post("/api/modes/sieste", json={"countdown_s": 30}).status_code)
            return codes

        # WHEN
        with ThreadPoolExecutor(max_workers=4) as pool:
            visits = [future.result() for future in [pool.submit(first_visit) for _ in range(4)]]
        # THEN
        assert [code for visit in visits for code in visit if code != 200] == []

    def test_a_visitor_passes_while_another_address_floods(self, site: Site, client: httpx.Client) -> None:
        """What an address floods is never taken from another: a visitor from elsewhere passes."""
        # GIVEN
        flood = [client.get("/api/state").status_code for _ in range(300)]
        # WHEN
        with site.client(site.new_address()) as visitor:
            visits = [
                visitor.get("/live").status_code,
                visitor.get("/api/state").status_code,
                visitor.post("/api/modes/sieste").status_code,
            ]
        # THEN
        assert 429 in flood
        assert visits == [200, 200, 200]


class TestSetupWifi:
    @pytest.mark.parametrize(
        ("host", "path"),
        [
            ("captive.apple.com", "/hotspot-detect.html"),
            ("connectivitycheck.gstatic.com", "/generate_204"),
            # Another name never gets a file, even at an address that serves one here.
            ("captive.apple.com", "/assets/app-abc123.js"),
            ("captive.apple.com", "/api/setup-wifi"),
            (SETUP_ADDRESS, "/live"),
            (SETUP_ADDRESS, "/wifi.html"),
            (SETUP_ADDRESS, "/api/state"),
            (SETUP_ADDRESS, "/api/pairing"),
            (SETUP_ADDRESS, "/api/setup-wifixyz"),
        ],
    )
    def test_anything_else_goes_to_the_setup_page(self, phone: httpx.Client, host: str, path: str) -> None:
        """Another name or address (the captive tests, the rest of the API) is redirected, never kept, never relayed."""
        # WHEN
        response = phone.get(path, headers={"Host": host})
        # THEN
        assert response.status_code == 302
        assert response.headers["Location"] == f"http://{SETUP_ADDRESS}/"
        assert response.headers["Cache-Control"] == "no-store"
        assert '"headers"' not in response.text  # the web was not asked

    def test_root_gives_the_setup_page(self, phone: httpx.Client, client: httpx.Client) -> None:
        """``/`` is the setup page, with the headers of the pages of the app."""
        # WHEN
        response = phone.get("/")
        # THEN
        assert response.status_code == 200
        assert response.text == WIFI_HTML
        assert response.headers["Content-Type"] == "text/html; charset=utf-8"
        assert response.headers["Cache-Control"] == "no-cache"
        assert response.headers["Content-Security-Policy"] == client.get("/").headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"

    def test_asset_is_served(self, phone: httpx.Client) -> None:
        """The built files of the setup page are read, and kept a year like those of the app."""
        # WHEN
        response = phone.get("/assets/app-abc123.js")
        # THEN
        assert response.status_code == 200
        assert response.text == "console.log('app');"
        assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"

    @pytest.mark.parametrize(
        ("method", "path"),
        [("GET", "/api/setup-wifi"), ("GET", "/api/setup-wifi?step=1"), ("POST", "/api/setup-wifi/join")],
    )
    def test_setup_api_reaches_the_web(self, phone: httpx.Client, method: str, path: str) -> None:
        """The routes of the setup page reach the web with the name of the site and the reserved header of nginx."""
        # WHEN
        response = phone.request(method, path, headers={"X-Marmotte-Setup": "0", "X-Forwarded-For": "6.6.6.6"})
        # THEN
        assert response.status_code == 200
        assert (response.json()["method"], response.json()["path"]) == (method, path)
        seen = response.json()["headers"]
        assert seen["x-marmotte-setup"] == ["1"]
        assert seen["host"] == [SERVER_NAME]
        assert seen["x-forwarded-proto"] == ["http"]
        assert seen["x-forwarded-for"] != ["6.6.6.6"]

    def test_web_gets_the_tidied_path(self, setup_site: Site) -> None:
        """A path that nginx tidies to the setup API reaches the web tidied: it never names another route there."""
        # WHEN
        answer = setup_site.raw("/api/state/../setup-wifi", host=SETUP_ADDRESS, tls=False)
        # THEN
        assert b'"path": "/api/setup-wifi"' in answer

    def test_writes_are_limited(self, phone: httpx.Client) -> None:
        """The writes of the setup page have the limit of the writes, with the refusal body of the API."""
        # WHEN
        responses = [phone.post("/api/setup-wifi/touch") for _ in range(40)]
        # THEN
        refused = [response for response in responses if response.status_code == 429]
        assert refused
        assert refused[0].json() == TOO_MANY_REQUESTS

    def test_delete_is_405(self, phone: httpx.Client) -> None:
        """Only GET, HEAD, POST and PATCH are answered here too."""
        # WHEN
        response = phone.delete("/api/setup-wifi")
        # THEN
        assert response.status_code == 405

    def test_header_cannot_be_forged_over_https(self, client: httpx.Client) -> None:
        """The reserved header that a client writes on port 443 never reaches the web."""
        # WHEN
        response = client.get("/api/setup-wifi", headers={"X-Marmotte-Setup": "1"})
        # THEN
        assert response.status_code == 200
        assert "x-marmotte-setup" not in response.json()["headers"]

    @pytest.mark.parametrize("host", ["other.example", SETUP_ADDRESS])
    def test_nothing_on_another_network(self, site: Site, host: str) -> None:
        """A request that did not come to the address of the setup Wi-Fi gets no answer, whatever its ``Host``."""
        # WHEN
        answer = site.raw("/", host=host, tls=False)
        # THEN
        assert answer == b""


class TestServedCertificate:
    def test_the_certificate_of_the_name_is_read(self, site: Site) -> None:
        """What the web reads at 127.0.0.1:443 for the name of the site is the certificate that nginx serves."""
        # WHEN
        certificate = asyncio.run(read_served_certificate(SERVER_NAME, site.https_port))
        # THEN
        assert certificate == Certificate(not_before=site.not_before, not_after=site.not_after)

    def test_another_name_reads_nothing(self, site: Site) -> None:
        """For a name that is not the site's, the handshake is refused: no certificate is read."""
        # WHEN
        certificate = asyncio.run(read_served_certificate("other.example", site.https_port))
        # THEN
        assert certificate is None


class TestWebStopped:
    def test_web_stopped_is_502(self, site: Site, client: httpx.Client) -> None:
        """With the web stopped, nginx answers 502 to the API, and still gives the app."""
        # GIVEN
        site.web.stop()
        try:
            # WHEN
            api = client.get("/api/state")
            page = client.get("/live")
        finally:
            site.web.start()
        # THEN
        assert api.status_code == 502
        assert page.status_code == 200
