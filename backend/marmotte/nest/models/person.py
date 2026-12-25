from django.db import models


class Person(models.Model):
    """A member of the nest, who has one or several devices."""

    name = models.CharField(max_length=40, help_text="First name or nickname.")
    is_admin = models.BooleanField(default=False, help_text="Super admin of the nest (one person only).")

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["is_admin"], condition=models.Q(is_admin=True), name="person_single_admin"),
        )

    def __str__(self) -> str:
        return self.name
