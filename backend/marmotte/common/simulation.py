"""State simulated on the PC, kept in a file of the run folder so that every process sees the same."""

import json
import math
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

CABLE_STATES = ("online", "offline", "unplugged")
"""The states of the simulated cable: with internet, without it, not plugged in."""


@dataclass(frozen=True)
class SimulationState:
    """The simulated boot, camera, network, certificate, reset button, clock and climate."""

    boot_id: str
    """Identifier of the simulated boot."""
    boot_monotonic_s: float
    """Instant of the simulated boot on the monotonic clock of the PC (``time.monotonic()``)."""
    camera: ComponentStatus
    """State of the simulated camera."""
    certificate_days: int | None = None
    """Days left of the simulated certificate; ``None`` when none is simulated (also in a file written before it)."""
    reset_button_until_s: float | None = None
    """Instant of the monotonic clock until which the simulated reset button is held; ``None`` if never pressed."""
    cable: str = "online"
    """State of the simulated cable, one of ``CABLE_STATES``."""
    home_wifi: bool = True
    """Whether the simulated home network is around."""
    setup_phones: int = 0
    """Phones that join the simulated setup Wi-Fi once it is open."""
    saved_wifi: tuple[str, ...] = ("Maison",)
    """Names of the networks the simulated Pi knows. Never their passwords."""
    clock_synced: bool = True
    """Whether the simulated clock of the day was set since the boot."""
    room_temperature_c: float | None = 19.4
    """Temperature of the simulated room in °C; ``None`` without a sensor."""
    room_humidity: float | None = 48.0
    """Humidity of the simulated room in %; ``None`` without a sensor."""
    board_temperature_c: float = 52.0
    """Temperature of the simulated chip of the Pi in °C."""
    wifi_internet: bool = True
    """Whether the simulated Wi-Fi networks that have internet still give it; the cable has its own state."""


def _new_boot_id() -> str:
    """A random identifier of 32 characters."""
    return uuid.uuid4().hex


def _number[T](value: object, default: T) -> float | T:
    """``value`` as a float if it is a finite number, ``default`` otherwise."""
    if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return default


def _room_value(data: dict[str, object], key: str, default: float | None) -> float | None:
    """A value of the simulated room: ``null`` is a room without a sensor, a missing or wrong value is ``default``."""
    return None if key in data and data[key] is None else _number(data.get(key), default)


def _parse(text: str) -> SimulationState:
    """Read a state from the JSON of the file; raise ``ValueError``, ``KeyError``, ``TypeError`` or
    ``OverflowError`` if it is wrong.
    """
    data = json.loads(text)
    boot_id = data["boot_id"]
    if not isinstance(boot_id, str):
        raise ValueError("boot_id must be a string")
    certificate_days = data.get("certificate_days")
    button_until_s = data.get("reset_button_until_s")
    # As for the button: a wrong value of the network is its default, not a reason to start the boot again.
    cable = data.get("cable")
    home_wifi = data.get("home_wifi")
    setup_phones = data.get("setup_phones")
    saved_wifi = data.get("saved_wifi")
    clock_synced = data.get("clock_synced")
    wifi_internet = data.get("wifi_internet")
    defaults = SimulationState(boot_id=boot_id, boot_monotonic_s=0.0, camera=ComponentStatus.OK)
    return SimulationState(
        boot_id=boot_id,
        boot_monotonic_s=float(data["boot_monotonic_s"]),
        camera=ComponentStatus(data["camera"]),
        certificate_days=None if certificate_days is None else int(certificate_days),
        # A wrong value is a button nobody presses, not a reason to start the simulated boot again.
        reset_button_until_s=float(button_until_s) if isinstance(button_until_s, int | float) else None,
        cable=cable if cable in CABLE_STATES else defaults.cable,
        home_wifi=home_wifi if isinstance(home_wifi, bool) else defaults.home_wifi,
        setup_phones=setup_phones if isinstance(setup_phones, int) else defaults.setup_phones,
        saved_wifi=(
            tuple(saved_wifi)
            if isinstance(saved_wifi, list) and all(isinstance(name, str) for name in saved_wifi)
            else defaults.saved_wifi
        ),
        clock_synced=clock_synced if isinstance(clock_synced, bool) else defaults.clock_synced,
        room_temperature_c=_room_value(data, "room_temperature_c", defaults.room_temperature_c),
        room_humidity=_room_value(data, "room_humidity", defaults.room_humidity),
        board_temperature_c=_number(data.get("board_temperature_c"), defaults.board_temperature_c),
        wifi_internet=wifi_internet if isinstance(wifi_internet, bool) else defaults.wifi_internet,
    )


def write_simulation(run_dir: Path, state: SimulationState) -> None:
    """Write ``state`` to the simulation file of ``run_dir``."""
    write_json_atomic(run_dir / SIMULATION_FILE_NAME, asdict(state))


def read_simulation(run_dir: Path) -> SimulationState:
    """Read the simulation file of ``run_dir``.

    A missing or unreadable file is replaced by a new one: a boot that starts now, camera ``ok``, cable online,
    the home Wi-Fi around and saved.
    """
    try:
        return _parse((run_dir / SIMULATION_FILE_NAME).read_text(encoding="utf-8"))
    except OSError, ValueError, KeyError, TypeError, OverflowError:
        state = SimulationState(
            boot_id=_new_boot_id(),
            boot_monotonic_s=time.monotonic(),
            camera=ComponentStatus.OK,
        )
        write_simulation(run_dir, state)
        return state


def new_boot(state: SimulationState) -> SimulationState:
    """Return ``state`` after a reboot: another identifier, a boot that starts now; the rest unchanged."""
    return replace(state, boot_id=_new_boot_id(), boot_monotonic_s=time.monotonic())
