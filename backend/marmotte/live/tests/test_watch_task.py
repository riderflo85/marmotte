import asyncio
import logging
import time
from pathlib import Path

import pytest

from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.watch_task import run_camera_watcher
from marmotte.status.utils.loop_task import LoopLock

WAIT_TIMEOUT_S = 15.0
"""Longest wait for the task to end, in seconds: a failing test does not hang."""
EVERY_S = 0.001
"""Pause between two rounds in the tests: short, so that a test does not wait."""


async def _setting_off() -> bool:
    """The setting of the parents, which no test of the task looks at: the camera is permanent."""
    return False


class CountingWatcher(CameraWatcher):
    """A watcher that counts its rounds and its oblivions instead of asking go2rtc, and stops the task after some."""

    def __init__(self, stop: asyncio.Event, *, stop_after: int, failures: int = 0) -> None:
        super().__init__(FakeGo2rtc(), _setting_off)
        self.ticks = 0
        """Rounds started, the failed ones included."""
        self.forgets = 0
        """Calls to ``forget``."""
        self.ticked = asyncio.Event()
        """Set by the first round."""
        self._stop = stop
        self._stop_after = stop_after
        self._failures = failures

    async def tick(self) -> None:
        self.ticks += 1
        self.ticked.set()
        self._stop_when_enough()
        if self.ticks <= self._failures:
            raise RuntimeError("database is locked")

    def forget(self) -> None:
        self.forgets += 1
        self._stop_when_enough()

    def _stop_when_enough(self) -> None:
        if self.ticks + self.forgets >= self._stop_after:
            self._stop.set()


class TestRunCameraWatcher:
    def test_ticks_only_while_the_lock_is_held(self, tmp_path: Path) -> None:
        """The watcher asks go2rtc only in the process that runs the loop; elsewhere it forgets what it knew."""
        # GIVEN
        path = tmp_path / "web.lock"
        holder = LoopLock(path)
        assert holder.acquire() is True
        stop = asyncio.Event()
        watcher = CountingWatcher(stop, stop_after=3)

        # WHEN
        asyncio.run(
            asyncio.wait_for(run_camera_watcher(watcher, LoopLock(path), stop, every_s=EVERY_S), WAIT_TIMEOUT_S)
        )
        # THEN
        assert watcher.ticks == 0
        assert watcher.forgets == 3
        holder.release()

    def test_ticks_when_the_lock_is_held(self, tmp_path: Path) -> None:
        """In the process that holds the lock of the loop, every round of the watcher asks go2rtc."""
        # GIVEN
        lock = LoopLock(tmp_path / "web.lock")
        assert lock.acquire() is True
        stop = asyncio.Event()
        watcher = CountingWatcher(stop, stop_after=3)

        # WHEN
        asyncio.run(asyncio.wait_for(run_camera_watcher(watcher, lock, stop, every_s=EVERY_S), WAIT_TIMEOUT_S))
        # THEN
        assert watcher.ticks == 3
        assert watcher.forgets == 0
        lock.release()

    def test_error_in_a_tick_does_not_stop_it(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """A round that fails is logged, once for the same error, and the next rounds run."""
        # GIVEN
        lock = LoopLock(tmp_path / "web.lock")
        assert lock.acquire() is True
        stop = asyncio.Event()
        watcher = CountingWatcher(stop, stop_after=4, failures=2)

        # WHEN
        with caplog.at_level(logging.ERROR):
            asyncio.run(asyncio.wait_for(run_camera_watcher(watcher, lock, stop, every_s=EVERY_S), WAIT_TIMEOUT_S))
        # THEN
        assert watcher.ticks == 4
        assert [record.message for record in caplog.records] == ["A round of the camera watcher failed"]
        lock.release()

    def test_stops_when_asked(self, tmp_path: Path) -> None:
        """A stop does not wait for the next round: the task ends at once, not after the pause."""
        # GIVEN
        lock = LoopLock(tmp_path / "web.lock")
        assert lock.acquire() is True
        stop = asyncio.Event()
        watcher = CountingWatcher(stop, stop_after=1000)

        async def scenario() -> float:
            task = asyncio.create_task(run_camera_watcher(watcher, lock, stop, every_s=60.0))
            # The watcher has made its first round and now waits for the next one.
            await asyncio.wait_for(watcher.ticked.wait(), WAIT_TIMEOUT_S)
            asked_at = time.monotonic()
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            return time.monotonic() - asked_at

        # WHEN
        stopped_in_s = asyncio.run(scenario())
        # THEN
        assert stopped_in_s < 1.0
        assert watcher.ticks == 1
        lock.release()
