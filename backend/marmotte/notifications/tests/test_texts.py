import re
from dataclasses import replace
from datetime import UTC
from datetime import datetime

import pytest

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import SoundClass
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.texts import INFO_TTL_S
from marmotte.notifications.utils.texts import NotificationContent
from marmotte.notifications.utils.texts import notification_content

EVENT_AT = datetime(2026, 1, 15, 13, 32, tzinfo=UTC)
"""A winter event: 14:32 in Paris."""


class TestNotificationContent:
    @pytest.mark.parametrize(
        ("kind", "phone_name", "expected"),
        [
            (
                NotificationKind.CRY,
                None,
                NotificationContent("Bébé pleure", "Entendu à 14:32", "/live", Urgency.HIGH, 600),
            ),
            (
                NotificationKind.WHIMPER,
                None,
                NotificationContent("Bébé gémit", "Entendu à 14:32", "/live", Urgency.HIGH, 600),
            ),
            (
                NotificationKind.BABBLE,
                None,
                NotificationContent("Bébé babille", "Entendu à 14:32", "/live", Urgency.HIGH, 600),
            ),
            (
                NotificationKind.LAUGH,
                None,
                NotificationContent("Bébé rit", "Entendu à 14:32", "/live", Urgency.HIGH, 600),
            ),
            (
                NotificationKind.SCREAM,
                None,
                NotificationContent("Bébé crie", "Entendu à 14:32", "/live", Urgency.HIGH, 600),
            ),
            (
                NotificationKind.RECIPIENT_REMOVED,
                None,
                NotificationContent(
                    "Alertes coupées", "Tu ne reçois plus les alertes du babyphone", "/", Urgency.NORMAL, 86400
                ),
            ),
            (
                NotificationKind.SUBSCRIPTION_INVALID,
                "iPhone",
                NotificationContent(
                    "iPhone ne reçoit plus les alertes",
                    "Ouvre Marmotte sur cet appareil pour activer les notifications",
                    "/",
                    Urgency.NORMAL,
                    86400,
                ),
            ),
            (
                NotificationKind.TEST,
                None,
                NotificationContent("Notification de test", "Envoyée à 14:32", "/", Urgency.NORMAL, 86400),
            ),
        ],
    )
    def test_texts_of_every_kind(
        self, kind: NotificationKind, phone_name: str | None, expected: NotificationContent
    ) -> None:
        """Each alert and each lot 3 message has its French texts, its path, its urgency and its time to live."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT, phone_name=phone_name)
        # THEN
        assert content == expected

    @pytest.mark.parametrize(
        ("kind", "title", "body", "urgency"),
        [
            (NotificationKind.SIESTE_STARTED, "Sieste lancée", "Alertes actives à 14:32", Urgency.NORMAL),
            (
                NotificationKind.SILENT_STARTED,
                "Surveillance silencieuse",
                "Alertes coupées depuis 14:32",
                Urgency.NORMAL,
            ),
            (NotificationKind.SIESTE_ENDED, "Sieste terminée", "Plus d'alertes depuis 14:32", Urgency.NORMAL),
            (NotificationKind.SILENT_ENDED, "Surveillance terminée", "Terminée à 14:32", Urgency.NORMAL),
            (
                NotificationKind.SIESTE_RESUMED,
                "Babyphone redémarré",
                "Sieste reprise, alertes actives à 14:32",
                Urgency.NORMAL,
            ),
            (
                NotificationKind.SILENT_RESUMED,
                "Babyphone démarré en Surveillance",
                "Les alertes restent coupées",
                Urgency.NORMAL,
            ),
            (
                NotificationKind.MIC_FAILED,
                "Micro en panne",
                "Les alertes ne fonctionnent plus depuis 14:32",
                Urgency.HIGH,
            ),
            (NotificationKind.MIC_RESTORED, "Micro rétabli", "Les alertes fonctionnent à nouveau", Urgency.NORMAL),
            (NotificationKind.MIC_RESTORED_SILENT, "Micro rétabli", "Tu peux relancer la sieste", Urgency.NORMAL),
            (
                NotificationKind.RECIPIENT_ADDED,
                "Alertes activées",
                "Tu reçois les alertes du babyphone",
                Urgency.NORMAL,
            ),
        ],
    )
    def test_lot_4_texts(self, kind: NotificationKind, title: str, body: str, urgency: Urgency) -> None:
        """The messages of the modes and of the micro have their French texts, opening the home page, kept one day."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT)
        # THEN
        assert content.title == title
        assert content.body == body
        assert content.navigate_path == "/"
        assert content.ttl_s == INFO_TTL_S
        assert content.urgency == urgency

    @pytest.mark.parametrize(
        ("kind", "title", "body", "urgency", "ttl_s"),
        [
            (
                NotificationKind.CERTIFICATE_LATE,
                "Certificat bientôt expiré",
                "Laisse le babyphone branché sur un réseau qui a internet",
                Urgency.NORMAL,
                INFO_TTL_S,
            ),
            (
                NotificationKind.CERTIFICATE_EXPIRED,
                "Le certificat du babyphone a expiré",
                "L'app ne peut plus s'y connecter",
                Urgency.HIGH,
                INFO_TTL_S,
            ),
            (
                NotificationKind.NAME_NOT_UPDATED,
                "Babyphone difficile à joindre",
                "Son adresse a changé et n'a pas pu être mise à jour",
                Urgency.HIGH,
                600,
            ),
        ],
    )
    def test_lot_7_texts(self, kind: NotificationKind, title: str, body: str, urgency: Urgency, ttl_s: int) -> None:
        """The messages about the certificate and the name have their French texts, urgency and lifetime."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT)
        # THEN
        assert content == NotificationContent(title, body, "/", urgency, ttl_s)

    @pytest.mark.parametrize(
        ("kind", "title", "body"),
        [
            (
                NotificationKind.DEVICE_PAIRED,
                "Nouvel appareil dans le nid",
                "iPad peut maintenant utiliser le babyphone",
            ),
            (NotificationKind.ADMIN_RECOVERED, "Le super admin a appairé un nouvel appareil", "iPad"),
            (
                NotificationKind.DEVICE_REMOVED,
                "Cet appareil a été retiré du nid",
                "Il ne reçoit plus les alertes du babyphone",
            ),
            (
                NotificationKind.NEST_ERASED,
                "Le nid a été effacé",
                "Pour utiliser le babyphone, appaire de nouveau cet appareil",
            ),
            (
                NotificationKind.DEVICE_ABSENT,
                "iPad ne donne plus signe de vie",
                "Marmotte n'y a pas été ouverte depuis 8 jours. Ouvre-la pour vérifier ses alertes.",
            ),
        ],
    )
    def test_lot_8_texts(self, kind: NotificationKind, title: str, body: str) -> None:
        """The messages about the devices of the nest have their French texts, normal urgency, kept one day."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT, phone_name="iPad", days=8)
        # THEN
        assert content == NotificationContent(title, body, "/", Urgency.NORMAL, INFO_TTL_S)

    @pytest.mark.parametrize(
        ("kind", "phone_name", "days", "missing"),
        [
            (NotificationKind.DEVICE_PAIRED, None, None, "phone_name"),
            (NotificationKind.ADMIN_RECOVERED, None, None, "phone_name"),
            (NotificationKind.DEVICE_ABSENT, None, 8, "phone_name"),
            (NotificationKind.DEVICE_ABSENT, "iPad", None, "days"),
        ],
    )
    def test_lot_8_messages_need_their_values(
        self, kind: NotificationKind, phone_name: str | None, days: int | None, missing: str
    ) -> None:
        """A message that names a device or a number of days cannot be written without it."""
        # WHEN / THEN
        with pytest.raises(ValueError, match=missing):
            notification_content(kind, EVENT_AT, phone_name=phone_name, days=days)

    def test_test_notification_opens_the_app_home(self) -> None:
        """The test notification opens the home page of the app, where the live is."""
        # GIVEN / WHEN
        content = notification_content(NotificationKind.TEST, EVENT_AT)
        # THEN
        assert content.navigate_path == "/"

    def test_mic_failed_is_urgent(self) -> None:
        """A failed micro wakes the phone up at once: it is the only new message with a high urgency."""
        # GIVEN / WHEN
        content = notification_content(NotificationKind.MIC_FAILED, EVENT_AT)
        # THEN
        assert content.urgency == Urgency.HIGH
        assert content.ttl_s == INFO_TTL_S

    @pytest.mark.parametrize(
        ("kind", "title", "body", "urgency"),
        [
            (
                NotificationKind.DETECTION_FAILED,
                "Détection en panne",
                "Les alertes ne fonctionnent plus depuis 14:32",
                Urgency.HIGH,
            ),
            (
                NotificationKind.DETECTION_UNSTABLE,
                "Détection instable",
                "Elle s'arrête souvent : des pleurs peuvent être manqués",
                Urgency.HIGH,
            ),
            (
                NotificationKind.DETECTION_RESTORED,
                "Détection rétablie",
                "Les alertes fonctionnent à nouveau",
                Urgency.NORMAL,
            ),
            (
                NotificationKind.DETECTION_RESTORED_SILENT,
                "Détection rétablie",
                "Tu peux relancer la sieste",
                Urgency.NORMAL,
            ),
            (
                NotificationKind.SENDING_FAILED,
                "Envoi des notifications en panne",
                "Pendant une Sieste, les alertes de pleur passent par le service de secours",
                Urgency.HIGH,
            ),
            (
                NotificationKind.SENDING_FAILED_NO_ALERTS,
                "Envoi des notifications en panne",
                "Les alertes ne partent plus",
                Urgency.HIGH,
            ),
            (NotificationKind.SENDING_RESTORED, "Notifications rétablies", "Tout fonctionne à nouveau", Urgency.NORMAL),
            (
                NotificationKind.SENDING_RESTORED_ONLY,
                "Notifications rétablies",
                "Les notifications partent à nouveau",
                Urgency.NORMAL,
            ),
            (NotificationKind.CAMERA_FAILED, "Caméra en panne", "Plus d'image depuis 14:32", Urgency.NORMAL),
            (NotificationKind.CAMERA_UNSTABLE, "Caméra instable", "L'image se coupe souvent", Urgency.NORMAL),
            (NotificationKind.CAMERA_RESTORED, "Caméra rétablie", "L'image est revenue", Urgency.NORMAL),
        ],
    )
    def test_lot_10_texts(self, kind: NotificationKind, title: str, body: str, urgency: Urgency) -> None:
        """The messages about the failures have their French texts and urgency, open the home page, kept one day."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT)
        # THEN
        assert content == NotificationContent(title, body, "/", urgency, INFO_TTL_S)

    @pytest.mark.parametrize("kind", list(NotificationKind))
    def test_no_text_holds_a_time_when_it_is_not_known(self, kind: NotificationKind) -> None:
        """Whatever the kind, a babyphone that is not sure of the time writes none."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT, phone_name="iPad", days=8, time_known=False)
        # THEN
        assert content.body
        assert not re.search(r"\d\d:\d\d", f"{content.title} {content.body}")

    @pytest.mark.parametrize(
        ("kind", "body"),
        [
            *((NotificationKind(sound.value), "L'heure du babyphone n'est pas encore réglée") for sound in SoundClass),
            (NotificationKind.SIESTE_STARTED, "Alertes actives à la fin du compte à rebours"),
            (NotificationKind.SIESTE_RESUMED, "Sieste reprise, alertes actives à la fin du compte à rebours"),
            (NotificationKind.SILENT_STARTED, "Alertes coupées"),
            (NotificationKind.SIESTE_ENDED, "Plus d'alertes"),
            (NotificationKind.SILENT_ENDED, "Le babyphone n'est plus en service"),
            (NotificationKind.MIC_FAILED, "Les alertes ne fonctionnent plus"),
            (NotificationKind.DETECTION_FAILED, "Les alertes ne fonctionnent plus"),
            (NotificationKind.CAMERA_FAILED, "Plus d'image"),
            (NotificationKind.TEST, "Envoyée par le babyphone"),
        ],
    )
    def test_texts_without_time(self, kind: NotificationKind, body: str) -> None:
        """A message that held a time has its own text without it; the rest of the notification does not change."""
        # GIVEN
        timed = notification_content(kind, EVENT_AT)
        # WHEN
        content = notification_content(kind, EVENT_AT, time_known=False)
        # THEN
        assert content == replace(timed, body=body)

    def test_summer_time(self) -> None:
        """The time is written in Paris time, summer time included."""
        # GIVEN
        event_at = datetime(2026, 7, 15, 12, 32, tzinfo=UTC)
        # WHEN
        content = notification_content(NotificationKind.CRY, event_at)
        # THEN
        assert content.body == "Entendu à 14:32"

    def test_subscription_invalid_needs_a_phone_name(self) -> None:
        """The message about a dead subscription cannot be written without the phone's name."""
        # GIVEN
        kind = NotificationKind.SUBSCRIPTION_INVALID
        # WHEN / THEN
        with pytest.raises(ValueError, match="phone_name"):
            notification_content(kind, EVENT_AT)

    @pytest.mark.parametrize("sound_class", list(SoundClass))
    def test_every_sound_class_has_an_alert(self, sound_class: SoundClass) -> None:
        """Every sound the detection retains becomes an urgent alert that opens the live view."""
        # GIVEN
        kind = NotificationKind(sound_class.value)
        # WHEN
        content = notification_content(kind, EVENT_AT)
        # THEN
        assert content.urgency == Urgency.HIGH
        assert content.navigate_path == "/live"
