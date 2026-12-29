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


class DayNight(StrEnum):
    """Position of the IR-cut filter of the camera, chosen by the parents."""

    DAY = "day"
    NIGHT = "night"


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
    SIESTE_STARTED = "sieste_started"
    SILENT_STARTED = "silent_started"
    SIESTE_ENDED = "sieste_ended"
    SILENT_ENDED = "silent_ended"
    SIESTE_RESUMED = "sieste_resumed"
    SILENT_RESUMED = "silent_resumed"
    MIC_FAILED = "mic_failed"
    MIC_RESTORED = "mic_restored"
    MIC_RESTORED_SILENT = "mic_restored_silent"
    DETECTION_FAILED = "detection_failed"
    DETECTION_UNSTABLE = "detection_unstable"
    DETECTION_RESTORED = "detection_restored"
    DETECTION_RESTORED_SILENT = "detection_restored_silent"
    SENDING_FAILED = "sending_failed"
    SENDING_FAILED_NO_ALERTS = "sending_failed_no_alerts"
    SENDING_RESTORED = "sending_restored"
    SENDING_RESTORED_ONLY = "sending_restored_only"
    CAMERA_FAILED = "camera_failed"
    CAMERA_UNSTABLE = "camera_unstable"
    CAMERA_RESTORED = "camera_restored"
    RECIPIENT_ADDED = "recipient_added"
    CERTIFICATE_LATE = "certificate_late"
    CERTIFICATE_EXPIRED = "certificate_expired"
    NAME_NOT_UPDATED = "name_not_updated"
    DEVICE_PAIRED = "device_paired"
    ADMIN_RECOVERED = "admin_recovered"
    DEVICE_REMOVED = "device_removed"
    NEST_ERASED = "nest_erased"
    DEVICE_ABSENT = "device_absent"


class NetworkLink(StrEnum):
    """How the babyphone is reached on the network."""

    ETHERNET = "ethernet"
    WIFI = "wifi"
    SETUP = "setup"
    NONE = "none"


class WifiBand(StrEnum):
    """Radio band of a Wi-Fi network, in GHz."""

    GHZ_2_4 = "2.4"
    GHZ_5 = "5"


class ComponentStatus(StrEnum):
    """State of a part of the babyphone that the web service cannot see for itself (camera, network)."""

    OK = "ok"
    FAILED = "failed"
    UNKNOWN = "unknown"


class CameraStatus(StrEnum):
    """State of the camera as the web service works it out from go2rtc."""

    OK = "ok"
    FAILED = "failed"
    UNKNOWN = "unknown"
    STANDBY = "standby"


class MicStatus(StrEnum):
    """State of the micro as the web service sees it, from the live status of the detection and the noise test."""

    OK = "ok"
    SILENT = "silent"
    TEST_FAILED = "test_failed"
    UNKNOWN = "unknown"


class MicTestState(StrEnum):
    """Progress, then result, of the 5 second test with a noise made by the parent."""

    IDLE = "idle"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    UNAVAILABLE = "unavailable"


class ClimateLevel(StrEnum):
    """Colour of a temperature or of a humidity of the room."""

    GREEN = "green"
    YELLOW = "yellow"
    ORANGE = "orange"


class WatchedPart(StrEnum):
    """Part of the babyphone whose failures the web service watches, and tells the parents."""

    DETECTION = "detection"
    SENDING = "sending"
    CAMERA = "camera"
    MIC = "mic"


class FailureNotice(StrEnum):
    """What is said of the failures of a watched part; as an announcement, ``none`` says that it works again."""

    NONE = "none"
    FAILED = "failed"
    UNSTABLE = "unstable"


class RefusalCode(StrEnum):
    """Why an action asked by the parents is refused (the API answers with it, the app shows a text for it)."""

    MAINTENANCE = "maintenance"
    MIC_NOT_OK = "mic_not_ok"
    NO_RECIPIENT = "no_recipient"
    NO_VALID_RECIPIENT = "no_valid_recipient"
    ALREADY_RUNNING = "already_running"
    SIESTE_RUNNING = "sieste_running"
    NOT_IN_SERVICE = "not_in_service"
    LAST_RECIPIENT = "last_recipient"
    TEST_RUNNING = "test_running"
    DETECTION_UNAVAILABLE = "detection_unavailable"
    DETECTION_STARTING = "detection_starting"
    CAMERA_NOT_FAILED = "camera_not_failed"
    REBOOT_NOT_NEEDED = "reboot_not_needed"
    REBOOT_UNAVAILABLE = "reboot_unavailable"
    LIVE_UNAVAILABLE = "live_unavailable"
    NOT_PAIRED = "not_paired"
    CROSS_SITE = "cross_site"
    ADMIN_ONLY = "admin_only"
    TOO_MANY_ATTEMPTS = "too_many_attempts"
    PAIRING_REFUSED = "pairing_refused"
    NEST_EXISTS = "nest_exists"
    NEST_FULL = "nest_full"
    NAME_TAKEN = "name_taken"
    LAST_ADMIN_DEVICE = "last_admin_device"
    WRONG_SECURITY_CODE = "wrong_security_code"
    SETUP_NETWORK = "setup_network"
    NETWORK_IN_USE = "network_in_use"
    NETWORK_KNOWN = "network_known"
    NETWORK_BUSY = "network_busy"
    NETWORK_UNAVAILABLE = "network_unavailable"
    SETUP_WIFI_CLOSED = "setup_wifi_closed"
