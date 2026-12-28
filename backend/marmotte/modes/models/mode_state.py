from typing import Self

from django.db import models

from marmotte.common.enums import FailureNotice
from marmotte.common.enums import Service
from marmotte.modes.utils.machine import ModeSnapshot

SINGLETON_PK = 1
"""Primary key of the only ``ModeState`` row."""


class ModeState(models.Model):
    """The single row that says what the parents launched; only the web service writes it."""

    service = models.CharField(
        max_length=10,
        choices=[(service.value, service.value) for service in Service],
        default=Service.NONE.value,
        help_text="Mode launched by the parents; none after they end it, or at the very first start.",
    )
    boot_id = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Boot whose start the web service has already done (wait, resume, notification); empty at first.",
    )
    countdown_ends_at_s = models.FloatField(
        null=True,
        blank=True,
        help_text="End of the countdown, in seconds since the start of the boot boot_id; empty outside a countdown.",
    )
    countdown_s = models.PositiveIntegerField(
        default=30,
        help_text="Length of the countdown of the current launch, in seconds (for the fallback of the detection).",
    )
    maintenance = models.BooleanField(
        default=False, help_text="An update is running (set and cleared by the update, lot 11)."
    )
    mic_test_failed = models.BooleanField(
        default=False,
        help_text="The last test with a noise failed: the micro stays out of order until a test succeeds.",
    )
    mic_failure_notified = models.BooleanField(
        default=False,
        help_text="'Micro en panne' already sent for the current incident (no duplicate after the web restarts).",
    )
    camera_failure_accepted = models.BooleanField(
        default=False, help_text="A parent accepted the camera failure; cleared when the camera comes back."
    )
    detection_notice = models.CharField(
        max_length=10,
        choices=[(notice.value, notice.value) for notice in FailureNotice],
        default=FailureNotice.NONE.value,
        db_default=FailureNotice.NONE.value,
        help_text="Last announcement about the detection in this boot; none when there is no incident.",
    )
    sending_notice = models.CharField(
        max_length=10,
        choices=[(notice.value, notice.value) for notice in FailureNotice],
        default=FailureNotice.NONE.value,
        db_default=FailureNotice.NONE.value,
        help_text="Last announcement about the sending of the notifications in this boot; none without incident.",
    )
    camera_notice = models.CharField(
        max_length=10,
        choices=[(notice.value, notice.value) for notice in FailureNotice],
        default=FailureNotice.NONE.value,
        db_default=FailureNotice.NONE.value,
        help_text="Last announcement about the camera in this boot; none when there is no incident.",
    )
    updated_at = models.DateTimeField(auto_now=True, help_text="When the row was last written.")

    def __str__(self) -> str:
        return f"mode state ({self.service})"

    @classmethod
    def load(cls) -> Self:
        """Return the single row; the migration creates it, ``get_or_create`` covers a test that emptied the tables."""
        return cls.objects.get_or_create(pk=SINGLETON_PK)[0]

    def snapshot(self) -> ModeSnapshot:
        """Return the fields the mode is computed from, as a plain object that can leave the database."""
        return ModeSnapshot(
            service=Service(self.service),
            boot_id=self.boot_id,
            countdown_ends_at_s=self.countdown_ends_at_s,
            countdown_s=self.countdown_s,
            maintenance=self.maintenance,
        )
