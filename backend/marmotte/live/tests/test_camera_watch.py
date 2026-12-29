import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from marmotte.common.enums import CameraStatus
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CAMERA_GRACE_S
from marmotte.live.utils.camera_watch import CAMERA_POLL_S
from marmotte.live.utils.camera_watch import CAMERA_STALE_S
from marmotte.live.utils.camera_watch import PRELOAD_GRACE_S
from marmotte.live.utils.camera_watch import PRELOAD_RETRY_S
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.camera_watch import read_camera_on_demand
from marmotte.live.utils.go2rtc import ABSENT_STREAM
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.live.utils.go2rtc import parse_stream
from marmotte.preferences.models import Preferences

WATCH_LOGGER = "marmotte.live.utils.camera_watch"
"""The logger of the watcher, whose lines the tests read."""

FIXTURES = Path(__file__).parent / "fixtures" / "go2rtc"
"""The answers of go2rtc 1.9.15 captured with the fake camera (addresses anonymised)."""


class FakeClock:
    """A monotonic clock that tells what the test sets: no test waits."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _stream(video_bytes: int = 0, viewers: int = 0) -> StreamInfo:
    """A stream that has received ``video_bytes`` (0: its video source does not run), watched by ``viewers``."""
    return StreamInfo(exists=True, video_running=video_bytes > 0, video_bytes=video_bytes, viewers=viewers)


def _captured_stream(video_bytes: int = 0, *, connected: int = 0, unconnected: int = 0) -> StreamInfo:
    """What the watcher reads from a real answer of go2rtc: the captures, with the given video and sessions.

    The stream has received ``video_bytes`` (0: its video source does not run), and lists next to its preload
    ``connected`` viewers whose ICE is up (the capture of a browser) and ``unconnected`` sessions that never connected
    (the capture of an offer whose answer was never applied). It goes through ``parse_stream``, as the real answer does.
    """
    watched: dict[str, Any] = json.loads((FIXTURES / "streams_viewer.json").read_text(encoding="utf-8"))
    abandoned: dict[str, Any] = json.loads((FIXTURES / "streams_unconnected.json").read_text(encoding="utf-8"))
    preload, viewer = watched["consumers"]
    orphan = next(consumer for consumer in abandoned["consumers"] if consumer["format_name"] == "webrtc/json")
    video = watched["producers"][0]
    video = {**video, "bytes_recv": video_bytes} if video_bytes else {"url": video["source"]}
    return parse_stream(
        {
            "producers": [video, *watched["producers"][1:]],
            "consumers": [preload, *[viewer] * connected, *[orphan] * unconnected],
        }
    )


class Bench:
    """A watcher on a fake go2rtc, with a clock and the setting of the parents that the test sets."""

    def __init__(self, *, on_demand: bool = False, relaunches: bool = False) -> None:
        self.relaunched: list[tuple[float, bool]] = []
        """When each relaunch was asked, and whether go2rtc was said to answer."""
        self.relaunch_error: Exception | None = None
        """An error the relaunch raises once it is noted."""
        self.go2rtc = FakeGo2rtc(preload=not on_demand)
        self.clock = FakeClock()
        self.on_demand = on_demand
        self.watcher = CameraWatcher(
            self.go2rtc, self._read_on_demand, self.clock, relaunch=self._relaunch if relaunches else None
        )

    async def _relaunch(self, answers: bool) -> None:
        self.relaunched.append((self.clock.now, answers))
        if self.relaunch_error is not None:
            raise self.relaunch_error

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

    def captured_round(
        self, at: float, *, video_bytes: int = 0, connected: int = 0, unconnected: int = 0
    ) -> CameraStatus:
        """Run a round at ``at`` seconds on the captured answers of go2rtc (see ``_captured_stream``)."""
        self.go2rtc.info = _captured_stream(video_bytes, connected=connected, unconnected=unconnected)
        return self.tick(at)


class TestTiming:
    def test_values_of_the_design(self) -> None:
        """The timings are the ones of the design, which the Pi will adjust."""
        # THEN
        assert (CAMERA_POLL_S, CAMERA_STALE_S, CAMERA_GRACE_S, PRELOAD_RETRY_S) == (1.0, 5.0, 15.0, 30.0)
        assert PRELOAD_GRACE_S == 5.0

    def test_task_runs_it_every_second_under_its_name(self) -> None:
        """The task of the watchers logs a failed round under this name and waits this long between two rounds."""
        # GIVEN
        watcher = Bench().watcher
        # WHEN / THEN
        assert (watcher.name, watcher.every_s) == ("camera watcher", CAMERA_POLL_S)


class TestFirstCount:
    def test_first_count_of_a_frozen_source_is_no_image(self) -> None:
        """A watcher that just started proves nothing with one count: a frozen one never becomes an image."""
        # GIVEN
        bench = Bench()
        # WHEN
        statuses = [bench.round(at, video_bytes=1000) for at in (0, 1, 16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_next_count_that_differs_is_an_image(self) -> None:
        """The image is the count that differs from one read before."""
        # GIVEN
        bench = Bench()
        # WHEN
        statuses = [bench.round(0, video_bytes=1000), bench.round(1, video_bytes=2000)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.OK]

    def test_first_count_after_forget_is_no_image(self) -> None:
        """A count read before ``forget`` is not compared with the ones read after."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.watcher.forget()
        # WHEN
        statuses = [bench.round(2, video_bytes=3000), bench.round(3, video_bytes=4000)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.OK]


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
        statuses = [bench.round(at, video_bytes=1000 * (at + 1)) for at in range(3)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.OK, CameraStatus.OK]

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
        assert arrived == [CameraStatus.UNKNOWN, CameraStatus.OK]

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

    def test_connected_viewer_without_image_is_failed(self) -> None:
        """On the real answers of go2rtc, a viewer whose ICE is up and who waits 5 s without an image is a failure."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        waiting = [bench.captured_round(0, connected=1), bench.captured_round(4.9, connected=1)]
        stale = bench.captured_round(5, connected=1)
        # THEN
        assert waiting == [CameraStatus.STANDBY, CameraStatus.STANDBY]
        assert stale == CameraStatus.FAILED

    def test_abandoned_first_attempt_is_not_a_viewer(self) -> None:
        """A fast reopen that abandons its first attempt never ends failed: that session is not a viewer.

        The live of the test page closes the first connection (no video yet) before it is ever connected and opens a
        second one, but go2rtc lists the first as a consumer for about 30 s. When the second viewer leaves, the first
        one is still listed, and it must not look like a viewer who waits for an image.
        """
        # GIVEN
        bench = Bench(on_demand=True)
        statuses = [bench.captured_round(at, video_bytes=1000 * (at + 1), connected=1) for at in range(10)]  # A watches
        # WHEN
        # A leaves at 10 s and the source stops; at 10.5 s the page reopens, its first attempt (no video) is abandoned
        statuses.append(bench.captured_round(10))
        statuses.append(bench.captured_round(10.5, unconnected=1))
        # at 12 s the second attempt gets video and B watches, the abandoned session is still listed
        statuses += [
            bench.captured_round(at, video_bytes=1000 * (at - 11), connected=1, unconnected=1) for at in range(12, 21)
        ]
        # B leaves at 21 s, the abandoned session is listed until about 40 s, then gone
        statuses += [bench.captured_round(at, video_bytes=9000, unconnected=1) for at in (21, 23, 26, 27, 30, 35, 40)]
        statuses += [bench.captured_round(at) for at in (41, 60)]
        # THEN
        assert CameraStatus.FAILED not in statuses
        assert statuses[-1] == CameraStatus.STANDBY

    def test_unconnected_session_alone_is_standby(self) -> None:
        """A session that never connected, with nobody else, leaves the camera in standby while it is listed."""
        # GIVEN
        bench = Bench(on_demand=True)
        # WHEN
        statuses = [bench.captured_round(at, unconnected=1) for at in (0, 5, 10, 30)]
        # THEN
        assert statuses == [CameraStatus.STANDBY] * 4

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

    def test_go2rtc_out_of_reach_from_the_start_is_never_standby(self) -> None:
        """With go2rtc never read, the camera on demand is judged like a permanent one: nothing arrives."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.go2rtc.reachable = False
        # WHEN
        statuses = [bench.tick(0), bench.tick(14), bench.tick(16)]
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_short_outage_of_go2rtc_keeps_standby(self) -> None:
        """A go2rtc that restarts for a few seconds does not turn the camera that sleeps into a failure."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20)
        bench.go2rtc.reachable = False
        # WHEN
        during = [bench.tick(21), bench.tick(22), bench.tick(24), bench.tick(25)]
        too_long = bench.tick(25.5)
        # THEN
        assert during == [CameraStatus.STANDBY] * 4
        assert too_long == CameraStatus.FAILED

    def test_a_new_reading_renews_the_standby_kept_through_an_outage(self) -> None:
        """The 5 s that standby is kept count from the last reading of go2rtc, not from the first outage."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20)
        bench.go2rtc.reachable = False
        bench.tick(24)
        # WHEN
        bench.go2rtc.reachable = True
        bench.round(26)
        bench.go2rtc.reachable = False
        later = [bench.tick(29), bench.tick(31)]
        too_long = bench.tick(31.5)
        # THEN
        assert later == [CameraStatus.STANDBY, CameraStatus.STANDBY]
        assert too_long == CameraStatus.FAILED

    def test_outage_during_the_grace_gives_unknown_after_5_s(self) -> None:
        """Past the 5 s, the rules of a camera that gives no image apply: unknown during the grace, failed after."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.go2rtc.reachable = False
        # WHEN
        kept = bench.tick(3)
        statuses = [bench.tick(6), bench.tick(15), bench.tick(16)]
        # THEN
        assert kept == CameraStatus.STANDBY
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.UNKNOWN, CameraStatus.FAILED]

    def test_absent_stream_keeps_standby_too(self) -> None:
        """A go2rtc that restarts and has not its stream yet is read like one that does not answer."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20)
        bench.go2rtc.info = ABSENT_STREAM
        # WHEN
        during = [bench.tick(21), bench.tick(24)]
        too_long = bench.tick(25.5)
        # THEN
        assert during == [CameraStatus.STANDBY, CameraStatus.STANDBY]
        assert too_long == CameraStatus.FAILED

    def test_standby_is_not_kept_for_a_camera_that_became_permanent(self) -> None:
        """Standby belongs to the camera on demand: once the setting is permanent, an outage never gives it."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20)
        bench.on_demand = False
        bench.go2rtc.reachable = False
        # WHEN
        status = bench.tick(21)
        # THEN
        assert status == CameraStatus.UNKNOWN

    def test_failed_stays_failed_through_an_outage(self) -> None:
        """A failure read from go2rtc is not softened by the next rounds that get no answer."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20, viewers=1)  # the grace is over
        failed = bench.round(25, viewers=1)
        bench.go2rtc.reachable = False
        # WHEN
        status = bench.tick(26)
        # THEN
        assert failed == CameraStatus.FAILED
        assert status == CameraStatus.FAILED

    def test_forget_drops_the_standby_kept_for_an_outage(self) -> None:
        """What was read before ``forget`` is no longer true: an outage right after it keeps nothing."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.round(20)
        bench.watcher.forget()
        bench.go2rtc.reachable = False
        # WHEN
        status = bench.tick(21)
        # THEN
        assert status == CameraStatus.UNKNOWN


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
        at_once = list(bench.go2rtc.preload_calls)
        bench.round(5)
        # THEN
        assert at_once == []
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
            bench.round(5, video_bytes=2000),
            bench.round(10, video_bytes=3000),
        ]
        logged_in_the_first_minute = len(caplog.records)
        bench.round(66, video_bytes=4000)
        # THEN
        assert statuses == [CameraStatus.UNKNOWN, CameraStatus.OK, CameraStatus.OK]
        assert bench.go2rtc.preload_calls == [True] * 3
        assert logged_in_the_first_minute == 1
        assert len(caplog.records) == 2
        assert "file is read-only" in caplog.records[0].getMessage()


class TestPreloadTiming:
    def test_leaves_the_start_of_go2rtc_alone(self) -> None:
        """go2rtc puts its own preload a second after its start: the watcher asks nothing in the meantime."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        # WHEN
        bench.round(0)
        bench.round(1)
        bench.go2rtc.reachable = False
        for at in (2, 3, 4):
            bench.tick(at)
        bench.go2rtc.reachable = True
        bench.go2rtc.preload = True
        for at in range(5, 20):
            bench.round(at)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_puts_a_preload_missing_for_five_seconds(self) -> None:
        """A preload still missing after 5 s is one go2rtc will not put by itself."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        # WHEN
        for at in range(5):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(5)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [True]

    def test_an_answer_missing_starts_the_absence_again(self) -> None:
        """The 5 s of absence are without a break: a round without answer proves nothing about the preload."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        for at in range(4):
            bench.round(at)
        bench.go2rtc.reachable = False
        bench.tick(4)
        bench.go2rtc.reachable = True
        # WHEN
        for at in range(5, 10):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(10)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [True]

    def test_a_preload_seen_again_starts_the_absence_again(self) -> None:
        """A preload that was there in between ends the absence."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        for at in range(4):
            bench.round(at)
        bench.go2rtc.preload = True
        bench.round(4)
        bench.go2rtc.preload = False
        # WHEN
        for at in range(5, 10):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(10)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [True]

    def test_refused_put_is_tried_again_after_five_seconds(self) -> None:
        """A put that fails is not asked again at the next round."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        bench.go2rtc.preload_error = Go2rtcRefused(500, "file is read-only")
        for at in range(6):
            bench.round(at)
        # WHEN
        for at in range(6, 10):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(10)
        # THEN
        assert calls_before == [True]
        assert bench.go2rtc.preload_calls == [True, True]

    def test_switch_to_permanent_puts_it_at_once(self) -> None:
        """A parent who asks for a permanent camera does not wait."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.on_demand = False
        # WHEN
        bench.round(1)
        # THEN
        assert bench.go2rtc.preload_calls == [True]

    def test_switch_without_answer_follows_the_ordinary_rule(self) -> None:
        """A switch that could not be acted on in its round leaves the 5 s of absence to run."""
        # GIVEN
        bench = Bench(on_demand=True)
        bench.round(0)
        bench.on_demand = False
        bench.go2rtc.reachable = False
        bench.tick(1)
        bench.go2rtc.reachable = True
        # WHEN
        for at in range(2, 7):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(7)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [True]

    def test_first_round_is_not_a_switch(self) -> None:
        """Neither the first round of the web nor the one after ``forget`` puts a missing preload at once."""
        # GIVEN
        bench = Bench()
        bench.go2rtc.preload = False
        # WHEN
        bench.round(0)
        bench.watcher.forget()
        bench.round(100)
        # THEN
        assert bench.go2rtc.preload_calls == []

    def test_old_failure_leaves_a_relaunched_camera_alone(self) -> None:
        """A preload just back is left 5 s, however long the camera has been failed."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.round(20, video_bytes=2000)  # failed since 20 s
        bench.go2rtc.reachable = False
        bench.tick(21)
        bench.tick(300)
        bench.go2rtc.reachable = True
        # WHEN
        for at in range(301, 306):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(306)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [False, True]

    def test_a_preload_back_waits_before_it_is_put_again(self) -> None:
        """The presence is without a break too: a preload that left and came back starts it again."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.round(20, video_bytes=2000)  # failed since 20 s
        bench.go2rtc.preload = False
        bench.round(49)
        bench.go2rtc.preload = True
        # WHEN
        for at in range(50, 55):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(55)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [False, True]

    def test_refused_put_of_a_restart_counts_from_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A preload removed and not put again is asked 5 s after that put, not after the first round without it."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.round(20, video_bytes=2000)  # failed since 20 s
        real = bench.go2rtc.set_preload

        async def refuse_the_put(on: bool) -> None:
            await real(on)
            if on:
                bench.go2rtc.preload = False
                raise Go2rtcRefused(500, "file is read-only")

        monkeypatch.setattr(bench.go2rtc, "set_preload", refuse_the_put)
        bench.round(50, video_bytes=2000)
        # WHEN
        for at in range(51, 55):
            bench.round(at)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(55)
        # THEN
        assert calls_before == [False, True]
        assert bench.go2rtc.preload_calls == [False, True, True]

    def test_put_of_a_missing_preload_counts_as_a_kick(self) -> None:
        """An old failure with a missing preload gets its put, then is left alone for 30 s."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.round(20, video_bytes=2000)  # failed since 20 s
        bench.go2rtc.preload = False
        bench.round(45, video_bytes=2000)
        bench.round(50, video_bytes=2000)
        # WHEN
        for at in range(51, 80):
            bench.round(at, video_bytes=2000)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(80, video_bytes=2000)
        # THEN
        assert calls_before == [True]
        assert bench.go2rtc.preload_calls == [True, False, True]


