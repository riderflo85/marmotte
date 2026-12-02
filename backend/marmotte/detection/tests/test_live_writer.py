import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from marmotte.common.boot import BootReading
from marmotte.common.live_status import read_live_status
from marmotte.detection.live_writer import LiveStatusWriter
from marmotte.detection.pipeline import PipelineStats

BOOT_ID = "a" * 32


class _FakeBootClock:
    """A boot clock that moves only when the test says so."""

    def __init__(self, uptime_s: float) -> None:
        self.uptime_s = uptime_s
        self.boot_id = BOOT_ID

    def read(self) -> BootReading:
        return BootReading(self.boot_id, self.uptime_s)


def _stats(level_db: float = -50.0, floor_db: float = -60.0, mic_silent: bool = False) -> PipelineStats:
    """The state of the pipeline after a hop."""
    return PipelineStats(level_db=level_db, floor_db=floor_db, mic_silent=mic_silent, last_alert=None)


class _BrokenBootClock:
    """A boot clock that fails with an error that is not an ``OSError``."""

    def read(self) -> BootReading:
        raise ValueError("broken clock")


class TestLiveStatusWriter:
    def test_writes_level_floor_and_silence(self, tmp_path: Path) -> None:
        """A hop writes the level, the floor, the silence flag, the process and the boot of the detection."""
        # GIVEN
        path = tmp_path / "detection.json"
        clock = _FakeBootClock(812.4)
        writer = LiveStatusWriter(path, clock, pid=4242)
        # WHEN
        writer.on_hop(_stats(level_db=-61.8, floor_db=-63.0, mic_silent=True))
        # THEN
        status = read_live_status(path)
        assert status is not None
        assert (status.pid, status.boot_id, status.uptime_s) == (4242, BOOT_ID, 812.4)
        assert (status.level_db, status.floor_db, status.mic_silent) == (-61.8, -63.0, True)
        assert status.recent == ((812.4, -61.8),)

    def test_pid_defaults_to_the_current_process(self, tmp_path: Path) -> None:
        """Without a process id, the file carries the one of the writer."""
        # GIVEN
        path = tmp_path / "detection.json"
        # WHEN
        LiveStatusWriter(path, _FakeBootClock(1.0)).on_hop(_stats())
        # THEN
        status = read_live_status(path)
        assert status is not None
        assert status.pid == os.getpid()

    def test_keeps_six_seconds_of_history(self, tmp_path: Path) -> None:
        """After 14 slices 0.5 s apart, only those less than 6 s old remain, oldest first."""
        # GIVEN
        path = tmp_path / "detection.json"
        clock = _FakeBootClock(100.0)
        writer = LiveStatusWriter(path, clock)
        # WHEN: the slices are at 100.0, 100.5 … 106.5 s.
        for index in range(14):
            clock.uptime_s = 100.0 + index * 0.5
            writer.on_hop(_stats(level_db=-50.0 - index))
        # THEN: the slice at 100.5 s is exactly 6.0 s old: it is forgotten.
        status = read_live_status(path)
        assert status is not None
        assert [uptime_s for uptime_s, _ in status.recent] == [100.0 + index * 0.5 for index in range(2, 14)]
        assert status.recent[-1] == (106.5, -63.0)

    def test_listening_counts_from_first_hop(self, tmp_path: Path) -> None:
        """The listening time is the time since the first hop, not since the boot."""
        # GIVEN
        path = tmp_path / "detection.json"
        clock = _FakeBootClock(100.0)
        writer = LiveStatusWriter(path, clock)
        # WHEN
        writer.on_hop(_stats())
        first = read_live_status(path)
        clock.uptime_s = 107.5
        writer.on_hop(_stats())
        second = read_live_status(path)
        # THEN
        assert first is not None
        assert second is not None
        assert first.listening_s == 0.0
        assert second.listening_s == 7.5
        assert second.uptime_s == 107.5

    def test_starts_over_on_a_new_boot(self, tmp_path: Path) -> None:
        """On another boot id the history and the listening time start again: two boots are never mixed."""
        # GIVEN
        path = tmp_path / "detection.json"
        clock = _FakeBootClock(500.0)
        writer = LiveStatusWriter(path, clock)
        for index in range(4):
            clock.uptime_s = 500.0 + index
            writer.on_hop(_stats(level_db=-50.0 - index))
        # WHEN: the Pi reboots (simulated): the uptime is smaller than before.
        clock.boot_id = "b" * 32
        clock.uptime_s = 20.0
        writer.on_hop(_stats(level_db=-40.0))
        first = read_live_status(path)
        clock.uptime_s = 21.5
        writer.on_hop(_stats(level_db=-41.0))
        second = read_live_status(path)
        # THEN
        assert first is not None
        assert second is not None
        assert (first.boot_id, first.recent, first.listening_s) == ("b" * 32, ((20.0, -40.0),), 0.0)
        assert second.recent == ((20.0, -40.0), (21.5, -41.0))
        assert second.listening_s == 1.5

    def test_same_boot_keeps_the_history_and_the_listening_time(self, tmp_path: Path) -> None:
        """Hops of one boot id are never cut: the history grows and the listening time counts from the first hop."""
        # GIVEN
        path = tmp_path / "detection.json"
        clock = _FakeBootClock(100.0)
        writer = LiveStatusWriter(path, clock)
        # WHEN
        for index in range(3):
            clock.uptime_s = 100.0 + index
            writer.on_hop(_stats())
        # THEN
        status = read_live_status(path)
        assert status is not None
        assert [uptime_s for uptime_s, _ in status.recent] == [100.0, 101.0, 102.0]
        assert status.listening_s == 2.0

    @pytest.fixture
    def read_only_folder(self, tmp_path: Path) -> Iterator[Path]:
        """A folder where nothing can be written, made writable again at the end so that it can be cleaned."""
        folder = tmp_path / "run"
        folder.mkdir()
        folder.chmod(0o500)
        yield folder
        folder.chmod(0o700)

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can write in a read-only folder")
    def test_write_error_does_not_raise(self, read_only_folder: Path, caplog: pytest.LogCaptureFixture) -> None:
        """A write that fails does not stop the detection, and the error is logged once for many hops."""
        # GIVEN
        writer = LiveStatusWriter(read_only_folder / "detection.json", _FakeBootClock(100.0))
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.detection.live_writer"):
            for _ in range(5):
                writer.on_hop(_stats())
        # THEN
        assert len(caplog.records) == 1
        assert not (read_only_folder / "detection.json").exists()

    def test_any_error_does_not_raise(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """An error of any kind, not only of the disk, does not stop the detection: it is logged once for many hops."""
        # GIVEN
        writer = LiveStatusWriter(tmp_path / "detection.json", _BrokenBootClock())
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.detection.live_writer"):
            for _ in range(5):
                writer.on_hop(_stats())
        # THEN
        assert len(caplog.records) == 1
        assert "Cannot update the live status" in caplog.text
        assert not (tmp_path / "detection.json").exists()

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can write in a read-only folder")
    def test_writes_again_once_the_folder_is_back(self, read_only_folder: Path) -> None:
        """After a hop that could not be written, the next one writes the file with the history of both."""
        # GIVEN
        path = read_only_folder / "detection.json"
        clock = _FakeBootClock(100.0)
        writer = LiveStatusWriter(path, clock)
        writer.on_hop(_stats(level_db=-50.0))
        assert not path.exists()
        # WHEN: the folder is writable again at the next hop.
        read_only_folder.chmod(0o700)
        clock.uptime_s = 100.5
        writer.on_hop(_stats(level_db=-40.0))
        # THEN
        status = read_live_status(path)
        assert status is not None
        assert status.recent == ((100.0, -50.0), (100.5, -40.0))
        assert status.listening_s == 0.5
