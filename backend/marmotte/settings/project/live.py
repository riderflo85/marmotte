"""Settings for the live: the image and the sound relayed from go2rtc."""

from marmotte.settings import get_config_value
from marmotte.settings import to_bool

# A final "/" is dropped: GO2RTC_URL + "/api/streams" never doubles the slash.
GO2RTC_URL = get_config_value("MARMOTTE_GO2RTC_URL", default="http://127.0.0.1:1984", cast=lambda url: url.rstrip("/"))
"""Address of the HTTP API of go2rtc, without a final ``/``: the one it listens on (``api.listen``), on this machine."""

LIVE_TEST_PAGE = get_config_value("MARMOTTE_LIVE_TEST_PAGE", default="false", cast=to_bool)
"""Whether Django serves the live test page under ``/live-test/``."""
