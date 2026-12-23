import json
import os
import stat
import threading
from pathlib import Path

import pytest

from marmotte.common.files import write_json_atomic
from marmotte.common.files import write_private_file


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

    @pytest.fixture
    def replaced_names(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """The names of the temporary files, in the order they replace their target."""
        names: list[str] = []
        original_replace = Path.replace

        def spy_replace(self: Path, target: Path) -> Path:
            names.append(self.name)
            return original_replace(self, target)

        monkeypatch.setattr(Path, "replace", spy_replace)
        return names

    def test_temporary_file_is_named_after_the_process_and_the_thread(
        self, tmp_path: Path, replaced_names: list[str]
    ) -> None:
        """The temporary file carries the process id and the thread id, so that two writers never share it."""
        # GIVEN
        path = tmp_path / "state.json"
        # WHEN
        write_json_atomic(path, {"ok": True})
        # THEN
        assert replaced_names == [f".state.json.{os.getpid()}.{threading.get_ident()}.tmp"]

    def test_two_threads_of_one_process_do_not_share_the_temporary_file(
        self, tmp_path: Path, replaced_names: list[str]
    ) -> None:
        """Two threads writing the same file use two temporary names, so one cannot replace the other's file."""
        # GIVEN
        path = tmp_path / "state.json"
        # WHEN
        thread = threading.Thread(target=write_json_atomic, args=(path, {"writer": "thread"}))
        thread.start()
        thread.join()
        write_json_atomic(path, {"writer": "main"})
        # THEN
        assert len(replaced_names) == 2
        assert replaced_names[0] != replaced_names[1]
        assert [entry.name for entry in tmp_path.iterdir()] == ["state.json"]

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


class TestWritePrivateFile:
    def test_replaces_only_when_asked_and_syncs_the_name(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """An existing file is kept unless ``replace``; a written one is on disk, content then name."""
        # GIVEN
        path = tmp_path / "secret"
        write_private_file(path, b"first")
        with pytest.raises(FileExistsError):
            write_private_file(path, b"second")
        synced: list[bool] = []
        monkeypatch.setattr(os, "fsync", lambda descriptor: synced.append(stat.S_ISDIR(os.fstat(descriptor).st_mode)))
        # WHEN
        write_private_file(path, b"second", replace=True)
        # THEN
        assert path.read_bytes() == b"second"
        assert synced == [False, True]
        assert list(tmp_path.iterdir()) == [path]
