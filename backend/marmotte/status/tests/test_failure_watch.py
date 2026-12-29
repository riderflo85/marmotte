from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import WatchedPart
from marmotte.status.utils.failure_watch import REPAIRED_SHOWN_S
from marmotte.status.utils.failure_watch import FailureWatch


def observe(
    watch: FailureWatch,
    uptime_s: float,
    *,
    boot_id: str = "b",
    maintenance: bool = False,
    detection: bool = True,
    camera: CameraStatus = CameraStatus.OK,
    mic: MicStatus = MicStatus.OK,
) -> None:
    """One observation of a boot already started, the sending working."""
    watch.observe(
        BootReading(boot_id, uptime_s),
        boot_done=True,
        maintenance=maintenance,
        detection=detection,
        sending=True,
        camera=camera,
        mic=mic,
    )


class TestFailureWatch:
    def test_knows_nothing_before_the_first_observation(self) -> None:
        """A web that has seen nothing says nothing."""
        # GIVEN
        watch = FailureWatch()
        # WHEN / THEN
        assert watch.status(WatchedPart.SENDING) == ComponentStatus.UNKNOWN
        assert watch.warning(WatchedPart.SENDING) == FailureNotice.NONE
        assert watch.last_repaired(10.0) is None

    def test_no_warning_in_maintenance(self) -> None:
        """An update stops programs on purpose."""
        # GIVEN
        watch = FailureWatch()
        observe(watch, 200.0, detection=False)
        # WHEN
        observe(watch, 300.0, detection=False, maintenance=True)
        # THEN
        assert watch.warning(WatchedPart.DETECTION) == FailureNotice.NONE
        assert watch.status(WatchedPart.DETECTION) == ComponentStatus.FAILED

    def test_silent_mic_warns_and_a_failed_test_does_not(self) -> None:
        """Only a silent micro is something a restart may repair."""
        # GIVEN
        silent, tested = FailureWatch(), FailureWatch()
        # WHEN
        for at_s in (200.0, 300.0):
            observe(silent, at_s, mic=MicStatus.SILENT)
            observe(tested, at_s, mic=MicStatus.TEST_FAILED)
        # THEN
        assert silent.warning(WatchedPart.MIC) == FailureNotice.FAILED
        assert tested.warning(WatchedPart.MIC) == FailureNotice.NONE

    def test_last_repair_is_shown_for_a_while(self) -> None:
        """The last repaired part and its age, twelve hours at most; never the micro."""
        # GIVEN
        watch = FailureWatch()
        observe(watch, 200.0)
        observe(watch, 300.0, camera=CameraStatus.FAILED, mic=MicStatus.SILENT)
        # WHEN
        observe(watch, 310.0)
        # THEN
        assert watch.last_repaired(370.0) == (WatchedPart.CAMERA, 60.0)
        assert watch.last_repaired(310.0 + REPAIRED_SHOWN_S + 1) is None

    def test_a_repair_is_never_of_a_negative_age(self) -> None:
        """A clock read just before the loop noted the repair, or before a simulated reboot, says 0."""
        # GIVEN
        watch = FailureWatch()
        observe(watch, 1000.0)
        observe(watch, 1040.0, camera=CameraStatus.FAILED)
        observe(watch, 1050.0)
        # WHEN / THEN
        assert watch.last_repaired(1049.9) == (WatchedPart.CAMERA, 0.0)
        assert watch.last_repaired(100.0) == (WatchedPart.CAMERA, 0.0)

    def test_a_new_boot_forgets_everything(self) -> None:
        """Times of another boot say nothing about this one."""
        # GIVEN
        watch = FailureWatch()
        observe(watch, 200.0)
        observe(watch, 300.0, detection=False)
        observe(watch, 310.0)
        # WHEN
        observe(watch, 200.0, boot_id="c")
        # THEN
        assert watch.last_repaired(200.0) is None
        assert watch.memory(WatchedPart.DETECTION).failures == ()
