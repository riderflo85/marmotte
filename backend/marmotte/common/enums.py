"""Enumerations shared by every Marmotte service."""

from enum import StrEnum


class Mode(StrEnum):
    """Monitoring mode of the babyphone."""

    STARTING = "starting"
    COUNTDOWN = "countdown"
    SIESTE = "sieste"
    SILENT = "silent"
    MAINTENANCE = "maintenance"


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
