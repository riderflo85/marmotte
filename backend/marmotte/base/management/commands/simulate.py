"""Change the simulated state of the babyphone on the PC: reboot, camera, network, certificate, button."""

import time
from argparse import ArgumentParser
from argparse import ArgumentTypeError
from dataclasses import replace
from typing import cast

from django.conf import settings
from django.core.management.base import BaseCommand

from marmotte.common.boot import BootReading
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation

RESET_BUTTON_HOLD_S = 12.0
"""Seconds ``reset-button`` holds the simulated button: more than the 10 readings the web service asks for."""

CHOICES = [ComponentStatus.OK.value, ComponentStatus.FAILED.value]
"""The states that a simulated camera or network can be put in."""


def _describe(days: int | None) -> str:
    """The days left of the simulated certificate, or ``none``."""
    if days is None:
        return "none"
    return f"{days} day" if days == 1 else f"{days} days"


def _certificate_days(text: str) -> int | None:
    """Read the days left of the simulated certificate: a whole number, 0 or more, or ``none`` for no certificate."""
    if text == "none":
        return None
    try:
        days = int(text)
    except ValueError:
        raise ArgumentTypeError(f"{text!r} is neither a number of days nor 'none'") from None
    if days < 0:
        raise ArgumentTypeError("the days left cannot be negative")
    return days


class Command(BaseCommand):
    help = "Change the simulated state of the babyphone (reboot, camera, network, certificate, button) or show it."

    def add_arguments(self, parser: ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="what", required=True)
        subparsers.add_parser("reboot", help="start a new simulated boot (new identifier, uptime back to zero)")
        subparsers.add_parser("show", help="show the simulated state")
        subparsers.add_parser("reset-button", help="hold the hidden button long enough to wipe the nest")
        for name in ("camera", "network"):
            subparser = subparsers.add_parser(name, help=f"set the state of the simulated {name}")
            subparser.add_argument("status", choices=CHOICES)
        certificate = subparsers.add_parser("certificate", help="set the days left of the simulated certificate")
        certificate.add_argument(
            "days", type=_certificate_days, help="days left (0: expired), or 'none' for no certificate"
        )

    def handle(self, *args: object, **options: object) -> None:
        if not settings.SIMULATION:
            self.stderr.write(
                self.style.WARNING("MARMOTTE_SIMULATION is not true: the services ignore the simulation file.")
            )
        run_dir = settings.RUN_DIR
        state = read_simulation(run_dir)
        what = str(options["what"])
        match what:
            case "reboot":
                state = new_boot(state)
                write_simulation(run_dir, state)
                self.stdout.write(f"Rebooted: boot {state.boot_id}")
            case "camera" | "network":
                status = ComponentStatus(str(options["status"]))
                write_simulation(run_dir, replace(state, **{what: status}))
                self.stdout.write(f"{what}: {status.value}")
            case "certificate":
                days = cast("int | None", options["days"])  # already read by _certificate_days
                write_simulation(run_dir, replace(state, certificate_days=days))
                self.stdout.write(f"certificate: {_describe(days)}")
            case "reset-button":
                write_simulation(run_dir, replace(state, reset_button_until_s=time.monotonic() + RESET_BUTTON_HOLD_S))
                self.stdout.write(f"reset button: held for {RESET_BUTTON_HOLD_S:.0f} s")
            case "show":
                self._show(state, SimulatedBootClock(run_dir).read())

    def _show(self, state: SimulationState, reading: BootReading) -> None:
        """Write the simulated state, one line per value."""
        self.stdout.write(f"boot: {reading.boot_id}")
        self.stdout.write(f"uptime: {reading.uptime_s:.0f} s")
        self.stdout.write(f"camera: {state.camera.value}")
        self.stdout.write(f"network: {state.network.value}")
        self.stdout.write(f"certificate: {_describe(state.certificate_days)}")
