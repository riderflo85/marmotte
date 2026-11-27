import os
import subprocess
import sys

PRINT_SETTINGS = (
    "import django; django.setup(); from django.conf import settings; print(settings.APP_URL, settings.PUSH_TEST_PAGE)"
)
"""Starts Django, then prints the address of the app and whether the test page is on."""
PRINT_VAPID_SUBJECT = "import django; django.setup(); from django.conf import settings; print(settings.VAPID_SUBJECT)"
"""Starts Django, then prints the address that gives the ``sub`` of the VAPID tokens."""


def _run_django(*, code: str = PRINT_SETTINGS, **changes: str) -> subprocess.CompletedProcess[str]:
    """Run ``code`` in a new process, without any .env file, with ``changes`` to the environment of the tests."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)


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

    def test_vapid_subject_defaults_to_the_app_url(self) -> None:
        """Without MARMOTTE_VAPID_SUBJECT, the VAPID tokens name the address of the app."""
        # WHEN
        result = _run_django(
            code=PRINT_VAPID_SUBJECT, MARMOTTE_APP_URL="https://marmotte.example:8443/", MARMOTTE_VAPID_SUBJECT=""
        )
        # THEN
        assert result.stdout.split() == ["https://marmotte.example:8443"], result.stderr

    def test_vapid_subject_replaces_an_app_url_on_localhost(self) -> None:
        """On the PC, MARMOTTE_VAPID_SUBJECT gives the https address that the app on http://localhost cannot give."""
        # WHEN
        result = _run_django(
            code=PRINT_VAPID_SUBJECT,
            MARMOTTE_APP_URL="http://localhost:8000",
            MARMOTTE_VAPID_SUBJECT="https://marmotte.example",
        )
        # THEN
        assert result.stdout.split() == ["https://marmotte.example"], result.stderr
