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
    """Reason the app can read: a ``RefusalCode`` value (refused action) or ``not_found`` (missing object, 404)."""
    retry_after_s: int | None = None
    """Seconds to wait before trying again, when there were too many tries."""
    phone_name: str | None = None
    """Name of the device unused for the longest time, when the nest is full."""
    suggested_name: str | None = None
    """First free name to offer, when a person already has the one asked."""

    @classmethod
    def from_refusal(cls, refusal: ActionRefused) -> Self:
        """Build the answer to an action that is refused from the refusal raised by the rules."""
        return cls(
            detail=refusal.detail,
            code=refusal.code.value,
            retry_after_s=refusal.retry_after_s,
            phone_name=refusal.phone_name,
            suggested_name=refusal.suggested_name,
        )


def refusal_response(refusal: ActionRefused) -> Status[ErrorOut]:
    """Build the answer to a refused action: an ``ErrorOut`` with the HTTP status of ``refusal_status`` (see there)."""
    return Status(refusal_status(refusal), ErrorOut.from_refusal(refusal))
