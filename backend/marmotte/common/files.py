"""Writing of the small files that other processes read."""

import json
import os
import threading
from collections.abc import Mapping
from pathlib import Path


def write_json_atomic(path: Path, data: Mapping[str, object]) -> None:
    """Write ``data`` as JSON to ``path`` so that a reader never sees a half-written file.

    The parent folder is created if needed. The data goes to a temporary file in the same folder, then replaces
    ``path`` in one step, and is removed if the write fails. The temporary file carries the process id and the thread
    id: two writers, of two processes or of two threads of one process, never mix their bytes nor take each other's
    file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(json.dumps(data), encoding="utf-8")
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
