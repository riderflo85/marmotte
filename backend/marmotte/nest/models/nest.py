from typing import Self

from django.db import models

SINGLETON_PK = 1
"""Primary key of the only ``Nest`` row."""


class Nest(models.Model):
    """The single nest of the babyphone: the family whose devices may use it."""

    # A fixed default, not an auto field: a nest created after a reset takes the same key again.
    id = models.PositiveSmallIntegerField(
        primary_key=True, default=SINGLETON_PK, editable=False, help_text="Always 1: there is a single nest."
    )
    name = models.CharField(max_length=40, help_text="Name asked to a new device, to reach the right nest.")
    security_code_hash = models.CharField(
        max_length=128, help_text="Security code chosen by the super admin, hashed like a Django password."
    )
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the nest was created.")

    class Meta:
        constraints = (models.CheckConstraint(condition=models.Q(pk=SINGLETON_PK), name="nest_single_row"),)

    def __str__(self) -> str:
        return self.name

    @classmethod
    def current(cls) -> Self | None:
        """Return the nest, or ``None`` while nobody has created it."""
        return cls.objects.first()
