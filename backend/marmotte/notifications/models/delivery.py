from uuid import UUID

from django.db import models

from .notification import Notification
from .push_subscription import PushSubscription


class DeliveryStatus(models.TextChoices):
    """Where a delivery stands in the send queue."""

    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    GONE = "gone"
    FAILED = "failed"
    EXPIRED = "expired"


UNFINISHED_STATUSES = (DeliveryStatus.PENDING, DeliveryStatus.SENDING)
"""Statuses of a delivery that is not over; the others (sent, gone, failed, expired) are final."""


class Claimant(models.TextChoices):
    """Program that sends a delivery: the notifications service, the safety net of the detection, or the web."""

    SERVICE = "service"
    DETECTION = "detection"
    WEB = "web"


class Delivery(models.Model):
    """The sending of one notification to one subscription: an entry of the send queue."""

    notification = models.ForeignKey(
        Notification, on_delete=models.CASCADE, related_name="deliveries", help_text="The notification to send."
    )
    subscription = models.ForeignKey(
        PushSubscription,
        on_delete=models.CASCADE,
        related_name="deliveries",
        help_text="The subscription it is sent to, frozen when the notification was queued.",
    )
    # Set by Django for each ForeignKey; declared here for pyright (django-stubs needs a mypy plugin for it).
    notification_id: UUID
    subscription_id: int
    status = models.CharField(
        max_length=10,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
        help_text="Where the delivery stands in the queue.",
    )
    claimed_by = models.CharField(
        max_length=10,
        choices=Claimant.choices,
        blank=True,
        help_text="Program that reserved the delivery to send it; empty otherwise.",
    )
    claimed_at = models.DateTimeField(
        null=True,
        help_text="When the delivery was reserved; another program may take it over once the reservation is too old.",
    )
    attempts = models.PositiveSmallIntegerField(default=0, help_text="Number of sending attempts.")
    next_attempt_at = models.DateTimeField(help_text="When the delivery may be attempted, at the earliest.")
    last_http_status = models.PositiveSmallIntegerField(
        null=True, help_text="HTTP code of the last answer from the push service; empty without an answer."
    )
    last_error = models.CharField(
        max_length=300, blank=True, help_text="Error of the last attempt; empty if there was none."
    )
    sent_at = models.DateTimeField(null=True, help_text="When the push service accepted the notification.")
    sent_by = models.CharField(
        max_length=10,
        choices=Claimant.choices,
        blank=True,
        help_text="Program that sent the notification successfully.",
    )

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["notification", "subscription"], name="delivery_unique_per_subscription"),
        )
        indexes = (
            # The senders look for the due deliveries of a given status.
            models.Index(fields=["status", "next_attempt_at"], name="delivery_status_due_idx"),
        )

    def __str__(self) -> str:
        return f"{self.notification_id} → {self.subscription_id}"
