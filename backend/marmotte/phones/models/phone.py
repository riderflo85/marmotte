from django.db import models
from django.utils import timezone


class ActivePhoneManager(models.Manager["Phone"]):
    """The devices that have not been removed from the nest."""

    def get_queryset(self) -> models.QuerySet[Phone]:
        return super().get_queryset().filter(revoked_at__isnull=True)


class Phone(models.Model):
    """A device of a person of the nest (a phone, a tablet, a computer), which may receive the notifications."""

    name = models.CharField(max_length=40, help_text='Short name shown to the parents ("iPhone").')
    person = models.ForeignKey(
        "nest.Person",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="phones",
        help_text="Whose device it is; empty once that person has left the nest.",
    )
    # Set by Django for the ForeignKey; declared here for pyright (django-stubs needs a mypy plugin for it).
    person_id: int | None
    receives_alerts = models.BooleanField(
        default=False,
        help_text="Whether the phone is a recipient of the alerts, and of the information messages that follow them.",
    )
    key_hash = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        help_text="SHA-256 of the device key, which is never stored; empty once the device is removed.",
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the phone was added.")
    last_seen_at = models.DateTimeField(
        default=timezone.now, help_text="Last time the app was opened on the device, within an hour."
    )
    absence_notified_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the others were told it gives no sign of life; empty once it is back.",
    )
    revoked_at = models.DateTimeField(
        null=True, blank=True, help_text="When the device was removed from the nest; empty while it belongs to it."
    )

    # ``objects`` first, so it is the default: forgetting about removed devices hides them, never the reverse. A forward
    # relation (``delivery.subscription.phone``) and a cascade still reach a removed device, through a plain manager; a
    # reverse relation (``person.phones``) hides it, like ``objects``.
    objects = ActivePhoneManager()
    all_objects: models.Manager[Phone] = models.Manager()

    def __str__(self) -> str:
        return self.name
