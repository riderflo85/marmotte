"""Change the simulated state of the babyphone on the PC: reboot, camera, network, certificate, button, clock,
climate.
"""

import math
import time
from argparse import ArgumentParser
from argparse import ArgumentTypeError
from dataclasses import replace
from typing import cast

from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError

from marmotte.common.boot import BootReading
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import CABLE_STATES
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation

RESET_BUTTON_HOLD_S = 12.0
"""Seconds ``reset-button`` holds the simulated button: more than the 10 readings the web service asks for."""

CHOICES = [ComponentStatus.OK.value, ComponentStatus.FAILED.value]
"""The states that a simulated camera can be put in."""

ON_OFF = ["on", "off"]
"""The values of the simulated things that are there or not."""

CLOCK_STATES = ["synced", "unsynced"]
"""The states of the simulated clock of the day: set since the boot, or not yet."""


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


def _number(text: str) -> float:
    """Read a finite number."""
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        raise ArgumentTypeError(f"{text!r} is not a number")
    return value


def _number_or_none(text: str) -> float | None:
    """Read a finite number, or ``none``."""
    return None if text == "none" else _number(text)


def _describe_room(state: SimulationState) -> str:
    """The temperature and the humidity of the simulated room, or ``none``."""
    if state.room_temperature_c is None or state.room_humidity is None:
        return "none"
    return f"{state.room_temperature_c:g} °C, {state.room_humidity:g} %"


class Command(BaseCommand):
    help = (
        "Change the simulated state of the babyphone (reboot, camera, network, certificate, button, clock, climate) "
        "or show it."
    )

    def add_arguments(self, parser: ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="what", required=True)
        subparsers.add_parser("reboot", help="start a new simulated boot (new identifier, uptime back to zero)")
        subparsers.add_parser("show", help="show the simulated state")
        subparsers.add_parser("reset-button", help="hold the hidden button long enough to wipe the nest")
        camera = subparsers.add_parser("camera", help="set the state of the simulated camera")
        camera.add_argument("status", choices=CHOICES)
        cable = subparsers.add_parser("cable", help="plug the simulated cable, with or without internet, or unplug it")
        cable.add_argument("status", choices=CABLE_STATES)
        for name, text in (
            ("home-wifi", "bring the simulated home network around, or remove it"),
            ("wifi-internet", "give internet to the simulated Wi-Fi, or cut it"),
            ("setup-phone", "connect a phone to the simulated setup Wi-Fi, or disconnect it"),
        ):
            subparsers.add_parser(name, help=text).add_argument("status", choices=ON_OFF)
        clock = subparsers.add_parser("clock", help="say whether the simulated clock of the day is set")
        clock.add_argument("status", choices=CLOCK_STATES)
        certificate = subparsers.add_parser("certificate", help="set the days left of the simulated certificate")
        certificate.add_argument(
            "days", type=_certificate_days, help="days left (0: expired), or 'none' for no certificate"
        )

        climate = subparsers.add_parser("climate", help="set the temperature and humidity of the simulated room")
        climate.add_argument(
            "values", nargs="+", type=_number_or_none, help="°C and %%, or 'none' for no sensor", metavar="value"
        )
        board = subparsers.add_parser("board", help="set the temperature of the simulated chip of the Pi")
        board.add_argument("temperature", type=_number, help="°C")

    def handle(self, *args: object, **options: object) -> None:
        if not settings.SIMULATION:
            self.stderr.write(
                self.style.WARNING("MARMOTTE_SIMULATION is not true: the services ignore the simulation file.")
            )
        what = str(options["what"])
        room: list[float | None] = []
        if what == "climate":
            values = cast("list[float | None]", options["values"])  # already read by _number_or_none
            room = [None, None] if values == [None] else values
            # Checked before the file is read, which writes it when missing: a refusal writes nothing.
            if values != [None] and (len(values) != 2 or None in values):
                raise CommandError("climate takes a temperature and a humidity, or 'none'")
        run_dir = settings.RUN_DIR
        state = read_simulation(run_dir)
        match what:
            case "reboot":
                state = new_boot(state)
                write_simulation(run_dir, state)
                self.stdout.write(f"Rebooted: boot {state.boot_id}")
            case "camera":
                status = ComponentStatus(str(options["status"]))
                write_simulation(run_dir, replace(state, camera=status))
                self.stdout.write(f"camera: {status.value}")
            case "cable":
                write_simulation(run_dir, replace(state, cable=str(options["status"])))
                self.stdout.write(f"cable: {options['status']}")
            case "home-wifi":
                write_simulation(run_dir, replace(state, home_wifi=options["status"] == "on"))
                self.stdout.write(f"home wifi: {options['status']}")
            case "wifi-internet":
                write_simulation(run_dir, replace(state, wifi_internet=options["status"] == "on"))
                self.stdout.write(f"wifi internet: {options['status']}")
            case "setup-phone":
                write_simulation(run_dir, replace(state, setup_phones=int(options["status"] == "on")))
                self.stdout.write(f"setup phone: {options['status']}")
            case "clock":
                write_simulation(run_dir, replace(state, clock_synced=options["status"] == "synced"))
                self.stdout.write(f"clock: {options['status']}")
            case "certificate":
                days = cast("int | None", options["days"])  # already read by _certificate_days
                write_simulation(run_dir, replace(state, certificate_days=days))
                self.stdout.write(f"certificate: {_describe(days)}")
            case "reset-button":
                write_simulation(run_dir, replace(state, reset_button_until_s=time.monotonic() + RESET_BUTTON_HOLD_S))
                self.stdout.write(f"reset button: held for {RESET_BUTTON_HOLD_S:.0f} s")
            case "climate":
                state = replace(state, room_temperature_c=room[0], room_humidity=room[1])
                write_simulation(run_dir, state)
                self.stdout.write(f"room: {_describe_room(state)}")
            case "board":
                temperature_c = cast("float", options["temperature"])  # already read by _number
                write_simulation(run_dir, replace(state, board_temperature_c=temperature_c))
                self.stdout.write(f"board: {temperature_c:g} °C")
            case "show":
                self._show(state, SimulatedBootClock(run_dir).read())

    def _show(self, state: SimulationState, reading: BootReading) -> None:
        """Write the simulated state, one line per value."""
        self.stdout.write(f"boot: {reading.boot_id}")
        self.stdout.write(f"uptime: {reading.uptime_s:.0f} s")
        self.stdout.write(f"camera: {state.camera.value}")
        self.stdout.write(f"cable: {state.cable}")
        self.stdout.write(f"home wifi: {'on' if state.home_wifi else 'off'}")
        self.stdout.write(f"wifi internet: {'on' if state.wifi_internet else 'off'}")
        self.stdout.write(f"setup phone: {'on' if state.setup_phones else 'off'}")
        self.stdout.write(f"saved wifi: {', '.join(state.saved_wifi) or 'none'}")
        self.stdout.write(f"certificate: {_describe(state.certificate_days)}")
        self.stdout.write(f"clock: {'synced' if state.clock_synced else 'unsynced'}")
        self.stdout.write(f"room: {_describe_room(state)}")
        self.stdout.write(f"board: {state.board_temperature_c:g} °C")
