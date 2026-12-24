from typing import Self

from ninja import Schema
from pydantic import model_validator

from marmotte.nest.schemas.pairing import Name


class InvitationIn(Schema):
    person_id: int | None = None
    """Person of the nest who gets the new device."""
    person_name: Name | None = None
    """Name of a new person, instead of ``person_id``."""
    replaces_id: int | None = None
    """Device of that person that the new one replaces."""

    @model_validator(mode="after")
    def check_target(self) -> Self:
        """Ask for a person of the nest or a new name, and a replacement only for the former."""
        if (self.person_id is None) == (self.person_name is None):
            raise ValueError("Give person_id or person_name, not both.")
        if self.replaces_id is not None and self.person_id is None:
            raise ValueError("replaces_id needs person_id.")
        return self


class InvitationOut(Schema):
    code: str
    """Code to type on the new device."""
    expires_in_s: int
    """Life of the code, in seconds."""
    app_url: str
    """Address of the app, for the QR code."""
