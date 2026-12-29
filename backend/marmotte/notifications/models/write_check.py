from datetime import datetime

from django.db import models

SINGLETON_PK = 1
"""Primary key of the only ``WriteCheck`` row."""


class WriteCheck(models.Model):
    """The single row the notifications service rewrites to prove that the database still takes writes.

    A round with nothing to send writes nothing else: on a card turned read-only it would look successful.
    """

    written_at = models.DateTimeField(help_text="When the notifications service last wrote this row.")

    def __str__(self) -> str:
        return f"write check ({self.written_at:%Y-%m-%d %H:%M:%S})"

    @classmethod
    def touch(cls, now: datetime) -> None:
        """Rewrite the row, created at the first call; a database that refuses writes raises ``DatabaseError``."""
        cls.objects.update_or_create(pk=SINGLETON_PK, defaults={"written_at": now})
