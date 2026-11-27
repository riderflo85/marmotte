from uuid import uuid4

from django.db import models
from django.utils import timezone

from marmotte.common.enums import NotificationKind


class Urgency(models.TextChoices):
    """Web Push ``Urgency`` header: how quickly the push service wakes the phone up."""

    HIGH = "high"
    NORMAL = "normal"


class Notification(models.Model):
    """A notification queued for the phones, with the texts computed when it was queued."""

    id = models.UUIDField(
        primary_key=True,
        default=uuid4,
        help_text="Unique identifier, written before sending; for an alert, the identifier of the alert event (P73).",
    )
    kind = models.CharField(
        max_length=32,
        choices=[(kind.value, kind.value) for kind in NotificationKind],
        help_text="Kind of notification: an alert, or an information message.",
    )
    title = models.CharField(max_length=120, help_text='Title shown on the phone ("Bébé pleure").')
    body = models.CharField(max_length=200, help_text='Text shown under the title ("Entendu à 14:32").')
    navigate_path = models.CharField(
        max_length=100, help_text="Path of the app opened when the notification is touched (/live, /, /push-test/)."
    )
    urgency = models.CharField(
        max_length=8, choices=Urgency.choices, help_text="high for an alert, normal for an information message."
    )
    ttl_s = models.PositiveIntegerField(
        help_text="How long Apple or Google keep the notification for an unreachable phone, in seconds (never 0)."
    )
    event_at = models.DateTimeField(help_text="When the event happened (the time written in the text).")
    created_at = models.DateTimeField(
        default=timezone.now,
        help_text="When the notification was queued (given by the queue, so that deadline_at matches it).",
    )
    deadline_at = models.DateTimeField(
        help_text="created_at + ttl_s, written when queued: overdue deliveries are filtered without SQL arithmetic."
    )

    class Meta:
        constraints = (
            # Never 0 (D98): a TTL of 0 lets the push service drop the message if the phone is not reachable at once.
            models.CheckConstraint(condition=models.Q(ttl_s__gt=0), name="notification_ttl_positive"),
        )

    def __str__(self) -> str:
        return f"{self.kind} {self.id}"
