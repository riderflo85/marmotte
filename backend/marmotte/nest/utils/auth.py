"""Who calls the API: the device key of the cookie, and the origin of the writes."""

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.http import HttpRequest
from django.utils import timezone
from ninja.security import APIKeyCookie

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode
from marmotte.nest.models import Nest
from marmotte.nest.utils.attempts import limiter
from marmotte.nest.utils.codes import hash_token
from marmotte.nest.utils.seen import touch_seen
from marmotte.phones.models import Phone


def require_same_origin(request: HttpRequest) -> None:
    """Refuse a write that the browser does not say comes from the app itself (``cross_site``).

    ``SameSite=Strict`` lets the other names of the same domain through; a page cannot forge ``Sec-Fetch-Site``.
    """
    if request.method not in ("GET", "HEAD") and request.headers.get("Sec-Fetch-Site") != "same-origin":
        raise ActionRefused(RefusalCode.CROSS_SITE, "This request does not come from the app.")


class DeviceKeyAuth(APIKeyCookie):
    """The authentication of the whole API: the calling device, found by the key of its cookie."""

    # The name in the OpenAPI schema; ``_get_key`` reads the setting at each request.
    param_name = settings.DEVICE_COOKIE_NAME

    def __init__(self) -> None:
        # No CSRF token of Django: ``require_same_origin`` does that job.
        super().__init__(csrf=False)

    def _get_key(self, request: HttpRequest) -> str | None:
        return request.COOKIES.get(settings.DEVICE_COOKIE_NAME)

    def authenticate(self, request: HttpRequest, key: str | None) -> Phone | None:
        """Give the device of ``key``, with its person, or ``None``: no key, an unknown one or a removed device."""
        if not key:
            return None
        phone = Phone.objects.select_related("person").filter(key_hash=hash_token(key)).first()
        if phone is None:
            return None
        require_same_origin(request)
        touch_seen(phone, timezone.now())
        return phone


class PublicSameOrigin:
    """The authentication of the public writes: no key, but they too must come from the app."""

    def __call__(self, request: HttpRequest) -> bool:
        require_same_origin(request)
        return True


def calling_phone(request: HttpRequest) -> Phone:
    """Return the device that calls, of a route behind ``DeviceKeyAuth``."""
    return request.auth  # pyright: ignore[reportAttributeAccessIssue]


def read_again(phone: Phone) -> Phone:
    """Return ``phone`` as the database has it, or refuse (``not_paired``) if it was removed since it was authenticated.

    Call it inside the transaction that writes.
    """
    current = Phone.objects.select_related("person").filter(pk=phone.pk).first()
    if current is None:
        raise ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired.")
    return current


def require_admin(phone: Phone) -> None:
    """Refuse (``admin_only``) a device that is not one of the super admin."""
    if phone.person is None or not phone.person.is_admin:
        raise ActionRefused(RefusalCode.ADMIN_ONLY, "Only the super admin can do this.")


def read_nest() -> Nest:
    """Return the nest, or refuse (``not_paired``): it was erased since the device was authenticated."""
    nest = Nest.current()
    if nest is None:
        raise ActionRefused(RefusalCode.NOT_PAIRED, "This device is not paired.")
    return nest


def wrong_security_code() -> ActionRefused:
    """Build the refusal of a security code that is not the one of the nest."""
    return ActionRefused(RefusalCode.WRONG_SECURITY_CODE, "That is not the security code of the nest.")


def check_security_code(phone: Phone, code: str | None) -> str:
    """Try ``code``, a wrong one counted against ``phone``; return the hash it matched.

    Slow: call it outside any write transaction, then check in the transaction that the hash is still the one in force.
    """
    with limiter.attempt(f"phone:{phone.pk}", RefusalCode.WRONG_SECURITY_CODE):
        checked_hash = read_nest().security_code_hash
        if not check_password(code or "", checked_hash):
            raise wrong_security_code()
    return checked_hash
