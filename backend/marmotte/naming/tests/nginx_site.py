"""Run the ``nginx.conf`` of the repository as a normal user, with a fake web behind it, for the tests of nginx.

The file is the real one, filled in: its two fields, free ports on ``127.0.0.1``, the folder of a trial build and the
few lines that a run without root needs (``user``, ``pid``, the log, the temporary folders). Each change fails when the
text it looks for is no longer in the file, so the file cannot move away from this helper unseen.
"""

import itertools
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from contextlib import suppress
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import cast

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

NGINX_CONF = Path(__file__).resolve().parents[4] / "system" / "nginx" / "nginx.conf"
"""The file under test: the one that is installed on the Pi."""

SERVER_NAME = "marmotte.example"
"""The name of the site in the tests, and the one of the trial certificate."""

INDEX_HTML = "<!doctype html><title>Marmotte</title>"
"""Content of the ``index.html`` of the trial build."""

WIFI_HTML = "<!doctype html><title>Wi-Fi</title>"
"""Content of the ``wifi.html`` of the trial build: the setup page."""

SETUP_ADDRESS = "10.42.0.1"
"""The address of the Pi on its setup Wi-Fi: the one that nginx.conf serves the setup page on."""

OUTSIDE_TEXT = "not for the app"
"""Content of a file next to the trial build, which nginx must never give."""

STREAM_PATH = "/api/state/events"
"""The address that the fake web answers with a stream, as the web does."""

STREAM_WAIT_S = 10.0
"""Seconds that the stream of the fake web waits for ``FakeWeb.release``, so that a test that forgets it ends."""

CLIENT_TIMEOUT_S = 5.0
"""Seconds that a client of the tests waits for nginx: less than ``STREAM_WAIT_S``, so a stream that nginx holds back
(a buffer) times out instead of passing when the fake web lets it go."""

START_TIMEOUT_S = 10.0
"""Seconds given to nginx to listen on its ports."""

NGINX_NOT_FOUND = "nginx is not installed"
"""What the helper says when it has no nginx to run."""


def _find_nginx() -> str | None:
    """Return the path of the ``nginx`` program; ``/usr/sbin``, where Debian puts it, is not on the path of a user."""
    return shutil.which("nginx", path=f"{os.environ.get('PATH', '')}:/usr/sbin:/sbin")


needs_nginx = pytest.mark.skipif(
    not os.environ.get("CI") and (sys.platform != "linux" or _find_nginx() is None),
    reason="nginx and Linux are needed (the CI always has them: there, a missing nginx fails the tests)",
)
"""Skip a test where nginx cannot run (not Linux, or not installed) — never in the CI, where it would hide a failure."""


