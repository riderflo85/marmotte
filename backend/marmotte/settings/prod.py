"""Settings for production, on the Pi."""

from marmotte.settings.base import *

DEBUG = False

# Cookies only over HTTPS (the app is served in HTTPS, lot 7).
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
# ``__Host-``: the browser only takes it Secure, on ``/`` and without Domain, so no sibling name can set it.
DEVICE_COOKIE_NAME = "__Host-marmotte-device"
DEVICE_COOKIE_SECURE = True
