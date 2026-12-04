import asyncio
import logging

import pytest

from marmotte.common.enums import CameraStatus
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CAMERA_GRACE_S
from marmotte.live.utils.camera_watch import CAMERA_POLL_S
from marmotte.live.utils.camera_watch import CAMERA_STALE_S
from marmotte.live.utils.camera_watch import PRELOAD_RETRY_S
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.camera_watch import read_camera_on_demand
from marmotte.live.utils.go2rtc import ABSENT_STREAM
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.preferences.models import Preferences

WATCH_LOGGER = "marmotte.live.utils.camera_watch"
"""The logger of the watcher, whose lines the tests read."""


class FakeClock:
    """A monotonic clock that tells what the test sets: no test waits."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _stream(video_bytes: int = 0, viewers: int = 0) -> StreamInfo:
    """A stream that has received ``video_bytes`` (0: its video source does not run), watched by ``viewers``."""
    return StreamInfo(exists=True, video_running=video_bytes > 0, video_bytes=video_bytes, viewers=viewers)


class Bench:
    """A watcher on a fake go2rtc, with a clock and the setting of the parents that the test sets."""

    def __init__(self, *, on_demand: bool = False) -> None:
        self.go2rtc = FakeGo2rtc(preload=not on_demand)
        self.clock = FakeClock()
        self.on_demand = on_demand
        self.watcher = CameraWatcher(self.go2rtc, self._read_on_demand, self.clock)

    async def _read_on_demand(self) -> bool:
        return self.on_demand

    def tick(self, at: float) -> CameraStatus:
        """Run a round at ``at`` seconds with go2rtc as it is, and return the state it gave."""
        self.clock.now = at
        asyncio.run(self.watcher.tick())
        return self.watcher.status()

    def round(self, at: float, *, video_bytes: int = 0, viewers: int = 0) -> CameraStatus:
        """Run a round at ``at`` seconds with the video source at ``video_bytes`` bytes, and return the state."""
        self.go2rtc.info = _stream(video_bytes, viewers)
        return self.tick(at)


class TestTiming:
    def test_values_of_the_design(self) -> None:
        """The timings are the ones of the design, which the Pi will adjust."""
        # THEN
        assert (CAMERA_POLL_S, CAMERA_STALE_S, CAMERA_GRACE_S, PRELOAD_RETRY_S) == (1.0, 5.0, 15.0, 30.0)


class TestPermanent:
    def test_unknown_before_first_tick(self) -> None:
        """Before the first round nothing is known, and asking costs no call to go2rtc."""
        # GIVEN
        bench = Bench()
        # WHEN
        status = bench.watcher.status()
        # THEN
        assert status == CameraStatus.UNKNOWN
        assert bench.go2rtc.queries == 0

    def test_ok_when_video_bytes_grow(self) -> None:
        """Bytes that grow from one round to the next are images: the camera is ok."""
        # GIVEN
        bench = Bench()
        # WHEN
        statuses = [bench.round(0, video_bytes=1000), bench.round(1, video_bytes=2000)]
        # THEN
        assert statuses == [CameraStatus.OK, CameraStatus.OK]

    def test_status_makes_no_call_to_go2rtc(self) -> None:
        """Reading the state, as often as the views want, never asks go2rtc."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        queries = bench.go2rtc.queries
        # WHEN
        for _ in range(3):
            bench.watcher.status()
        # THEN
        assert bench.go2rtc.queries == queries

    def test_failed_when_bytes_frozen_for_stale(self) -> None:
        """A counter that no longer grows is a failure once the last image is more than 5 s old."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=2000)  # the grace is over, the last image is at 20 s
        # WHEN
        before_stale = bench.round(24.9, video_bytes=2000)
        after_stale = bench.round(25.1, video_bytes=2000)
        # THEN
        assert before_stale == CameraStatus.OK
        assert after_stale == CameraStatus.FAILED

    def test_unknown_during_grace_then_failed(self) -> None:
        """With no image at all, the camera is unknown for the 15 s of the grace and failed after."""
        # GIVEN
        bench = Bench()
        # WHEN
        statuses = [bench.round(0), bench.round(14), bench.round(16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_go2rtc_arriving_during_grace_gives_ok(self) -> None:
        """go2rtc that starts after the web is not a failure: unknown, then ok as soon as images come."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.reachable = False
        # WHEN
        waiting = [bench.tick(at) for at in (0, 5, 10)]
        bench.go2rtc.reachable = True
        arrived = [bench.round(11, video_bytes=1000), bench.round(12, video_bytes=5000)]
        # THEN
        assert waiting == [CameraStatus.UNKNOWN] * 3
        assert arrived == [CameraStatus.OK, CameraStatus.OK]

    def test_unreachable_go2rtc_is_failed_after_grace(self) -> None:
        """A go2rtc that never answers is unknown during the grace and failed after: nothing arrives."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.reachable = False
        # WHEN
        statuses = [bench.tick(0), bench.tick(14), bench.tick(16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_short_outage_right_after_images_is_not_failed(self) -> None:
        """go2rtc that restarts for a few seconds keeps the camera ok: the last image is still recent."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=2000)
        bench.go2rtc.reachable = False
        # WHEN
        during = [bench.tick(22), bench.tick(25)]
        too_long = bench.tick(25.5)
        # THEN
        assert during == [CameraStatus.OK, CameraStatus.OK]
        assert too_long == CameraStatus.FAILED

    def test_absent_stream_counts_as_no_image(self) -> None:
        """A go2rtc without the stream is judged like a go2rtc that cannot be asked."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.info = ABSENT_STREAM
        # WHEN
        statuses = [bench.tick(0), bench.tick(16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_restarted_source_counts_as_growth(self) -> None:
        """A source that go2rtc restarts counts again from a lower value: that is an image, not a failure."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1_000_000)
        failed = bench.round(20, video_bytes=1_000_000)
        # WHEN
        restarted = bench.round(21, video_bytes=20_000)
        # THEN
        assert failed == CameraStatus.FAILED
        assert restarted == CameraStatus.OK

    def test_a_source_that_does_not_run_is_no_image(self) -> None:
        """A producer that is not running gives no image, whatever number of bytes is listed with it."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.info = StreamInfo(exists=True, video_running=False, video_bytes=500, viewers=0)
        bench.tick(0)
        # WHEN
        status = bench.tick(16)
        # THEN
        assert status == CameraStatus.FAILED


class TestOnDemand:
    def test_standby_without_viewer(self) -> None:
        """With the camera on demand, nobody watching and no source running, the camera sleeps."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        statuses = [bench.round(0), bench.round(60)]
        # THEN
        assert statuses == [CameraStatus.STANDBY, CameraStatus.STANDBY]

    def test_ok_with_viewer_and_images(self) -> None:
        """A parent watches and the images come: the camera is ok."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        # WHEN
        statuses = [bench.round(1, video_bytes=1000, viewers=1), bench.round(2, video_bytes=2000, viewers=1)]
        # THEN
        assert statuses == [CameraStatus.OK, CameraStatus.OK]

    def test_viewer_without_image_is_failed_and_stays_after_leaving(self) -> None:
        """A parent who waits 5 s without an image makes the camera failed, until the next image."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        waiting = [bench.round(0, viewers=1), bench.round(4.9, viewers=1)]
        stale = bench.round(5, viewers=1)
        gone = bench.round(6)
        later = bench.round(60)
        image = bench.round(61, video_bytes=3000)
        # THEN
        assert waiting == [CameraStatus.STANDBY, CameraStatus.STANDBY]
        assert (stale, gone, later) == (CameraStatus.FAILED, CameraStatus.FAILED, CameraStatus.FAILED)
        assert image == CameraStatus.OK

    def test_viewer_leaving_before_stale_proves_nothing(self) -> None:
        """A parent who leaves after 3 s without an image, and another one who comes, do not make a failure."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        first = [bench.round(0, viewers=1), bench.round(3, viewers=1)]
        gone = bench.round(4)
        # a later viewer has waited 2 s only: the 3 s of the first one are forgotten
        second = [bench.round(7, viewers=1), bench.round(9, viewers=1)]
        # THEN
        assert first == [CameraStatus.STANDBY, CameraStatus.STANDBY]
        assert gone == CameraStatus.STANDBY
        assert second == [CameraStatus.STANDBY, CameraStatus.STANDBY]

    def test_frozen_image_under_a_viewer_is_failed(self) -> None:
        """A camera that stops while a parent watches is a failure too, once its last image is 5 s old."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0, video_bytes=1000, viewers=1)
        bench.round(10, video_bytes=2000, viewers=1)
        # WHEN
        recent = bench.round(15, video_bytes=2000, viewers=1)
        stale = bench.round(15.5, video_bytes=2000, viewers=1)
        # THEN
        assert recent == CameraStatus.OK
        assert stale == CameraStatus.FAILED

    def test_source_still_running_after_the_viewer_left_is_ok_then_standby(self) -> None:
        """A source that runs a few seconds after the last parent left is ok while its images are recent."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0, video_bytes=1000, viewers=1)
        # WHEN
        lingering = bench.round(1, video_bytes=2000)
        frozen = bench.round(7, video_bytes=2000)
        # THEN
        assert lingering == CameraStatus.OK
        assert frozen == CameraStatus.STANDBY

    def test_unreachable_go2rtc_is_never_standby(self) -> None:
        """With go2rtc out of reach, the camera on demand is judged like a permanent one: nothing arrives."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.go2rtc.reachable = False
        # WHEN
        statuses = [bench.tick(0), bench.tick(14), bench.tick(16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]


class TestVideoStuck:
    def test_false_before_the_first_round(self) -> None:
        """Before the first round nothing is known, so the video is not said to be stuck."""
        # WHEN / THEN
        assert Bench().watcher.video_stuck() is False

    def test_false_while_images_arrive(self) -> None:
        """A camera that sends images has no stuck video, though its source runs."""
        # GIVEN
        bench = Bench()
        # WHEN
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        # THEN
        assert bench.watcher.status() == CameraStatus.OK
        assert bench.watcher.video_stuck() is False

    def test_false_during_the_grace_of_a_frozen_source(self) -> None:
        """A source that runs without images is not stuck while the camera is only unknown (the grace)."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        # WHEN
        status = bench.round(6, video_bytes=1000)
        # THEN
        assert status == CameraStatus.UNKNOWN
        assert bench.watcher.video_stuck() is False

    def test_true_when_a_permanent_source_runs_without_images(self) -> None:
        """A camera that failed while go2rtc still runs its source: go2rtc answers with a video that never comes."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        # WHEN
        status = bench.round(20, video_bytes=1000)
        # THEN
        assert status == CameraStatus.FAILED
        assert bench.watcher.video_stuck() is True

    def test_true_when_a_source_runs_without_images_under_a_viewer(self) -> None:
        """On demand, with a parent watching, a source whose counter froze is a stuck video too."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0, video_bytes=1000, viewers=1)
        bench.round(10, video_bytes=2000, viewers=1)
        # WHEN
        status = bench.round(15.5, video_bytes=2000, viewers=1)
        # THEN
        assert status == CameraStatus.FAILED
        assert bench.watcher.video_stuck() is True

    def test_false_again_when_images_come_back(self) -> None:
        """The images that return end the failure, and so the stuck video."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=1000)
        # WHEN
        status = bench.round(21, video_bytes=3000)
        # THEN
        assert status == CameraStatus.OK
        assert bench.watcher.video_stuck() is False

    def test_false_when_the_source_does_not_run(self) -> None:
        """On demand, a failed opening with the source down: the answer says it by itself, the watcher adds nothing."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0, viewers=1)
        # WHEN
        with_viewer = bench.round(5, viewers=1)
        stuck_with_viewer = bench.watcher.video_stuck()
        alone = bench.round(6)
        # THEN
        assert (with_viewer, alone) == (CameraStatus.FAILED, CameraStatus.FAILED)
        assert stuck_with_viewer is False
        assert bench.watcher.video_stuck() is False

    def test_false_when_go2rtc_cannot_be_asked(self) -> None:
        """When go2rtc does not answer, what the source did last is not known: the video is not said to be stuck."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=1000)
        stuck = bench.watcher.video_stuck()
        # WHEN
        bench.go2rtc.reachable = False
        status = bench.tick(21)
        # THEN
        assert stuck is True
        assert status == CameraStatus.FAILED
        assert bench.watcher.video_stuck() is False

    def test_makes_no_call_to_go2rtc(self) -> None:
        """Asking whether the video is stuck, as often as the relay wants, never asks go2rtc."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        queries = bench.go2rtc.queries
        # WHEN
        for _ in range(3):
            bench.watcher.video_stuck()
        # THEN
        assert bench.go2rtc.queries == queries


class TestPreload:
    def test_puts_preload_when_permanent_and_missing(self) -> None:
        """A permanent camera whose stream is not preloaded gets its preload put."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        # WHEN
        bench.round(0)
        # THEN
        assert bench.go2rtc.preload_calls == [True]
        assert bench.go2rtc.preload

    def test_deletes_preload_when_on_demand(self) -> None:
        """A camera on demand whose stream is preloaded gets its preload removed."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.go2rtc.preload = True
        # WHEN
        bench.round(0)
        # THEN
        assert bench.go2rtc.preload_calls == [False]
        assert not bench.go2rtc.preload

    def test_does_not_delete_a_missing_preload(self) -> None:
        """Turning off a preload that is not on is refused by go2rtc: it is not even tried."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        bench.round(0)
        bench.round(1)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_leaves_a_right_preload_alone(self) -> None:
        """A permanent camera that is preloaded needs nothing, however long it runs."""
        # GIVEN
        bench = Bench()
        # WHEN
        for at in range(5):
            bench.round(at, video_bytes=1000 + at)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_switch_to_permanent_puts_preload_and_becomes_ok(self) -> None:
        """The setting that changes is followed at the next round: the preload is put and the camera is ok."""
        # GIVEN
        bench = Bench(on_demand=True)
        standby = bench.round(0)
        bench.on_demand = False
        # WHEN
        switched = bench.round(1)
        started = bench.round(2, video_bytes=1000)
        # THEN
        assert standby == CameraStatus.STANDBY
        assert switched == CameraStatus.UNKNOWN
        assert bench.go2rtc.preload_calls == [True]
        assert started == CameraStatus.OK

    def test_switch_to_permanent_gives_the_camera_a_new_grace(self) -> None:
        """A camera that sleeps for hours is not failed the moment it is set to permanent: it needs time to start."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(3600)
        bench.on_demand = False
        # WHEN
        starting = [bench.round(3601), bench.round(3615)]
        failed = bench.round(3617)
        # THEN
        assert starting == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN]
        assert failed == CameraStatus.FAILED

    def test_rekicks_preload_after_retry_period(self) -> None:
        """A camera that stays failed gets its preload removed and put again, once per 30 s at most."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=2000)
        assert bench.round(26, video_bytes=2000) == CameraStatus.FAILED  # failed since 26 s
        # WHEN
        # the names count the seconds since the failure at 26 s: 55 s is 29 s after it, 56 s 30 s, 71 s 45 s, 86 s 60 s
        at_29 = bench.round(55, video_bytes=2000)
        calls_at_29 = list(bench.go2rtc.preload_calls)
        bench.round(56, video_bytes=2000)
        calls_at_30 = list(bench.go2rtc.preload_calls)
        bench.round(71, video_bytes=2000)
        calls_at_45 = list(bench.go2rtc.preload_calls)
        bench.round(86, video_bytes=2000)
        calls_at_60 = list(bench.go2rtc.preload_calls)
        # THEN
        assert at_29 == CameraStatus.FAILED
        assert calls_at_29 == []
        assert calls_at_30 == [False, True]
        assert calls_at_45 == [False, True]
        assert calls_at_60 == [False, True, False, True]

    def test_does_not_rekick_a_camera_that_is_not_failed(self) -> None:
        """A permanent camera that works is never restarted, however long it works."""
        # GIVEN
        bench = Bench()
        # WHEN
        for at in range(0, 200, 5):
            bench.round(at, video_bytes=1000 + at)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_no_preload_change_when_unreachable(self) -> None:
        """With go2rtc out of reach nothing is asked of it: its preload is not known."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        bench.go2rtc.reachable = False
        # WHEN
        for at in (0, 20, 100):
            bench.tick(at)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_no_preload_change_when_the_stream_is_absent(self) -> None:
        """A go2rtc without the stream has nothing to preload."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.info = ABSENT_STREAM
        bench.go2rtc.preload = False
        # WHEN
        bench.tick(0)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_preload_error_is_logged_once_and_the_round_goes_on(self, caplog: pytest.LogCaptureFixture) -> None:
        """A go2rtc that refuses the correction does not stop the state, and its error is logged once a minute."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        bench.go2rtc.preload_error = Go2rtcRefused(500, "file is read-only")
        caplog.set_level(logging.WARNING, logger=WATCH_LOGGER)
        # WHEN
        statuses = [
            bench.round(0, video_bytes=1000),
            bench.round(1, video_bytes=2000),
            bench.round(2, video_bytes=3000),
        ]
        logged_in_the_first_minute = len(caplog.records)
        bench.round(61, video_bytes=4000)
        # THEN
        assert statuses == [CameraStatus.OK] * 3
        assert bench.go2rtc.preload_calls == [True] * 4
        assert logged_in_the_first_minute == 1
        assert len(caplog.records) == 2
        assert "file is read-only" in caplog.records[0].getMessage()


class TestForget:
    def test_forget_gives_unknown_and_restarts_grace(self) -> None:
        """After ``forget`` the camera is unknown and has a new grace; what was learned is gone."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        failed = bench.round(30, video_bytes=1000)
        # WHEN
        bench.watcher.forget()
        forgotten = bench.watcher.status()
        restarted = [bench.round(40), bench.round(54)]
        after_grace = bench.round(56)
        # THEN
        assert failed == CameraStatus.FAILED
        assert forgotten == CameraStatus.UNKNOWN
        assert restarted == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN]
        assert after_grace == CameraStatus.FAILED

    def test_forget_drops_a_failed_opening(self) -> None:
        """The failure of an opening seen before ``forget`` is not carried over."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0, viewers=1)
        failed = bench.round(5, viewers=1)
        # WHEN
        bench.watcher.forget()
        status = bench.round(6)
        # THEN
        assert failed == CameraStatus.FAILED
        assert status == CameraStatus.STANDBY


class TestLogs:
    def test_logs_each_change_once(self, caplog: pytest.LogCaptureFixture) -> None:
        """Two identical rounds write one line: a line is for a change, not for a round."""
        # GIVEN
        bench = Bench()
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        # THEN
        assert [record.getMessage() for record in caplog.records] == ["Camera ok"]

    def test_logs_failed_with_its_reason_then_the_return_to_ok(self, caplog: pytest.LogCaptureFixture) -> None:
        """A failure is logged with what was seen, and so is the return of the images."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.round(20, video_bytes=1000)
        bench.round(21, video_bytes=1000)
        bench.round(22, video_bytes=5000)
        # THEN
        assert [record.getMessage() for record in caplog.records] == ["Camera failed: no image for 5 s", "Camera ok"]
        assert {record.levelno for record in caplog.records} == {logging.INFO}

    def test_logs_failed_when_go2rtc_cannot_be_asked(self, caplog: pytest.LogCaptureFixture) -> None:
        """A failure that comes from go2rtc says so."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.reachable = False
        bench.tick(0)
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.tick(16)
        # THEN
        messages = [record.getMessage() for record in caplog.records if record.levelno == logging.INFO]
        assert messages == ["Camera failed: no answer from go2rtc about the stream"]

    def test_logs_standby_and_unknown(self, caplog: pytest.LogCaptureFixture) -> None:
        """Standby and unknown are logged as the changes they are."""
        # GIVEN
        bench = Bench(on_demand=True)
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.round(0)
        bench.watcher.forget()
        bench.round(1)
        # THEN
        assert [record.getMessage() for record in caplog.records] == [
            "Camera standby",
            "Camera unknown",
            "Camera standby",
        ]

    def test_logs_the_preload_changes(self, caplog: pytest.LogCaptureFixture) -> None:
        """Each change of the preload made by the watcher is one line."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.round(0)
        bench.round(1)
        bench.on_demand = True
        bench.round(2)
        # THEN
        assert [record.getMessage() for record in caplog.records] == [
            "Camera preload on",
            "Camera standby",
            "Camera preload off",
        ]

    def test_logs_the_rekick_of_the_preload(self, caplog: pytest.LogCaptureFixture) -> None:
        """The removal and the new put of the preload are told as one line, a restart."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(20, video_bytes=2000)
        bench.round(26, video_bytes=2000)
        caplog.set_level(logging.INFO, logger=WATCH_LOGGER)
        # WHEN
        bench.round(56, video_bytes=2000)
        # THEN
        assert [record.getMessage() for record in caplog.records] == ["Camera preload restarted"]

    def test_unreachable_go2rtc_is_logged_once_a_minute(self, caplog: pytest.LogCaptureFixture) -> None:
        """go2rtc that does not answer is a warning, not one per round."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.reachable = False
        caplog.set_level(logging.WARNING, logger=WATCH_LOGGER)
        # WHEN
        for at in range(5):
            bench.tick(at)
        # THEN
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.WARNING


class TestClose:
    def test_aclose_closes_go2rtc(self) -> None:
        """Closing the watcher closes the connections to go2rtc."""
        # GIVEN
        bench = Bench()
        # WHEN
        asyncio.run(bench.watcher.aclose())
        # THEN
        assert bench.go2rtc.closed


@pytest.mark.django_db(transaction=True)
class TestReadCameraOnDemand:
    def test_reads_the_setting_of_the_parents(self) -> None:
        """The setting is read from the preferences, in a thread: the database is never used by the event loop."""
        # GIVEN
        preferences = Preferences.load()
        preferences.camera_on_demand = False
        preferences.save()
        # WHEN
        permanent = asyncio.run(read_camera_on_demand())
        preferences.camera_on_demand = True
        preferences.save()
        on_demand = asyncio.run(read_camera_on_demand())
        # THEN
        assert permanent is False
        assert on_demand is True
