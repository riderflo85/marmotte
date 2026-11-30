import json
from datetime import UTC
from datetime import datetime
from uuid import uuid4

import pytest
from django.conf import settings

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Notification
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.payload import content_of
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.texts import notification_content

EVENT_AT = datetime(2026, 1, 15, 13, 32, tzinfo=UTC)
"""A winter event: 14:32 in Paris."""


@pytest.mark.django_db
class TestContentOf:
    def test_rebuilds_the_content_stored_with_the_notification(self) -> None:
        """The content read back from the database is the one computed when the notification was queued."""
        # GIVEN
        queued = enqueue(NotificationKind.CRY, EVENT_AT)
        notification = Notification.objects.get(pk=queued.pk)
        # WHEN
        content = content_of(notification)
        # THEN
        assert content == notification_content(NotificationKind.CRY, EVENT_AT)
        assert type(content.urgency) is Urgency


class TestBuildMessage:
    def test_writes_the_declarative_message_of_an_alert(self) -> None:
        """An alert becomes a declarative Web Push message, urgent, kept 10 minutes, with its identifier as topic."""
        # GIVEN
        notification_id = uuid4()
        content = notification_content(NotificationKind.CRY, EVENT_AT)
        # WHEN
        message = build_message(notification_id, content, settings.APP_URL)
        # THEN
        assert json.loads(message.payload) == {
            "web_push": 8030,
            "notification": {
                "title": "Bébé pleure",
                "body": "Entendu à 14:32",
                "lang": "fr-FR",
                "navigate": "https://marmotte.example/live",
                "tag": notification_id.hex,
            },
        }
        assert "Bébé" in message.payload
        assert message.urgency == Urgency.HIGH
        assert message.ttl_s == 600
        assert message.topic == notification_id.hex
        assert len(message.topic) == 32

    def test_longest_message_fits_in_4_kb(self) -> None:
        """The longest text, a lost subscription with a 40-character name, stays under the 4 KB of Web Push."""
        # GIVEN
        content = notification_content(NotificationKind.SUBSCRIPTION_INVALID, EVENT_AT, phone_name="é" * 40)
        # WHEN
        message = build_message(uuid4(), content, settings.APP_URL)
        # THEN: the 4096 bytes of Web Push hold the encrypted body, and aes128gcm adds 103 bytes to the text
        # (86 of header, 16 of authentication tag, 1 of padding delimiter).
        assert len(message.payload.encode()) <= 4096 - 103
