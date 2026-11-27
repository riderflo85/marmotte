import os
import subprocess
import sys

PRINT_SETTINGS = (
    "import django; django.setup(); from django.conf import settings; print(settings.APP_URL, settings.PUSH_TEST_PAGE)"
)
"""Starts Django, then prints the address of the app and whether the test page is on."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Start Django in a new process, without any .env file, with ``changes`` to the environment of the tests."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_SETTINGS], env=env, capture_output=True, text=True, check=False)


class TestNotificationSettings:
    def test_app_url_is_required(self) -> None:
        """Django refuses to start without the address of the app."""
        # WHEN
        result = _run_django(MARMOTTE_APP_URL="")
        # THEN
        assert result.returncode != 0
        assert "MARMOTTE_APP_URL is required" in result.stderr

    def test_app_url_loses_its_final_slash(self) -> None:
        """A final "/" is dropped from the address of the app, so that the links never get "//"."""
        # WHEN
        result = _run_django(MARMOTTE_APP_URL="https://marmotte.example:8443/")
        # THEN
        assert result.stdout.split() == ["https://marmotte.example:8443", "False"], result.stderr

    def test_push_test_page_is_off_by_default(self) -> None:
        """Without MARMOTTE_PUSH_TEST_PAGE, the test page is off."""
        # WHEN
        result = _run_django(MARMOTTE_PUSH_TEST_PAGE="")
        # THEN
        assert result.stdout.split() == ["https://marmotte.example", "False"], result.stderr
