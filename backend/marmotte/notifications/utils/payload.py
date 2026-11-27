"""Web Push message of a notification, in the declarative format (D98): the iPhone shows it as is, without the app."""

import json
from uuid import UUID

from marmotte.notifications.models import Notification
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.texts import NotificationContent

DECLARATIVE_WEB_PUSH = 8030
"""Value of the ``web_push`` key that marks a declarative message (the number of RFC 8030, Web Push)."""
LANGUAGE = "fr-FR"
"""Language of the texts, given to the phone with each notification."""


def content_of(notification: Notification) -> NotificationContent:
    """Return the content stored with ``notification``: its texts were written when it was queued, never again."""
    return NotificationContent(
        title=notification.title,
        body=notification.body,
        navigate_path=notification.navigate_path,
        urgency=Urgency(notification.urgency),
        ttl_s=notification.ttl_s,
    )


def build_message(notification_id: UUID, content: NotificationContent, app_url: str) -> PushMessage:
    """Return the Web Push message of a notification.

    ``app_url`` is the address of the app, without a final ``/``: touching the notification opens
    ``app_url + navigate_path``. The identifier, in 32 hexadecimal characters, is the ``Topic`` and the ``tag``: a copy
    still waiting at the push service, or already shown on the phone, is replaced instead of doubled.
    """
    topic = notification_id.hex
    notification = {
        "title": content.title,
        "body": content.body,
        "lang": LANGUAGE,
        "navigate": app_url + content.navigate_path,
        "tag": topic,
    }
    payload = json.dumps({"web_push": DECLARATIVE_WEB_PUSH, "notification": notification}, ensure_ascii=False)
    return PushMessage(payload=payload, urgency=content.urgency, ttl_s=content.ttl_s, topic=topic)
