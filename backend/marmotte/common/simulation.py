"""State simulated on the PC, kept in a file of the run folder so that every process sees the same."""

import json
import time
import uuid
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path

from marmotte.common.enums import ComponentStatus
from marmotte.common.files import write_json_atomic

SIMULATION_FILE_NAME = "simulation.json"
"""Name of the simulation file, in the run folder."""


@dataclass(frozen=True)
class SimulationState:
    """The simulated boot, camera, network, certificate and reset button."""

    boot_id: str
    """Identifier of the simulated boot."""
    boot_monotonic_s: float
    """Instant of the simulated boot on the monotonic clock of the PC (``time.monotonic()``)."""
    camera: ComponentStatus
    """State of the simulated camera."""
    network: ComponentStatus
    """State of the simulated network."""
    certificate_days: int | None = None
    """Days left of the simulated certificate; ``None`` when none is simulated (also in a file written before it)."""
    reset_button_until_s: float | None = None
    """Instant of the monotonic clock until which the simulated reset button is held; ``None`` if never pressed."""


def _new_boot_id() -> str:
    """A random identifier of 32 characters."""
    return uuid.uuid4().hex


def _parse(text: str) -> SimulationState:
    """Read a state from the JSON of the file; raise ``ValueError``, ``KeyError`` or ``TypeError`` if it is wrong."""
    data = json.loads(text)
    boot_id = data["boot_id"]
    if not isinstance(boot_id, str):
        raise ValueError("boot_id must be a string")
    certificate_days = data.get("certificate_days")
    button_until_s = data.get("reset_button_until_s")
    return SimulationState(
        boot_id=boot_id,
        boot_monotonic_s=float(data["boot_monotonic_s"]),
        camera=ComponentStatus(data["camera"]),
        network=ComponentStatus(data["network"]),
        certificate_days=None if certificate_days is None else int(certificate_days),
        # A wrong value is a button nobody presses, not a reason to start the simulated boot again.
        reset_button_until_s=float(button_until_s) if isinstance(button_until_s, int | float) else None,
    )


def write_simulation(run_dir: Path, state: SimulationState) -> None:
    """Write ``state`` to the simulation file of ``run_dir``."""
    write_json_atomic(run_dir / SIMULATION_FILE_NAME, asdict(state))


def read_simulation(run_dir: Path) -> SimulationState:
    """Read the simulation file of ``run_dir``.

    A missing or unreadable file is replaced by a new one: a boot that starts now, camera and network ``ok``.
    """
    try:
        return _parse((run_dir / SIMULATION_FILE_NAME).read_text(encoding="utf-8"))
    except OSError, ValueError, KeyError, TypeError:
        state = SimulationState(
            boot_id=_new_boot_id(),
            boot_monotonic_s=time.monotonic(),
            camera=ComponentStatus.OK,
            network=ComponentStatus.OK,
        )
        write_simulation(run_dir, state)
        return state


def new_boot(state: SimulationState) -> SimulationState:
    """Return ``state`` after a reboot: another identifier, a boot that starts now; camera and network unchanged."""
    return replace(state, boot_id=_new_boot_id(), boot_monotonic_s=time.monotonic())
