"""The memory of the decision, kept in the run folder so that a restart of the web service does not forget the boot."""

import json
from dataclasses import asdict
from pathlib import Path

from marmotte.common.files import write_json_atomic
from marmotte.network.utils.decide import NetworkMemory

NETWORK_MEMORY_FILE_NAME = "network.json"
"""Name of the memory file, in the run folder."""


def _flag(value: object) -> bool:
    """Return ``value`` if it is a boolean, else raise ``ValueError``."""
    if not isinstance(value, bool):
        raise ValueError("not a boolean")
    return value


def _number(value: object) -> float:
    """Return ``value`` if it is a number, else raise ``ValueError``."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("not a number")
    return float(value)


def _instant(value: object) -> float | None:
    """Return ``value`` if it is a number or nothing, else raise ``ValueError``."""
    return None if value is None else _number(value)


def read_memory(run_dir: Path, boot_id: str) -> NetworkMemory:
    """Return the memory of this boot; a new one if the file is missing, damaged or of another boot. Never raises."""
    try:
        data = json.loads((run_dir / NETWORK_MEMORY_FILE_NAME).read_text(encoding="utf-8"))
        if data["boot_id"] != boot_id:
            return NetworkMemory(boot_id)
        return NetworkMemory(
            boot_id,
            connected_once=_flag(data["connected_once"]),
            cable_online_since_s=_instant(data["cable_online_since_s"]),
            cable_lost_at_s=_instant(data["cable_lost_at_s"]),
            wifi_lost_at_s=_instant(data["wifi_lost_at_s"]),
            alternating=_flag(data["alternating"]),
            phase_since_s=_number(data["phase_since_s"]),
        )
    except OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError:
        return NetworkMemory(boot_id)


def write_memory(run_dir: Path, memory: NetworkMemory) -> None:
    """Write the memory in one step."""
    write_json_atomic(run_dir / NETWORK_MEMORY_FILE_NAME, asdict(memory))
