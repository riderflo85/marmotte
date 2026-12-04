import os
import subprocess
import sys

PRINT_SETTINGS = (
    "import django; django.setup(); from django.conf import settings; "
    "print(settings.GO2RTC_URL, settings.LIVE_TEST_PAGE)"
)
"""Starts Django, then prints the address of go2rtc and whether the live test page is on."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Run ``PRINT_SETTINGS`` in a new process, without any .env file, with ``changes`` to the test environment."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_SETTINGS], env=env, capture_output=True, text=True, check=False)


class TestLiveSettings:
    def test_go2rtc_url_default(self) -> None:
        """Without MARMOTTE_GO2RTC_URL, go2rtc is on the local port it listens on by default."""
        # WHEN
        result = _run_django(MARMOTTE_GO2RTC_URL="")
        # THEN
        assert result.stdout.split() == ["http://127.0.0.1:1984", "False"], result.stderr

    def test_go2rtc_url_drops_final_slash(self) -> None:
        """A final "/" is dropped from the address of go2rtc, so that the paths never get "//"."""
        # WHEN
        result = _run_django(MARMOTTE_GO2RTC_URL="http://127.0.0.1:2984/")
        # THEN
        assert result.stdout.split() == ["http://127.0.0.1:2984", "False"], result.stderr

    def test_live_test_page_is_off_by_default(self) -> None:
        """Without MARMOTTE_LIVE_TEST_PAGE, the live test page is off."""
        # WHEN
        result = _run_django(MARMOTTE_LIVE_TEST_PAGE="")
        # THEN
        assert result.stdout.split() == ["http://127.0.0.1:9", "False"], result.stderr

    def test_live_test_page_can_be_turned_on(self) -> None:
        """MARMOTTE_LIVE_TEST_PAGE=true turns the live test page on."""
        # WHEN
        result = _run_django(MARMOTTE_LIVE_TEST_PAGE="true")
        # THEN
        assert result.stdout.split() == ["http://127.0.0.1:9", "True"], result.stderr
