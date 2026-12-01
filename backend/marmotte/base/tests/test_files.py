import json
import os
from pathlib import Path

import pytest

from marmotte.common.files import write_json_atomic


class TestWriteJsonAtomic:
    def test_writes_and_replaces(self, tmp_path: Path) -> None:
        """The data is written as JSON, and a second write replaces the first."""
        # GIVEN
        path = tmp_path / "state.json"
        # WHEN
        write_json_atomic(path, {"count": 1})
        write_json_atomic(path, {"count": 2, "name": "marmotte"})
        # THEN
        assert json.loads(path.read_text(encoding="utf-8")) == {"count": 2, "name": "marmotte"}

    def test_creates_parent_folder(self, tmp_path: Path) -> None:
        """A missing parent folder is created, with its own parents."""
        # GIVEN
        path = tmp_path / "run" / "marmotte" / "state.json"
        # WHEN
        write_json_atomic(path, {"ok": True})
        # THEN
        assert json.loads(path.read_text(encoding="utf-8")) == {"ok": True}

    def test_leaves_no_temporary_file(self, tmp_path: Path) -> None:
        """Only the target file remains in the folder, whatever the name of the temporary one."""
        # GIVEN
        path = tmp_path / "state.json"
        # WHEN
        write_json_atomic(path, {"ok": True})
        # THEN
        assert [entry.name for entry in tmp_path.iterdir()] == ["state.json"]

    def test_temporary_file_is_named_after_the_process(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The temporary file carries the process id, so that two writers never share it."""
        # GIVEN
        path = tmp_path / "state.json"
        seen: list[str] = []
        original_replace = Path.replace

        def spy_replace(self: Path, target: Path) -> Path:
            seen.append(self.name)
            return original_replace(self, target)

        monkeypatch.setattr(Path, "replace", spy_replace)
        # WHEN
        write_json_atomic(path, {"ok": True})
        # THEN
        assert seen == [f".state.json.{os.getpid()}.tmp"]

    def test_removes_the_temporary_file_when_the_write_fails(self, tmp_path: Path) -> None:
        """If the data cannot replace the target, the error is raised and no temporary file stays behind."""
        # GIVEN: a folder where the file should go, which a file cannot replace.
        path = tmp_path / "state.json"
        path.mkdir()
        # WHEN / THEN
        with pytest.raises(IsADirectoryError):
            write_json_atomic(path, {"ok": True})
        assert [entry.name for entry in tmp_path.iterdir()] == ["state.json"]
        assert path.is_dir()
