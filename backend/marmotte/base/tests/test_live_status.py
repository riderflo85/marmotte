import json
from pathlib import Path

import pytest

from marmotte.common.boot import BootReading
from marmotte.common.live_status import LiveStatus
from marmotte.common.live_status import fresh_live_status
from marmotte.common.live_status import read_live_status
from marmotte.common.live_status import write_live_status

BOOT_ID = "a" * 32


def _status(uptime_s: float = 100.0, boot_id: str = BOOT_ID) -> LiveStatus:
    """A live status written at ``uptime_s`` seconds after the boot ``boot_id``."""
    return LiveStatus(
        pid=1234,
        boot_id=boot_id,
        uptime_s=uptime_s,
        listening_s=95.5,
        level_db=-61.8,
        floor_db=-63.0,
        mic_silent=False,
        recent=((99.0, -62.1), (99.5, -61.9)),
    )


class TestLiveStatus:
    def test_round_trip(self, tmp_path: Path) -> None:
        """A status written to a file is read back identical, history included."""
        # GIVEN
        path = tmp_path / "detection.json"
        status = _status()
        # WHEN
        write_live_status(path, status)
        # THEN
        assert read_live_status(path) == status

    def test_missing_file_is_none(self, tmp_path: Path) -> None:
        """Without a file, the detection has not written anything: no status."""
        # WHEN / THEN
        assert read_live_status(tmp_path / "detection.json") is None

    def test_broken_json_is_none(self, tmp_path: Path) -> None:
        """A file that is not JSON gives no status, and no error."""
        # GIVEN
        path = tmp_path / "detection.json"
        path.write_text("{not json", encoding="utf-8")
        # WHEN / THEN
        assert read_live_status(path) is None

    def test_missing_key_is_none(self, tmp_path: Path) -> None:
        """A file that lacks a key (another version of the writer) gives no status."""
        # GIVEN
        path = tmp_path / "detection.json"
        write_live_status(path, _status())
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["level_db"]
        path.write_text(json.dumps(data), encoding="utf-8")
        # WHEN / THEN
        assert read_live_status(path) is None

    def test_deeply_nested_json_is_none(self, tmp_path: Path) -> None:
        """A file nested deeper than the parser can follow gives no status, and no ``RecursionError``."""
        # GIVEN
        path = tmp_path / "detection.json"
        path.write_text("[" * 100_000 + "]" * 100_000, encoding="utf-8")
        # WHEN / THEN
        assert read_live_status(path) is None

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            pytest.param("boot_id", 123, id="boot_id-not-a-string"),
            pytest.param("mic_silent", 1, id="mic_silent-number"),
            pytest.param("mic_silent", "yes", id="mic_silent-string"),
            pytest.param("recent", [[1.0]], id="recent-pair-too-short"),
            pytest.param("recent", [[1.0, 2.0, 3.0]], id="recent-pair-too-long"),
            pytest.param("recent", "x", id="recent-string"),
            pytest.param("recent", 5, id="recent-not-a-list"),
            pytest.param("pid", float("inf"), id="pid-infinity"),
            pytest.param("level_db", None, id="level_db-null"),
        ],
    )
    def test_wrong_type_is_none(self, tmp_path: Path, key: str, value: object) -> None:
        """A value of the wrong type (or one that cannot be a number) gives no status, and no error."""
        # GIVEN
        path = tmp_path / "detection.json"
        write_live_status(path, _status())
        data = json.loads(path.read_text(encoding="utf-8"))
        data[key] = value
        # ``Infinity`` is not JSON, but ``json`` writes and reads it: a damaged file may hold it.
        path.write_text(json.dumps(data), encoding="utf-8")
        # WHEN / THEN
        assert read_live_status(path) is None


class TestFreshLiveStatus:
    def test_fresh_requires_same_boot(self) -> None:
        """A status written during another boot says nothing about the detection of this one."""
        # GIVEN
        status = _status(uptime_s=100.0)
        # WHEN / THEN
        assert fresh_live_status(status, BootReading(BOOT_ID, 101.0)) == status
        assert fresh_live_status(status, BootReading("b" * 32, 101.0)) is None

    def test_older_than_three_seconds_is_not_fresh(self) -> None:
        """A status 3.0 s old is fresh, 3.1 s old is not: the detection stopped writing."""
        # GIVEN
        status = _status(uptime_s=100.0)
        # WHEN / THEN
        assert fresh_live_status(status, BootReading(BOOT_ID, 103.0)) == status
        assert fresh_live_status(status, BootReading(BOOT_ID, 103.1)) is None

    def test_no_status_is_not_fresh(self) -> None:
        """Without a status, there is nothing fresh."""
        # WHEN / THEN
        assert fresh_live_status(None, BootReading(BOOT_ID, 101.0)) is None
