"""Create the code of the label and show it once (until lot 11 writes it with the SD card)."""

from argparse import ArgumentParser

from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from marmotte.nest.utils.label import create_label_code


class Command(BaseCommand):
    help = "Create the code of the label, which creates the nest, and show it once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--replace", action="store_true", help="replace the existing code")

    def handle(self, *args: object, **options: object) -> None:
        try:
            code = create_label_code(replace=bool(options["replace"]))
        except FileExistsError as error:
            raise CommandError("There is already a label code: use --replace to make a new one.") from error
        self.stdout.write(f"Label code, shown only now, to write down: {code}")
