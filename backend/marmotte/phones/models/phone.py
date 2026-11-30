from django.db import models


class Phone(models.Model):
    """A parent's phone, which receives the notifications of the babyphone."""

    name = models.CharField(max_length=40, help_text='Short name shown to the parents ("iPhone").')
    receives_alerts = models.BooleanField(
        default=True,
        help_text="Whether the phone is a recipient of the alerts, and of the information messages that follow them.",
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the phone was added.")

    def __str__(self) -> str:
        return self.name
