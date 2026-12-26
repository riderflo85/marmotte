from ninja import Schema

from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import MicStatus
from marmotte.common.enums import MicTestState
from marmotte.common.enums import Mode
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.common.enums import WifiBand
from marmotte.phones.schemas import PhoneOut


class MicOut(Schema):
    status: MicStatus
    """State of the micro, from the live status of the detection and the last noise test."""
    level_db: float | None
    """Level of the sound in dBFS for the gauge of the app, only during a noise test; ``null`` otherwise."""


class MicTestOut(Schema):
    state: MicTestState
    """Progress, then result, of the noise test; ``idle`` before the first one."""
    remaining_s: float | None
    """Seconds left of the running test; ``null`` when none runs."""


class CameraOut(Schema):
    status: CameraStatus
    """State of the camera, from go2rtc: ``standby`` is a camera on demand that sleeps until the live opens."""
    failure_accepted: bool
    """Whether a parent accepted the failure of the camera: the app stops warning about it."""
    day_night: DayNight
    """Choice of the parents between day and night: the app shows the image in black and white at ``night``."""


class NetworkOut(Schema):
    status: ComponentStatus
    """State of the network: ``ok`` when connected with the setup Wi-Fi closed."""
    link: NetworkLink
    """How the babyphone is reached; ``setup`` as soon as the setup Wi-Fi is open, even with the cable plugged."""
    ssid: str | None
    """Name of the Wi-Fi the Pi has joined, whatever the link; ``null`` without one."""
    band: WifiBand | None
    """Band of that Wi-Fi, in GHz; ``null`` without one."""


class CertificateOut(Schema):
    expires_in_days: int | None
    """Whole days left of the certificate that is served, 0 once expired; ``null`` when not known (the PC, a Pi that
    has no right time yet, a web server that does not answer)."""
    renewal_late: bool
    """Whether less than a fifth of the lifetime is left: the renewal should have happened, the app warns."""


class StateOut(Schema):
    """The whole state of the babyphone, as the parents' app shows it and as the event stream pushes it.

    Durations are relative (``…_remaining_s``): the clock of a phone may differ from the one of the Pi, so the app
    counts down by itself from the moment it receives them.
    """

    mode: Mode
    """Mode the babyphone is in."""
    service: Service
    """What the parents launched: kept across a reboot, while ``mode`` also tells the start-up and the maintenance."""
    countdown_remaining_s: float | None
    """Seconds left of the countdown of the Sieste; ``null`` outside the ``countdown`` mode."""
    startup_remaining_s: float | None
    """Seconds left of the wait for the network, the camera and the micro after the boot; ``null`` unless starting."""
    mic: MicOut
    """The micro."""
    mic_test: MicTestOut
    """The noise test of the micro."""
    camera: CameraOut
    """The camera."""
    network: NetworkOut
    """The network."""
    certificate: CertificateOut
    """The certificate that is served."""
    recipients: list[PhoneOut]
    """Every phone of the parents, by identifier, each with whether it receives the alerts."""
    sieste_blocked_by: list[RefusalCode]
    """Why the Sieste cannot be launched now, in the order the launch checks; empty if it can (the button is greyed)."""
    silent_blocked_by: list[RefusalCode]
    """Why the silent watch cannot be launched now, in the order the launch checks; empty if it can."""
    version: str
    """Version of Marmotte that runs."""
