"""Errors raised by the actions of the parents, and answered by the API."""

from marmotte.common.enums import RefusalCode


# A refusal is an answer, not a fault: the name says what happened, so it does not end with "Error".
class ActionRefused(Exception):  # noqa: N818
    """An action asked by the parents cannot be done now: ``code`` says why, ``detail`` explains it to a developer."""

    def __init__(self, code: RefusalCode, detail: str) -> None:
        super().__init__(code, detail)
        self.code = code
        """Why the action is refused."""
        self.detail = detail
        """A sentence that says what is wrong, for the logs and the tests (the app shows its own text for ``code``)."""

    def __str__(self) -> str:
        return f"{self.code.value}: {self.detail}"


def refusal_status(refusal: ActionRefused) -> int:
    """Return the HTTP status that answers ``refusal``: 503 when the detection is not running or not ready, else 409.

    A refused action is a conflict with the state of the babyphone (409). Only the lack of the detection, or a
    detection that has just started, is a service that does not answer (yet), which the app tells apart to try again.
    """
    return 503 if refusal.code in (RefusalCode.DETECTION_UNAVAILABLE, RefusalCode.DETECTION_STARTING) else 409
