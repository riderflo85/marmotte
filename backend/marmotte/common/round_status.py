"""Last successful round of the notifications service: a small file in the run folder, read by the web service.

The service rewrites it after each round that succeeded, and while it waits for slow sends. Its age is measured on the
boot clock, never with the time of day: a status of another boot, or more than ten seconds old, means that the
notifications are not leaving.
"""

import json
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path

from marmotte.common.boot import BootReading
from marmotte.common.files import write_json_atomic

ROUND_STATUS_FILE_NAME = "notifications.json"
"""Name of the round status file, in the run folder."""
ROUND_MAX_AGE_S = 10.0
"""Seconds after which a successful round no longer proves that the notifications service works."""


@dataclass(frozen=True)
class RoundStatus:
    """When the notifications service last succeeded."""

    boot_id: str
    """Identifier of the boot during which the file was written."""
    uptime_s: float
    """Seconds since the boot when the file was written (the boot clock, not the time of day)."""


def write_round_status(path: Path, boot: BootReading) -> None:
    """Write to ``path``, in one step, that a round succeeded at ``boot``."""
    write_json_atomic(path, asdict(RoundStatus(boot.boot_id, boot.uptime_s)))


def read_round_status(path: Path) -> RoundStatus | None:
    """Read the status in ``path``; ``None`` if the file is missing, damaged or lacks a key. Never raises."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        boot_id = data["boot_id"]
        if not isinstance(boot_id, str):
            return None
        return RoundStatus(boot_id=boot_id, uptime_s=float(data["uptime_s"]))
    except OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError:
        return None


def is_round_recent(status: RoundStatus | None, boot: BootReading) -> bool:
    """Say whether ``status`` was written during this boot, at most ``ROUND_MAX_AGE_S`` seconds ago."""
    return status is not None and status.boot_id == boot.boot_id and boot.uptime_s - status.uptime_s <= ROUND_MAX_AGE_S
