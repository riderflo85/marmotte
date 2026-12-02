from typing import Self

from ninja import Schema
from ninja import Status

from marmotte.base.utils.errors import ActionRefused
from marmotte.base.utils.errors import refusal_status


class ErrorOut(Schema):
    """What the API answers when it refuses or cannot find something: a sentence and a code the app can read."""

    detail: str
    """A sentence that says what is wrong, for a developer (the app shows its own text for ``code``)."""
    code: str
    """Reason the app can read: a ``RefusalCode`` value (refused action, 409) or ``not_found`` (missing object, 404)."""

    @classmethod
    def from_refusal(cls, refusal: ActionRefused) -> Self:
        """Build the answer to an action that is refused (409) from the refusal raised by the rules."""
        return cls(detail=refusal.detail, code=refusal.code.value)


def refusal_response(refusal: ActionRefused) -> Status[ErrorOut]:
    """Build the answer to a refused action: an ``ErrorOut`` with the HTTP status of ``refusal_status`` (409 or 503)."""
    return Status(refusal_status(refusal), ErrorOut.from_refusal(refusal))
