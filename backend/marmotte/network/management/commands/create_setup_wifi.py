"""Create the setup Wi-Fi of the babyphone and show its password once (until lot 11 writes it with the SD card)."""

import asyncio
import json
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from marmotte.nest.utils.codes import make_code
from marmotte.network.constants import SETUP_PASSWORD_LENGTH
from marmotte.network.constants import SETUP_SSID
from marmotte.network.utils.command import run_command
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.nmcli import NmcliControl
from marmotte.network.utils.setup_auth import SETUP_ORIGIN


class Command(BaseCommand):
    help = "Create the setup Wi-Fi, and show its password once."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--replace", action="store_true", help="replace the existing setup Wi-Fi")
        parser.add_argument("--json", action="store_true", help="write the name and the password as JSON only")

    def handle(self, *args: object, **options: object) -> None:
        password = make_code(SETUP_PASSWORD_LENGTH)
        settings.RUN_DIR.mkdir(parents=True, exist_ok=True)
        # A folder of its own: the web service runs meanwhile, with its history folder in ``RUN_DIR``.
        with TemporaryDirectory(dir=settings.RUN_DIR, prefix="setup-wifi-") as run_dir:
            control = NmcliControl(run_command, Path(run_dir))
            try:
                asyncio.run(control.create_setup(password, replace=bool(options["replace"])))
            except FileExistsError as error:
                raise CommandError("There is already a setup Wi-Fi: use --replace to make a new one.") from error
            except NetworkUnavailable as error:
                raise CommandError(f"NetworkManager did not make the setup Wi-Fi: {error}.") from error
        if options["json"]:
            self.stdout.write(json.dumps({"ssid": SETUP_SSID, "password": password}))
        else:
            self.stdout.write("Setup Wi-Fi, its password shown only now, to write down:")
            self.stdout.write(f"Network: {SETUP_SSID}\nPassword: {password}\nPage: {SETUP_ORIGIN}")
