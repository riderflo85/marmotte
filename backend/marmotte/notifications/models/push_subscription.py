from django.db import models

from marmotte.phones.models import Phone


class PushSubscription(models.Model):
    """The Web Push subscription of a phone: where and how to send it a notification."""

    phone = models.OneToOneField(
        Phone,
        on_delete=models.CASCADE,
        related_name="push_subscription",
        help_text="The subscribed phone: one phone, one installed app, one subscription.",
    )
    # Set by Django for each ForeignKey; declared here for pyright (django-stubs needs a mypy plugin for it).
    phone_id: int
    endpoint = models.URLField(
        max_length=2048,
        unique=True,
        help_text="Address of the push service (Apple or Google) that forwards the notifications to the phone.",
    )
    p256dh = models.CharField(
        max_length=128, help_text="Public key of the browser, which encrypts the content of the notifications."
    )
    auth = models.CharField(
        max_length=64, help_text="Authentication secret of the browser, used with p256dh to encrypt the content."
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the phone subscribed.")
    updated_at = models.DateTimeField(auto_now=True, help_text="When the subscription last changed.")
    invalid_at = models.DateTimeField(
        null=True, blank=True, help_text="When the push service refused the subscription; empty while it is valid."
    )
    invalid_reason = models.CharField(
        max_length=200, blank=True, help_text="Why the subscription became invalid (HTTP code and message received)."
    )

    def __str__(self) -> str:
        # Never the endpoint: it identifies the device and would end up in the logs.
        return f"subscription {self.pk} (phone {self.phone_id})"

    @property
    def is_valid(self) -> bool:
        """Whether notifications can still be sent to this subscription."""
        return self.invalid_at is None
