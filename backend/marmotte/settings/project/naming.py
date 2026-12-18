"""Settings for the name of the babyphone: the zone at Infomaniak that follows the address of the Pi."""

from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from marmotte.settings import get_config_value
from marmotte.settings.project.notifications import APP_URL

# Lowercase and without a final dot, as the host of APP_URL is read: "Marmotte.Example." is "marmotte.example".
DNS_ZONE = get_config_value("MARMOTTE_DNS_ZONE", default="", cast=lambda zone: zone.lower().removesuffix("."))
"""The zone at Infomaniak (``marmotte.example``, in lowercase and without a final dot) whose ``A`` and ``AAAA`` records
of the name of ``APP_URL`` follow the address of the Pi. Empty: there is no name to keep."""

DNS_CREDENTIALS = get_config_value(
    "MARMOTTE_DNS_CREDENTIALS", default="~/.config/marmotte/infomaniak.ini", cast=lambda path: Path(path).expanduser()
)
"""The file of the Infomaniak token, the one of certbot (``dns_infomaniak_token = <token>``), read at each call."""

_APP_HOST = urlsplit(APP_URL).hostname or ""
# Not the zone itself: the name is a sub-name, so that the records of the apex of the domain are never touched.
if DNS_ZONE and not _APP_HOST.endswith(f".{DNS_ZONE}"):
    raise ImproperlyConfigured(
        f"The host of MARMOTTE_APP_URL ({APP_URL}) must be a sub-name of MARMOTTE_DNS_ZONE ({DNS_ZONE}), such as "
        f"sentinelle.{DNS_ZONE}: the name is kept in that zone, and the records of the zone itself are never changed."
    )
