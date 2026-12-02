"""Change the simulated state of the babyphone on the PC: reboot, camera, network."""

from argparse import ArgumentParser
from dataclasses import replace

from django.conf import settings
from django.core.management.base import BaseCommand

from marmotte.common.boot import BootReading
from marmotte.common.boot import SimulatedBootClock
from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import new_boot
from marmotte.common.simulation import read_simulation
from marmotte.common.simulation import write_simulation

CHOICES = [ComponentStatus.OK.value, ComponentStatus.FAILED.value]
"""The states that a simulated camera or network can be put in."""


class Command(BaseCommand):
    help = "Change the simulated state of the babyphone (reboot, camera, network) or show it."

    def add_arguments(self, parser: ArgumentParser) -> None:
        subparsers = parser.add_subparsers(dest="what", required=True)
        subparsers.add_parser("reboot", help="start a new simulated boot (new identifier, uptime back to zero)")
        subparsers.add_parser("show", help="show the simulated state")
        for name in ("camera", "network"):
            subparser = subparsers.add_parser(name, help=f"set the state of the simulated {name}")
            subparser.add_argument("status", choices=CHOICES)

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
            case "show":
                self._show(state, SimulatedBootClock(run_dir).read())

    def _show(self, state: SimulationState, reading: BootReading) -> None:
        """Write the simulated state, one line per value."""
        self.stdout.write(f"boot: {reading.boot_id}")
        self.stdout.write(f"uptime: {reading.uptime_s:.0f} s")
        self.stdout.write(f"camera: {state.camera.value}")
        self.stdout.write(f"network: {state.network.value}")
