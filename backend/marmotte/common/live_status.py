"""Live status of the detection: a small file in the run folder, rewritten at every hop and read by the web service.

The file is in memory (the run folder is), so that writing it at every hop costs nothing and wears no card. Its age is
measured on the boot clock, never with the time of day: a status of another boot, or more than three seconds old,
means that the detection is not running.
"""

import json
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path

from marmotte.common.boot import BootReading
from marmotte.common.files import write_json_atomic

LIVE_STATUS_FILE_NAME = "detection.json"
"""Name of the live status file, in the run folder."""
LIVE_STATUS_MAX_AGE_S = 3.0
"""Seconds after which a live status no longer proves that the detection is running."""
MIC_SIGNAL_DB = -100.0
"""Level, in dBFS, below which a hop is digital silence: the detection counts it as silence (``MicHealth``), the web
service does not take it for a signal (``mic_status``). One value for both, so that they cannot drift apart."""


@dataclass(frozen=True)
class LiveStatus:
    """What the detection heard at its last hop."""

    pid: int
    """Process id of the detection that wrote the file."""
    boot_id: str
    """Identifier of the boot during which the file was written."""
    uptime_s: float
    """Seconds since the boot when the file was written (the boot clock, not the time of day)."""
    listening_s: float
    """Seconds the detection has been listening to the micro."""
    level_db: float
    """Level of the last hop, in dBFS."""
    floor_db: float
    """Noise floor, in dBFS."""
    mic_silent: bool
    """True after 10 s of digital silence: the micro is probably unplugged."""
    recent: tuple[tuple[float, float], ...]
    """``(uptime_s, level_db)`` of the hops of the last 6 seconds, oldest first."""


def _parse(text: str) -> LiveStatus:
    """Read a status from the JSON of the file.

    Raise ``ValueError``, ``KeyError``, ``TypeError``, ``OverflowError`` (an infinite process id) or ``RecursionError``
    (a file nested too deeply) if it is wrong.
    """
    data = json.loads(text)
    boot_id = data["boot_id"]
    mic_silent = data["mic_silent"]
    if not isinstance(boot_id, str):
        raise ValueError("boot_id must be a string")
    if not isinstance(mic_silent, bool):
        raise ValueError("mic_silent must be a boolean")
    return LiveStatus(
        pid=int(data["pid"]),
        boot_id=boot_id,
        uptime_s=float(data["uptime_s"]),
        listening_s=float(data["listening_s"]),
        level_db=float(data["level_db"]),
        floor_db=float(data["floor_db"]),
        mic_silent=mic_silent,
        recent=tuple((float(uptime_s), float(level_db)) for uptime_s, level_db in data["recent"]),
    )


def write_live_status(path: Path, status: LiveStatus) -> None:
    """Write ``status`` to ``path`` in one step: a reader never sees a half-written file."""
    write_json_atomic(path, asdict(status))


def read_live_status(path: Path) -> LiveStatus | None:
    """Read the status in ``path``; ``None`` if the file is missing, damaged or lacks a key. Never raises."""
    try:
        return _parse(path.read_text(encoding="utf-8"))
    except OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError:
        return None


def fresh_live_status(status: LiveStatus | None, boot: BootReading) -> LiveStatus | None:
    """Return ``status`` if it was written during this boot, at most ``LIVE_STATUS_MAX_AGE_S`` seconds ago.

    Otherwise (no status, another boot, too old) the detection is not running: ``None``.
    """
    if status is None or status.boot_id != boot.boot_id:
        return None
    if boot.uptime_s - status.uptime_s > LIVE_STATUS_MAX_AGE_S:
        return None
    return status
