from typing import Self

from ninja import Schema
from pydantic import model_validator

from marmotte.nest.schemas.pairing import Name
from marmotte.nest.schemas.pairing import SecurityCode


class PersonOut(Schema):
    id: int
    """Identifier of the person."""
    name: str
    """First name or nickname."""
    is_admin: bool
    """Whether this is the super admin."""


class NestOut(Schema):
    name: str
    """Name of the nest."""
    people: list[PersonOut]
    """Every person of the nest, by identifier."""
    phone_id: int
    """Identifier of the calling device."""
    person_id: int
    """Person of the calling device."""
    is_admin: bool
    """Whether the calling device is one of the super admin."""


class NestPatchIn(Schema):
    name: Name | None = None
    """New name of the nest; unchanged when absent."""
    security_code: SecurityCode | None = None
    """New security code; unchanged when absent."""
    current_security_code: SecurityCode | None = None
    """The code in force, asked to change it."""

    @model_validator(mode="after")
    def check_current_code(self) -> Self:
        """Ask for the code in force with a new one."""
        if self.security_code is not None and self.current_security_code is None:
            raise ValueError("security_code needs current_security_code.")
        return self
