import os
import subprocess
import sys

import pytest

PRINT_SETTINGS = (
    "import django; django.setup(); from django.conf import settings; "
    "print(settings.DNS_ZONE); print(settings.DNS_CREDENTIALS)"
)
"""Starts Django, then prints the DNS zone (an empty line for none) and the credentials file, one per line."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Run ``PRINT_SETTINGS`` in a new process, without any .env file, with ``changes`` to the test environment."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", "HOME": "/home/marmotte", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_SETTINGS], env=env, capture_output=True, text=True, check=False)


class TestNamingSettings:
    def test_defaults(self) -> None:
        """Without a zone, there is no name to keep; without a credentials file, certbot's one is the default."""
        # WHEN
        result = _run_django(MARMOTTE_DNS_ZONE="", MARMOTTE_DNS_CREDENTIALS="")
        # THEN
        assert result.stdout.splitlines() == ["", "/home/marmotte/.config/marmotte/infomaniak.ini"], result.stderr

    def test_home_is_expanded_in_the_credentials(self) -> None:
        """A "~" at the start of MARMOTTE_DNS_CREDENTIALS is the home of the user."""
        # WHEN
        result = _run_django(MARMOTTE_DNS_CREDENTIALS="~/token.ini")
        # THEN
        assert result.stdout.splitlines()[1:] == ["/home/marmotte/token.ini"], result.stderr

    @pytest.mark.parametrize(
        "app_url",
        ["https://sentinelle.marmotte.example", "https://sentinelle.marmotte.example:8443/"],
    )
    def test_zone_that_ends_the_host_of_the_app(self, app_url: str) -> None:
        """The zone is accepted when it ends the host of MARMOTTE_APP_URL, port and slash apart."""
        # WHEN
        result = _run_django(MARMOTTE_DNS_ZONE="marmotte.example", MARMOTTE_APP_URL=app_url)
        # THEN
        assert result.stdout.splitlines()[0] == "marmotte.example", result.stderr

    def test_zone_is_read_in_lowercase_and_without_its_final_dot(self) -> None:
        """A zone written "Marmotte.Example." ends the host "sentinelle.marmotte.example" of the app, and is kept so."""
        # WHEN
        result = _run_django(
            MARMOTTE_DNS_ZONE="Marmotte.Example.", MARMOTTE_APP_URL="https://sentinelle.marmotte.example"
        )
        # THEN
        assert result.stdout.splitlines()[0] == "marmotte.example", result.stderr

    @pytest.mark.parametrize(
        "app_url",
        ["https://sentinelle.other.example", "https://notmarmotte.example", "https://marmotte.example.other.org"],
    )
    def test_zone_foreign_to_the_app_is_refused(self, app_url: str) -> None:
        """A zone that does not end the host of MARMOTTE_APP_URL stops the start, with both values in the message."""
        # WHEN
        result = _run_django(MARMOTTE_DNS_ZONE="marmotte.example", MARMOTTE_APP_URL=app_url)
        # THEN
        assert result.returncode != 0
        assert "ImproperlyConfigured" in result.stderr
        assert "marmotte.example" in result.stderr
        assert app_url in result.stderr

    def test_zone_equal_to_the_host_is_refused(self) -> None:
        """The name must be a sub-name of the zone: the records of the zone itself (its apex) are never touched."""
        # WHEN
        result = _run_django(MARMOTTE_DNS_ZONE="marmotte.example", MARMOTTE_APP_URL="https://marmotte.example")
        # THEN
        assert result.returncode != 0
        assert "ImproperlyConfigured" in result.stderr
        assert "sub-name" in result.stderr
        assert "https://marmotte.example" in result.stderr
