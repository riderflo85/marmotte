"""Writing of the small files that must never be seen half written."""

import json
import os
import tempfile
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


def write_private_file(path: Path, content: bytes, *, replace: bool = False) -> None:
    """Write a secret at ``path``, readable by its owner only, never half written, even after a power cut.

    Without ``replace``, an existing file is left as it is and ``FileExistsError`` is raised, even between writers that
    race. The parent folder must exist. The temporary file is always removed.
    """
    # mkstemp creates the file with mode 600, whatever the umask.
    descriptor, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            # On disk before it takes its name: after a power cut, the file is never empty.
            file.flush()
            os.fsync(file.fileno())
        if replace:
            temporary.replace(path)
        else:
            # A hard link never replaces an existing file.
            path.hardlink_to(temporary)
        # The new name on disk too: after a power cut, the file is still there under its name.
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _fsync_directory(directory: Path) -> None:
    """Write to disk the entries of ``directory`` (a new name in it is not on disk until then)."""
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
