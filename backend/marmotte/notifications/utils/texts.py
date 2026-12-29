"""Texts of the notifications (D88), written by the Pi: the iPhone shows the declarative message as is."""

from dataclasses import dataclass
from datetime import datetime
from typing import assert_never

from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Urgency

ALERT_TTL_S = 600
"""How long Apple or Google keep an alert for an unreachable phone, in seconds (D98)."""
INFO_TTL_S = 86_400
"""How long Apple or Google keep an information message for an unreachable phone, in seconds: one day (D98)."""
NAME_FAILED_TTL_S = 600
"""How long Apple or Google keep the message about the name that could not be updated, in seconds: ten minutes, so that
it does not arrive once the problem is over."""


@dataclass(frozen=True)
class NotificationContent:
    """What a notification shows and how the push service handles it."""

    title: str
    """Title shown on the phone."""
    body: str
    """Text shown under the title."""
    navigate_path: str
    """Path of the app opened when the notification is touched."""
    urgency: Urgency
    """``high`` for an alert, ``normal`` for an information message."""
    ttl_s: int
    """How long the push service keeps the notification for an unreachable phone, in seconds."""


def notification_content(
    kind: NotificationKind,
    event_at: datetime,
    phone_name: str | None = None,
    days: int | None = None,
    time_known: bool = True,
) -> NotificationContent:
    """Return the French texts of a notification and how to send it.

    The time of ``event_at`` is written ``HH:MM`` in the time zone of the babyphone (``TIME_ZONE``).
    For ``SIESTE_STARTED`` and ``SIESTE_RESUMED``, ``event_at`` is the end of the countdown.
    ``phone_name`` names the device the message is about: required for ``SUBSCRIPTION_INVALID``, ``DEVICE_PAIRED``,
    ``ADMIN_RECOVERED`` and ``DEVICE_ABSENT``. ``days`` counts the days without a sign of life: required for
    ``DEVICE_ABSENT``. Without ``time_known`` (the clock of the Pi is not set yet), no text holds a time.
    """
    time = timezone.localtime(event_at).strftime("%H:%M")
    heard = f"Entendu à {time}" if time_known else "L'heure du babyphone n'est pas encore réglée"
    match kind:
        case NotificationKind.CRY:
            return _alert("Bébé pleure", heard)
        case NotificationKind.WHIMPER:
            return _alert("Bébé gémit", heard)
        case NotificationKind.BABBLE:
            return _alert("Bébé babille", heard)
        case NotificationKind.LAUGH:
            return _alert("Bébé rit", heard)
        case NotificationKind.SCREAM:
            return _alert("Bébé crie", heard)
        case NotificationKind.RECIPIENT_REMOVED:
            return _information("Alertes coupées", "Tu ne reçois plus les alertes du babyphone", "/")
        case NotificationKind.SUBSCRIPTION_INVALID:
            if phone_name is None:
                raise ValueError("SUBSCRIPTION_INVALID needs the phone_name of the phone that lost its subscription")
            return _information(
                f"{phone_name} ne reçoit plus les alertes",
                "Ouvre Marmotte sur cet appareil pour activer les notifications",
                "/",
            )
        case NotificationKind.TEST:
            body = f"Envoyée à {time}" if time_known else "Envoyée par le babyphone"
            return _information("Notification de test", body, "/")
        case NotificationKind.SIESTE_STARTED:
            # event_at is the end of the countdown: the time when the alerts become active.
            body = f"Alertes actives à {time}" if time_known else "Alertes actives à la fin du compte à rebours"
            return _information("Sieste lancée", body, "/")
        case NotificationKind.SILENT_STARTED:
            body = f"Alertes coupées depuis {time}" if time_known else "Alertes coupées"
            return _information("Surveillance silencieuse", body, "/")
        case NotificationKind.SIESTE_ENDED:
            body = f"Plus d'alertes depuis {time}" if time_known else "Plus d'alertes"
            return _information("Sieste terminée", body, "/")
        case NotificationKind.SILENT_ENDED:
            body = f"Terminée à {time}" if time_known else "Le babyphone n'est plus en service"
            return _information("Surveillance terminée", body, "/")
        case NotificationKind.SIESTE_RESUMED:
            # event_at is the end of the countdown: the time when the alerts become active.
            end = f"à {time}" if time_known else "à la fin du compte à rebours"
            return _information("Babyphone redémarré", f"Sieste reprise, alertes actives {end}", "/")
        case NotificationKind.SILENT_RESUMED:
            return _information("Babyphone démarré en Surveillance", "Les alertes restent coupées", "/")
        case NotificationKind.MIC_FAILED:
            return _information("Micro en panne", _alerts_down(time, time_known), "/", urgency=Urgency.HIGH)
        case NotificationKind.MIC_RESTORED:
            return _information("Micro rétabli", "Les alertes fonctionnent à nouveau", "/")
        case NotificationKind.MIC_RESTORED_SILENT:
            return _information("Micro rétabli", "Tu peux relancer la sieste", "/")
        case NotificationKind.DETECTION_FAILED:
            return _information("Détection en panne", _alerts_down(time, time_known), "/", urgency=Urgency.HIGH)
        case NotificationKind.DETECTION_UNSTABLE:
            return _information(
                "Détection instable",
                "Elle s'arrête souvent : des pleurs peuvent être manqués",
                "/",
                urgency=Urgency.HIGH,
            )
        case NotificationKind.DETECTION_RESTORED:
            return _information("Détection rétablie", "Les alertes fonctionnent à nouveau", "/")
        case NotificationKind.DETECTION_RESTORED_SILENT:
            return _information("Détection rétablie", "Tu peux relancer la sieste", "/")
        case NotificationKind.SENDING_FAILED:
            return _sending_failed("Pendant une Sieste, les alertes de pleur passent par le service de secours")
        case NotificationKind.SENDING_FAILED_NO_ALERTS:
            return _sending_failed("Les alertes ne partent plus")
        case NotificationKind.SENDING_RESTORED:
            return _information("Notifications rétablies", "Tout fonctionne à nouveau", "/")
        case NotificationKind.SENDING_RESTORED_ONLY:
            return _information("Notifications rétablies", "Les notifications partent à nouveau", "/")
        case NotificationKind.CAMERA_FAILED:
            body = f"Plus d'image depuis {time}" if time_known else "Plus d'image"
            return _information("Caméra en panne", body, "/")
        case NotificationKind.CAMERA_UNSTABLE:
            return _information("Caméra instable", "L'image se coupe souvent", "/")
        case NotificationKind.CAMERA_RESTORED:
            return _information("Caméra rétablie", "L'image est revenue", "/")
        case NotificationKind.RECIPIENT_ADDED:
            return _information("Alertes activées", "Tu reçois les alertes du babyphone", "/")
        case NotificationKind.CERTIFICATE_LATE:
            return _information(
                "Certificat bientôt expiré", "Laisse le babyphone branché sur un réseau qui a internet", "/"
            )
        case NotificationKind.CERTIFICATE_EXPIRED:
            return _information(
                "Le certificat du babyphone a expiré", "L'app ne peut plus s'y connecter", "/", urgency=Urgency.HIGH
            )
        case NotificationKind.NAME_NOT_UPDATED:
            return _information(
                "Babyphone difficile à joindre",
                "Son adresse a changé et n'a pas pu être mise à jour",
                "/",
                urgency=Urgency.HIGH,
                ttl_s=NAME_FAILED_TTL_S,
            )
        case NotificationKind.DEVICE_PAIRED:
            if phone_name is None:
                raise ValueError("DEVICE_PAIRED needs the phone_name of the new device")
            return _information(
                "Nouvel appareil dans le nid", f"{phone_name} peut maintenant utiliser le babyphone", "/"
            )
        case NotificationKind.ADMIN_RECOVERED:
            if phone_name is None:
                raise ValueError("ADMIN_RECOVERED needs the phone_name of the new device")
            return _information("Le super admin a appairé un nouvel appareil", phone_name, "/")
        case NotificationKind.DEVICE_REMOVED:
            return _information("Cet appareil a été retiré du nid", "Il ne reçoit plus les alertes du babyphone", "/")
        case NotificationKind.NEST_ERASED:
            return _information(
                "Le nid a été effacé", "Pour utiliser le babyphone, appaire de nouveau cet appareil", "/"
            )
        case NotificationKind.DEVICE_ABSENT:
            if phone_name is None:
                raise ValueError("DEVICE_ABSENT needs the phone_name of the absent device")
            if days is None:
                raise ValueError("DEVICE_ABSENT needs the days since the device was seen")
            return _information(
                f"{phone_name} ne donne plus signe de vie",
                f"Marmotte n'y a pas été ouverte depuis {days} jours. Ouvre-la pour vérifier ses alertes.",
                "/",
            )
        case _:
            assert_never(kind)


def _alerts_down(time: str, time_known: bool) -> str:
    """The text of a failure that stops the alerts."""
    return f"Les alertes ne fonctionnent plus depuis {time}" if time_known else "Les alertes ne fonctionnent plus"


def _sending_failed(body: str) -> NotificationContent:
    """Return the content of the message about the sending of the notifications that is down."""
    return _information("Envoi des notifications en panne", body, "/", urgency=Urgency.HIGH)


def _alert(title: str, body: str) -> NotificationContent:
    """Return the content of an alert: urgent, short-lived, opens the live view."""
    return NotificationContent(title=title, body=body, navigate_path="/live", urgency=Urgency.HIGH, ttl_s=ALERT_TTL_S)


def _information(
    title: str, body: str, navigate_path: str, urgency: Urgency = Urgency.NORMAL, ttl_s: int = INFO_TTL_S
) -> NotificationContent:
    """Return the content of an information message: normal urgency unless told otherwise, kept one day unless told."""
    return NotificationContent(title=title, body=body, navigate_path=navigate_path, urgency=urgency, ttl_s=ttl_s)
