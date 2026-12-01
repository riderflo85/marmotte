"""Enumerations shared by every Marmotte service."""

from enum import StrEnum


class Mode(StrEnum):
    """Monitoring mode of the babyphone."""

    STARTING = "starting"
    SETUP = "setup"
    COUNTDOWN = "countdown"
    SIESTE = "sieste"
    SILENT = "silent"
    MAINTENANCE = "maintenance"


class Service(StrEnum):
    """What the parents launched, kept across a reboot (the mode is computed from it and from the boot)."""

    NONE = "none"
    SIESTE = "sieste"
    SILENT = "silent"


class SoundClass(StrEnum):
    """Sound categories retained from YAMNet."""

    CRY = "cry"
    WHIMPER = "whimper"
    BABBLE = "babble"
    LAUGH = "laugh"
    SCREAM = "scream"


class Sensitivity(StrEnum):
    """Detection sensitivity chosen in the app."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class NotificationKind(StrEnum):
    """Kind of a push notification: an alert, or an information message for the parents."""

    # Alerts: same values as SoundClass, an alert is NotificationKind(sound_class.value).
    CRY = "cry"
    WHIMPER = "whimper"
    BABBLE = "babble"
    LAUGH = "laugh"
    SCREAM = "scream"
    # Information messages.
    RECIPIENT_REMOVED = "recipient_removed"
    SUBSCRIPTION_INVALID = "subscription_invalid"
    TEST = "test"


class ComponentStatus(StrEnum):
    """State of a part of the babyphone that the web service cannot see for itself (camera, network)."""

    OK = "ok"
    FAILED = "failed"
    UNKNOWN = "unknown"