class _Handler(BaseHTTPRequestHandler):
    """Answer any request with what the web received (path, method, headers), or with the stream of ``STREAM_PATH``."""

    def _answer(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == STREAM_PATH:
            self._stream()
            return
        headers: dict[str, list[str]] = {}
        for name, value in self.headers.items():
            headers.setdefault(name.lower(), []).append(value)
        body = json.dumps({"path": self.path, "method": self.command, "headers": headers}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        # What Django's SecurityMiddleware adds: nginx must keep its own, and only its own.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(body)

    def _stream(self) -> None:
        """Send a first message at once, and a second one when the test lets it (``FakeWeb.release``)."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        with suppress(OSError):  # the client left: nginx closed the stream
            self.wfile.write(b"data: first\n\n")
            if cast(_WebServer, self.server).release.wait(STREAM_WAIT_S):
                self.wfile.write(b"data: second\n\n")

    do_GET = do_POST = do_PATCH = do_DELETE = _answer  # noqa: N815 # the names that http.server looks for

    def log_message(self, format: str, *args: object) -> None:
        """Say nothing: the tests do not read the log of a fake."""
        del format, args


class _WebServer(ThreadingHTTPServer):
    """The server of ``FakeWeb``: it keeps the event that releases the streams."""

    def __init__(self, port: int, release: threading.Event) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.release = release


class FakeWeb:
    """The web service behind nginx: every request is answered with its path, method and headers, as JSON.

    ``STREAM_PATH`` answers a stream instead: one message at once, a second one once ``release`` is set.
    """

    def __init__(self) -> None:
        self.release = threading.Event()
        """Lets the streams send their second message."""
        self.port = 0
        """The port it listens on, chosen at the first start and kept by the later ones."""
        self._server: _WebServer | None = None
        self.start()

    def start(self) -> None:
        """Listen, on the same port as before when it was stopped."""
        self._server = _WebServer(self.port, self.release)
        self.port = self._server.server_port
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        """Stop listening: nginx finds nobody behind it."""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


class Site:
    """The site that runs: its ports, its fake web, its trial build and certificate."""

    def __init__(self, http_port: int, https_port: int, web: FakeWeb, folder: Path) -> None:
        self.http_port = http_port
        """Port 80 of the file, as it listens here."""
        self.https_port = https_port
        """Port 443 of the file, as it listens here."""
        self.web = web
        """The web behind nginx."""
        self.dist = folder / "dist"
        """The trial build that nginx serves."""
        self.files = sorted(
            "/" + path.relative_to(self.dist).as_posix()
            for path in self.dist.rglob("*")
            if path.is_file() and not path.is_symlink()
        )
        """Every file of the trial build, as an address (the links that leave it are not files of the app)."""
        self.not_before, self.not_after = _read_dates(folder / "certificate" / "fullchain.pem")
        """The dates of the trial certificate."""
        self.error_log = folder / "error.log"
        """The error log of nginx, from the level ``info`` (see ``fill_conf``)."""
        self._addresses = itertools.count(2)

    def log_tail(self, lines: int = 40) -> str:
        """Return the last ``lines`` lines of the error log of nginx, to attach to a failure: what nginx saw."""
        # `replace`: a stray byte must not raise inside an assert message and hide the failure it explains.
        text = self.error_log.read_text(encoding="utf-8", errors="replace")
        return "end of nginx's error.log:\n" + "\n".join(text.splitlines()[-lines:])

    def new_address(self) -> str:
        """Return a local address that no test used: ``127.0.0.x`` exist on any Linux, with nothing to set up.

        nginx counts by address: a test that talks from its own address never shares a limit with another.
        """
        return f"127.0.0.{next(self._addresses)}"

    def client(self, address: str, *, https: bool = True) -> httpx.Client:
        """Return an HTTP client that talks to the site by its name, from the local address ``address``.

        The name goes in the ``Host`` header and in the SNI of the handshake; the trial certificate is not checked.
        """
        scheme, port = ("https", self.https_port) if https else ("http", self.http_port)
        return httpx.Client(
            base_url=f"{scheme}://127.0.0.1:{port}",
            headers={"Host": SERVER_NAME},
            transport=httpx.HTTPTransport(local_address=address, verify=_unverified_context()),
            event_hooks={"request": [_name_the_site]},
            timeout=CLIENT_TIMEOUT_S,
        )

    def raw(self, path: str, *, host: str, tls: bool) -> bytes:
        """Send ``GET path`` as written and return everything that comes back, empty if the site just closes.

        An HTTP library tidies a path (``/../``): this one does not.
        """
        request = f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode()
        answer = b""
        port = self.https_port if tls else self.http_port
        with (
            suppress(ConnectionResetError),
            socket.create_connection(("127.0.0.1", port), timeout=CLIENT_TIMEOUT_S) as plain,
            _unverified_context().wrap_socket(plain, server_hostname=SERVER_NAME) if tls else plain as sock,
        ):
            sock.sendall(request)
            while chunk := sock.recv(65536):
                answer += chunk
        return answer

    def handshake(self, server_name: str | None) -> None:
        """Do the TLS handshake of port 443 with ``server_name`` as SNI (none for ``None``), then close.

        Raises ``ssl.SSLError`` when the site refuses it.
        """
        with socket.create_connection(("127.0.0.1", self.https_port), timeout=CLIENT_TIMEOUT_S) as plain:
            _unverified_context().wrap_socket(plain, server_hostname=server_name).close()


def _unverified_context() -> ssl.SSLContext:
    """Return a client context that accepts any certificate: the trial one is signed by nobody."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _name_the_site(request: httpx.Request) -> None:
    """Put the name of the site in the SNI of the handshake: the client connects to ``127.0.0.1``."""
    request.extensions["sni_hostname"] = SERVER_NAME


def _read_dates(certificate: Path) -> tuple[datetime, datetime]:
    """Return the start and the end of the validity of the certificate in the file ``certificate``."""
    parsed = x509.load_pem_x509_certificate(certificate.read_bytes())
    return parsed.not_valid_before_utc, parsed.not_valid_after_utc


def _write_certificate(folder: Path) -> None:
    """Write a self-signed certificate for ``SERVER_NAME``, as ``fullchain.pem``, and its key as ``privkey.pem``."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SERVER_NAME)])
    today = datetime.now(UTC).replace(microsecond=0)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(today - timedelta(days=1))
        .not_valid_after(today + timedelta(days=63))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(SERVER_NAME)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder.mkdir()
    (folder / "fullchain.pem").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (folder / "privkey.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )


def _write_build(dist: Path) -> None:
    """Write a trial build as big as the real one (37 files): two pages, a service worker, a manifest, hashed assets.

    A file of the real build is asked for once at the first visit of a device: a limit that counted them would show.
    """
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX_HTML)
    (dist / "wifi.html").write_text(WIFI_HTML)
    (dist / "sw.js").write_text("self.skipWaiting();")
    (dist / "manifest.webmanifest").write_text('{"name": "Marmotte"}')
    for number in range(32):
        (dist / "assets" / f"chunk-{number}-abc123.js").write_text(f"console.log({number});")
    (dist / "assets" / "app-abc123.js").write_text("console.log('app');")
    (dist.parent / "secret.txt").write_text(OUTSIDE_TEXT)
    # Links that leave the build, as a deployment (or anybody) could leave one: nginx must never follow them.
    (dist / "link.txt").symlink_to(dist.parent / "secret.txt")
    (dist / "assets" / "link.js").symlink_to(dist.parent / "secret.txt")


def _free_ports(count: int) -> list[int]:
    """Return ``count`` different ports that nothing listens on (they are all held until each one is known)."""
    probes = [socket.socket() for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [probe.getsockname()[1] for probe in probes]
    finally:
        for probe in probes:
            probe.close()


def _replace(text: str, old: str, new: str) -> str:
    """Replace ``old`` by ``new`` in ``text``; fail if ``text`` lacks ``old`` (nginx.conf moved: so must this)."""
    if old not in text:
        raise AssertionError(f"nginx.conf no longer holds {old!r}: update the helper of the tests")
    return text.replace(old, new)


def fill_conf(text: str, folder: Path, http_port: int, https_port: int, web_port: int) -> str:
    """Return ``text`` (the ``nginx.conf`` of the repository) filled in for a run in ``folder``, without root."""
    temp_paths = "".join(
        f"\n    {name}_temp_path {folder}/{name};" for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi")
    )
    for old, new in [
        ("@SERVER_NAME@", SERVER_NAME),
        ("@CERT_DIR@", str(folder / "certificate")),
        ("/srv/marmotte/frontend", str(folder / "dist")),
        ("server 127.0.0.1:8000;", f"server 127.0.0.1:{web_port};"),
        # Both ports, on the loopback only; the IPv6 lines go (a machine may have no IPv6).
        ("listen 80", f"listen 127.0.0.1:{http_port}"),
        ("listen 443", f"listen 127.0.0.1:{https_port}"),
        ("listen [::]", "#listen [::]"),
        # What a user without root cannot do: change user, write in /run and /var, use the folders of the system.
        ("user www-data;", ""),
        ("pid /run/nginx.pid;", f"pid {folder}/nginx.pid;"),
        # `info`, not `warn`: the clients that leave (`info`) show in the log that a failure attaches (`Site.log_tail`),
        # next to the refusals (`warn`).
        ("error_log /var/log/nginx/error.log warn;", f"error_log {folder}/error.log info;"),
        # At the start of its line: a comment may say "http {" too.
        ("\nhttp {\n", "\nhttp {" + temp_paths + "\n"),
    ]:
        text = _replace(text, old, new)
    return text


def _wait_for_ports(nginx: subprocess.Popen[bytes], ports: list[int], folder: Path) -> None:
    """Wait until nginx listens on ``ports``; fail with its messages if it stops, or if it is too slow."""
    deadline = time.monotonic() + START_TIMEOUT_S
    for port in ports:
        while nginx.poll() is None and time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
            except OSError:
                time.sleep(0.05)
            else:
                break
        else:
            nginx.kill()
            errors = nginx.communicate()[1]
            log = folder / "error.log"
            raise RuntimeError(
                f"nginx does not listen on port {port}:\n{errors.decode(errors='replace')}\n"
                f"{log.read_text() if log.exists() else ''}"
            )


@contextmanager
def running_nginx(folder: Path, *, setup_wifi: bool = False) -> Generator[Site]:
    """Run the ``nginx.conf`` of the repository in the empty folder ``folder``, with a fake web; stop all when done.

    With ``setup_wifi``, the address that the site listens on here is taken for the one of the setup Wi-Fi.

    Meant for a normal user: the ``user`` line is removed, so run as root the workers would become ``nobody`` and could
    not read the folder of the test (a private folder of pytest). The CI and the Pi run the tests as a normal user.
    """
    program = _find_nginx()
    if program is None:
        raise RuntimeError(NGINX_NOT_FOUND)
    web = FakeWeb()
    _write_build(folder / "dist")
    _write_certificate(folder / "certificate")
    http_port, https_port = _free_ports(2)
    conf = folder / "nginx.conf"
    text = fill_conf(NGINX_CONF.read_text(), folder, http_port, https_port, web.port)
    if setup_wifi:
        # Only the line of the `map` (with its indent): the expected `Host` and the redirect keep the real address.
        text = _replace(text, f"    {SETUP_ADDRESS} 1;", "    127.0.0.1 1;")
    conf.write_text(text)
    # In the foreground, so that stopping it is a signal to this process. `-e`: the error log before the file is read.
    nginx = subprocess.Popen(
        [program, "-p", str(folder), "-e", str(folder / "error.log"), "-c", str(conf), "-g", "daemon off;"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_ports(nginx, [http_port, https_port], folder)
        yield Site(http_port, https_port, web, folder)
    finally:
        nginx.terminate()
        try:
            nginx.wait(timeout=10)
        except subprocess.TimeoutExpired:
            nginx.kill()
            nginx.wait()
        if nginx.stderr is not None:
            nginx.stderr.close()
        web.release.set()
        web.stop()
