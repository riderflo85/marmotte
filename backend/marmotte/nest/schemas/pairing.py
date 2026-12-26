from typing import Annotated

from ninja import Schema
from pydantic import StringConstraints

from marmotte.nest.utils.codes import SECURITY_CODE_MAX_LENGTH
from marmotte.nest.utils.codes import SECURITY_CODE_MIN_LENGTH

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[^\x00-\x1f\x7f-\x9f\u2028\u2029]*$"
    ),
]
"""A name typed by a parent: of the nest, of a person or of a device. It goes into notifications and logs, so no control
character nor line break; the invisible joiners of the emoji stay."""
SecurityCode = Annotated[
    str, StringConstraints(min_length=SECURITY_CODE_MIN_LENGTH, max_length=SECURITY_CODE_MAX_LENGTH)
]
"""The security code, taken as typed."""
TypedCode = Annotated[str, StringConstraints(max_length=40)]
"""A drawn code as typed, with its spaces and dashes."""


class PairingOut(Schema):
    nest_exists: bool
    """Whether somebody has created the nest."""
    setup_open: bool
    """Whether the setup Wi-Fi is open: the network of the place is then to be chosen first."""


class CreateNestIn(Schema):
    label_code: TypedCode
    """Code of the label stuck on the babyphone."""
    nest_name: Name
    """Name of the new nest."""
    security_code: SecurityCode
    """Code asked to every new device."""
    person_name: Name
    """First name or nickname of the super admin."""
    device_name: Name
    """Short name of this device."""


class JoinNestIn(Schema):
    nest_name: Name
    """Name of the nest to join."""
    security_code: SecurityCode
    """Security code of the nest."""
    invitation_code: TypedCode
    """Code shown by the device that invites."""
    device_name: Name
    """Short name of this device."""


class RecoverAdminIn(Schema):
    label_code: TypedCode
    """Code of the label stuck on the babyphone."""
    security_code: SecurityCode
    """Security code of the nest."""
    device_name: Name
    """Short name of this device."""


class PairedOut(Schema):
    phone_id: int
    """Identifier of this device."""
    receives_alerts: bool
    """Whether it takes the place of a recipient: it then has to subscribe to the notifications."""
