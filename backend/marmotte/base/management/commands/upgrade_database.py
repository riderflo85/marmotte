"""Migrate the database of a new system image, unless a newer version of Marmotte has already migrated it."""

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from marmotte.base.utils.migrations import unknown_migrations


class Command(BaseCommand):
    help = "Apply the migrations, unless the database was migrated by a newer version (then nothing is changed)."

    def handle(self, *args: object, **options: object) -> None:
        unknown = unknown_migrations()
        if unknown:
            raise CommandError(
                f"The database was migrated by a newer version of Marmotte ({', '.join(unknown)}): nothing is changed."
            )
        call_command("migrate", interactive=False, stdout=self.stdout)
