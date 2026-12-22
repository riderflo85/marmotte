"""Settings for the Web Push notifications."""

from marmotte.settings import get_config_value
from marmotte.settings import to_bool

# A final "/" is dropped: navigate = APP_URL + "/live" never doubles the slash.
APP_URL = get_config_value("MARMOTTE_APP_URL", cast=lambda url: url.rstrip("/"))
"""Address of the app, without a final ``/`` and with its port unless it is 443 (``https://marmotte.example`` on the Pi,
``http://localhost:4173`` on the PC): base of the links opened by the notifications, and the default of
``VAPID_SUBJECT``. Its host must be in ``ALLOWED_HOSTS``."""

VAPID_SUBJECT = get_config_value("MARMOTTE_VAPID_SUBJECT", default=APP_URL)
"""Address whose scheme and host are the ``sub`` of the VAPID tokens: ``APP_URL`` unless set. py_vapid refuses an
http address: on the PC, where the app is ``http://localhost:4173``, set it to ``https://marmotte.example``."""

PUSH_TEST_PAGE = get_config_value("MARMOTTE_PUSH_TEST_PAGE", default="false", cast=to_bool)
"""Whether Django serves the Web Push test page under ``/push-test/``."""
