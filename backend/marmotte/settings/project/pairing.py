"""Settings for the pairing of the devices: the cookie that holds the device key."""

# Development, on the PC, is served in plain HTTP: prod.py adds ``Secure`` and the ``__Host-`` prefix.
DEVICE_COOKIE_NAME = "marmotte-device"
"""Name of the cookie of the device key."""
DEVICE_COOKIE_SECURE = False
"""Whether the browser sends the cookie over HTTPS only."""
