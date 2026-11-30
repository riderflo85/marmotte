from datetime import UTC
from datetime import datetime

import pytest

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import SoundClass
from marmotte.notifications.models import Urgency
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
                    "Ouvre Marmotte sur ce téléphone pour les réactiver",
                    "/",
                    Urgency.NORMAL,
                    86400,
                ),
            ),
            (
                NotificationKind.TEST,
                None,
                NotificationContent("Notification de test", "Envoyée à 14:32", "/push-test/", Urgency.NORMAL, 86400),
            ),
        ],
    )
    def test_texts_of_every_kind(
        self, kind: NotificationKind, phone_name: str | None, expected: NotificationContent
    ) -> None:
        """Each kind has its French texts, its path, its urgency and its time to live."""
        # GIVEN / WHEN
        content = notification_content(kind, EVENT_AT, phone_name=phone_name)
        # THEN
        assert content == expected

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