def _watched_frozen(**options: bool) -> Bench:
    """A permanent camera a parent watches, that sent images and is failed since 20 s."""
    bench = Bench(relaunches=True, **options)
    bench.round(0, video_bytes=1000, viewers=1)
    bench.round(1, video_bytes=2000, viewers=1)
    bench.round(20, video_bytes=2000, viewers=1)
    return bench


class TestRelaunch:
    def test_relaunches_a_watched_camera_failed_for_ten_seconds(self) -> None:
        """go2rtc answers: the relaunch is told so."""
        # GIVEN
        bench = _watched_frozen()
        # WHEN
        bench.round(29, video_bytes=2000, viewers=1)
        before = list(bench.relaunched)
        bench.round(30, video_bytes=2000, viewers=1)
        # THEN
        assert before == []
        assert bench.relaunched == [(30, True)]

    def test_nobody_watching_is_no_relaunch(self) -> None:
        """The preload is put again as before, and go2rtc is not restarted."""
        # GIVEN
        bench = Bench(relaunches=True)
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        # WHEN
        for at in range(20, 101):
            bench.round(at, video_bytes=2000)
        # THEN
        assert bench.relaunched == []
        assert bench.go2rtc.preload_calls == [False, True, False, True]

    @pytest.mark.parametrize("silence", ["no answer", "no stream"])
    def test_go2rtc_without_reading_is_relaunched_as_silent(self, silence: str) -> None:
        """Without a reading, on demand too, the relaunch is told that go2rtc does not answer."""
        # GIVEN
        bench = Bench(on_demand=True, relaunches=True)
        if silence == "no answer":
            bench.go2rtc.reachable = False
        else:
            bench.go2rtc.info = ABSENT_STREAM
        # WHEN
        for at in range(0, 27):
            bench.tick(at)
        # THEN: failed from 16 s, once the grace is over
        assert bench.relaunched == [(26, False)]

    def test_a_source_that_never_starts_is_relaunched_four_times_an_hour(self) -> None:
        """go2rtc restarted answers one round without viewer, then is silent again while its preload waits."""
        # GIVEN
        bench = Bench(relaunches=True)
        # WHEN
        for at in range(3600):
            bench.go2rtc.reachable = at == 0 or (bool(bench.relaunched) and at == bench.relaunched[-1][0] + 1)
            bench.tick(at)
        # THEN
        assert [at for at, _ in bench.relaunched] == [26, 146, 746, 2546]

    @pytest.mark.parametrize(("answering", "expected"), [(1, [26, 146, 755, 2555]), (2, [26, 146, 748, 2548])])
    def test_a_go2rtc_that_comes_and_goes_keeps_the_waits(self, answering: int, expected: list[int]) -> None:
        """Silent 30 s, back for a moment with nobody, again and again for an hour: four relaunches."""
        # GIVEN
        bench = Bench(relaunches=True)
        # WHEN
        for at in range(3600):
            bench.go2rtc.reachable = at % (30 + answering) < answering
            bench.tick(at)
        # THEN
        assert [at for at, _ in bench.relaunched] == expected

    def test_preload_is_left_alone_in_the_round_of_a_relaunch(self) -> None:
        """A preload missing long enough is not put on a go2rtc that is being restarted."""
        # GIVEN
        bench = _watched_frozen()
        bench.go2rtc.preload = False
        bench.round(25, video_bytes=2000, viewers=1)
        # WHEN
        bench.round(30, video_bytes=2000, viewers=1)
        # THEN
        assert bench.relaunched == [(30, True)]
        assert bench.go2rtc.preload_calls == []

    def test_a_relaunch_counts_as_a_kick(self) -> None:
        """An old failure does not put the preload again while the camera comes back."""
        # GIVEN
        bench = _watched_frozen()
        bench.round(30, video_bytes=2000, viewers=1)
        # WHEN
        for at in range(31, 60):
            bench.round(at, video_bytes=2000)
        calls_before = list(bench.go2rtc.preload_calls)
        bench.round(60, video_bytes=2000)
        # THEN
        assert calls_before == []
        assert bench.go2rtc.preload_calls == [False, True]

    def test_a_relaunch_that_fails_is_logged_and_the_round_goes_on(self, caplog: pytest.LogCaptureFixture) -> None:
        """Whatever the relaunch raises, the round ends and the plan counts it as done."""
        # GIVEN
        bench = _watched_frozen()
        bench.relaunch_error = RuntimeError("systemctl answered 4")
        caplog.set_level(logging.WARNING, logger=WATCH_LOGGER)
        # WHEN
        status = bench.round(30, video_bytes=2000, viewers=1)
        bench.round(31, video_bytes=2000, viewers=1)
        # THEN
        assert status == CameraStatus.FAILED
        assert bench.relaunched == [(30, True)]
        assert [record.getMessage() for record in caplog.records] == [
            "The camera could not be relaunched: systemctl answered 4"
        ]

    def test_forget_starts_a_new_plan(self) -> None:
        """What was relaunched before ``forget`` makes no wait after it."""
        # GIVEN
        bench = _watched_frozen()
        bench.round(30, video_bytes=2000, viewers=1)
        bench.watcher.forget()
        # WHEN
        for at in range(31, 70):
            bench.round(at, video_bytes=2000, viewers=1)
        # THEN: failed from 47 s, after the new grace
        assert bench.relaunched == [(30, True), (57, True)]


class TestLastImageAge:
    def test_age_of_the_last_image_of_a_failed_camera(self) -> None:
        """The age grows with the clock, between two rounds too."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        bench.round(1, video_bytes=2000)
        bench.round(20, video_bytes=2000)
        # WHEN
        bench.clock.now = 41
        # THEN
        assert bench.watcher.last_image_age_s() == 40

    def test_none_while_the_camera_is_not_failed(self) -> None:
        """An age of a camera that works tells nothing."""
        # GIVEN
        bench = Bench()
        bench.round(0, video_bytes=1000)
        # WHEN
        status = bench.round(1, video_bytes=2000)
        # THEN
        assert status == CameraStatus.OK
        assert bench.watcher.last_image_age_s() is None

    def test_none_when_no_image_ever_came(self) -> None:
        """Failed from the start: there is no last image."""
        # GIVEN
        bench = Bench()
        bench.round(0)
        # WHEN
        status = bench.round(20)
        # THEN
        assert status == CameraStatus.FAILED
        assert bench.watcher.last_image_age_s() is None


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
        bench.round(5)
        bench.on_demand = True
        bench.round(6)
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
