"""Errors raised by the actions of the parents, and answered by the API."""

from marmotte.common.enums import RefusalCode

UNAVAILABLE_CODES = frozenset(
    {
        RefusalCode.DETECTION_UNAVAILABLE,
        RefusalCode.DETECTION_STARTING,
        RefusalCode.LIVE_UNAVAILABLE,
        RefusalCode.NETWORK_UNAVAILABLE,
        RefusalCode.REBOOT_UNAVAILABLE,
    }
)
"""The refusals that the API answers with 503: a service the action needs does not answer (yet)."""
CALLER_STATUSES = {
    RefusalCode.NOT_PAIRED: 401,
    RefusalCode.CROSS_SITE: 403,
    RefusalCode.ADMIN_ONLY: 403,
    RefusalCode.SETUP_WIFI_CLOSED: 403,
    RefusalCode.TOO_MANY_ATTEMPTS: 429,
}
"""The statuses of the refusals about who calls, or how often."""


# A refusal is an answer, not a fault: the name says what happened, so it does not end with "Error".
class ActionRefused(Exception):  # noqa: N818
    """An action asked by the parents cannot be done now: ``code`` says why, ``detail`` explains it to a developer."""

    def __init__(
        self,
        code: RefusalCode,
        detail: str,
        *,
        retry_after_s: int | None = None,
        phone_name: str | None = None,
        suggested_name: str | None = None,
    ) -> None:
        super().__init__(code, detail)
        self.code = code
        """Why the action is refused."""
        self.detail = detail
        """A sentence that says what is wrong, for the logs and the tests (the app shows its own text for ``code``)."""
        self.retry_after_s = retry_after_s
        """Seconds to wait before trying again, for ``TOO_MANY_ATTEMPTS``."""
        self.phone_name = phone_name
        """Name of the device the app has to tell about, for ``NEST_FULL``."""
        self.suggested_name = suggested_name
        """First free name to offer, for ``NAME_TAKEN``."""

    def __str__(self) -> str:
        return f"{self.code.value}: {self.detail}"


def refusal_status(refusal: ActionRefused) -> int:
    """Return the HTTP status that answers ``refusal``: 401, 403 or 429 about the caller, 503 or else 409.

    A refused action is a conflict with the state of the babyphone (409). The lack of the detection, a detection that
    has just started, or a go2rtc that does not answer the live is a service that does not answer (yet), which the app
    tells apart to try again (503).
    """
    if refusal.code in CALLER_STATUSES:
        return CALLER_STATUSES[refusal.code]
    return 503 if refusal.code in UNAVAILABLE_CODES else 409
