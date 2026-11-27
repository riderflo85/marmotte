"""Settings for the Web Push notifications."""

from marmotte.settings import get_config_value
from marmotte.settings import to_bool

# A final "/" is dropped: navigate = APP_URL + "/live" never doubles the slash.
APP_URL = get_config_value("MARMOTTE_APP_URL", cast=lambda url: url.rstrip("/"))
"""Address of the app, without a final ``/`` (``https://marmotte.example:8443``): base of the links opened by the
notifications; its scheme and host are the ``sub`` of the VAPID tokens. Its host must be in ``ALLOWED_HOSTS``."""

PUSH_TEST_PAGE = get_config_value("MARMOTTE_PUSH_TEST_PAGE", default="false", cast=to_bool)
"""Whether Django serves the Web Push test page under ``/push-test/``."""
