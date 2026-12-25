from django.db import models


class Invitation(models.Model):
    """The code that lets one new device into the nest, created by a device that belongs to it."""

    code_hash = models.CharField(max_length=64, help_text="SHA-256 of the invitation code, which is never stored.")
    expires_at = models.DateTimeField(help_text="End of validity of the code.")
    inviter = models.OneToOneField(
        "phones.Phone",
        on_delete=models.CASCADE,
        related_name="invitation",
        help_text="Device that invites: one invitation at a time.",
    )
    person = models.ForeignKey(
        "nest.Person",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="invitations",
        help_text="Person of the nest who gets the new device; empty for a new person.",
    )
    person_name = models.CharField(
        max_length=40, blank=True, help_text="Name of the new person; empty when the person is already in the nest."
    )
    replaces = models.ForeignKey(
        "phones.Phone",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="replacement_invitations",
        help_text="Device of that person that the new one replaces; empty for one more device.",
    )

    class Meta:
        constraints = (
            models.CheckConstraint(
                condition=(models.Q(person__isnull=True) & ~models.Q(person_name=""))
                | (models.Q(person__isnull=False) & models.Q(person_name="")),
                name="invitation_person_or_name",
            ),
        )

    def __str__(self) -> str:
        return f"invitation {self.pk}"
