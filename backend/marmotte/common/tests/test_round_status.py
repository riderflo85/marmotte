from pathlib import Path

import pytest

from marmotte.common.boot import BootReading
from marmotte.common.round_status import RoundStatus
from marmotte.common.round_status import is_round_recent
from marmotte.common.round_status import read_round_status
from marmotte.common.round_status import write_round_status


class TestRoundStatus:
    def test_what_is_written_is_read_back(self, tmp_path: Path) -> None:
        """The boot and the time since it are read back as written, in a folder created if needed."""
        # GIVEN
        path = tmp_path / "run" / "notifications.json"
        # WHEN
        write_round_status(path, BootReading("boot", 100.0))
        # THEN
        assert read_round_status(path) == RoundStatus("boot", 100.0)

    @pytest.mark.parametrize(
        "content",
        [
            None,
            "",
            "not json",
            "[]",
            "{}",
            '{"boot_id": 1, "uptime_s": 1}',
            '{"boot_id": "boot", "uptime_s": "x"}',
        ],
    )
    def test_a_missing_or_damaged_file_is_no_status(self, content: str | None, tmp_path: Path) -> None:
        """A reader never gets an error, whatever the file holds."""
        # GIVEN
        path = tmp_path / "notifications.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        # WHEN
        status = read_round_status(path)
        # THEN
        assert status is None


class TestIsRoundRecent:
    @pytest.mark.parametrize(("age_s", "recent"), [(10.0, True), (10.1, False)])
    def test_a_round_is_recent_for_ten_seconds(self, age_s: float, recent: bool) -> None:
        """A round of this boot counts for 10 s at most."""
        # GIVEN
        status = RoundStatus("boot", 100.0)
        # WHEN
        result = is_round_recent(status, BootReading("boot", 100.0 + age_s))
        # THEN
        assert result is recent

    def test_round_status_of_another_boot_is_old(self) -> None:
        """A status of another boot proves nothing, however close its time since the boot."""
        # GIVEN
        status = RoundStatus("before", 100.0)
        # WHEN
        result = is_round_recent(status, BootReading("now", 100.0))
        # THEN
        assert result is False

    def test_no_status_is_not_recent(self) -> None:
        """Without a file, no round is known to have succeeded."""
        # GIVEN
        boot = BootReading("boot", 100.0)
        # WHEN
        result = is_round_recent(None, boot)
        # THEN
        assert result is False
