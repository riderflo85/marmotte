"""Fixtures shared by every test of the package."""

from collections.abc import Iterator
from collections.abc import Mapping
from collections.abc import Sequence
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.test import AsyncClient
from django.test import Client
from pytest_django import Settings

from marmotte.nest.models import Person
from marmotte.nest.utils.attempts import limiter
from marmotte.nest.utils.codes import hash_token
from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.phones.models import Phone
from marmotte.status.runtime import set_runtime

ADMIN_KEY = "test-device-key-of-the-admin"
"""Device key of ``admin_phone``, the one the authenticated clients send."""
SAME_ORIGIN = {"sec-fetch-site": "same-origin"}
"""The header a browser adds to the requests of the app, which every write requires."""


@pytest.fixture(autouse=True)
def _isolated_runtime(settings: Settings, tmp_path: Path) -> None:
    """Give each test its own run folder and turn the simulation off: a test never touches the real ``RUN_DIR``."""
    settings.RUN_DIR = tmp_path / "run"
    settings.SIMULATION = False


@pytest.fixture(autouse=True)
def _clock_set(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Take the clock as set, whatever the machine says: the texts of the notifications depend on it."""
    monkeypatch.setattr("marmotte.common.clock_sync.TIMESYNC_DIR", tmp_path / "no-timesync")


@pytest.fixture(autouse=True)
def _no_network_command(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test starts ``nmcli`` nor ``iw``, even on a machine that has them: the runtime gets a runner that refuses."""

    async def refuse(args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
        raise NetworkUnavailable("no command in the tests")

    monkeypatch.setattr("marmotte.status.runtime.run_command", refuse)


@pytest.fixture(autouse=True)
def _fresh_web_runtime() -> Iterator[None]:
    """Forget the runtime of the web service after each test: none leaks its noise test or its clock into another."""
    yield
    set_runtime(None)


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings: Settings) -> None:
    """Hash the codes quickly: the real hasher costs about a second on each call."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _fresh_attempts() -> None:
    """Forget the wrong codes of the other tests."""
    limiter.clear()


@pytest.fixture
def admin_phone(db: None) -> Phone:
    """A paired device of the super admin, without subscription nor alerts, so that it is never a recipient."""
    person = Person.objects.create(name="Parent A", is_admin=True)
    return Phone.objects.create(name="Admin phone", person=person, key_hash=hash_token(ADMIN_KEY))


@pytest.fixture
def phone_client(admin_phone: Phone) -> Client:
    """The test client of ``admin_phone``: its cookie, and the header of a request of the app."""
    client = Client(headers=SAME_ORIGIN)
    client.cookies[django_settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
    return client


@pytest.fixture
def async_phone_client(admin_phone: Phone) -> AsyncClient:
    """``phone_client`` for the asynchronous views."""
    # Not ``headers=``: AsyncClient sends those of its constructor under their WSGI names (``http-sec-fetch-site``).
    client = AsyncClient(sec_fetch_site=SAME_ORIGIN["sec-fetch-site"])
    client.cookies[django_settings.DEVICE_COOKIE_NAME] = ADMIN_KEY
    return client
