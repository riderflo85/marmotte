import logging
from datetime import UTC
from datetime import datetime

import pytest

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.notifications.tests.factories import make_phone
from marmotte.status.utils.failure_notices import tell_failures
from marmotte.status.utils.failure_watch import FailureWatch

NOW = datetime(2026, 12, 2, 14, 32, 45, tzinfo=UTC)
"""The time of the day of the notifications."""

LOGGER = "marmotte.status"
"""The logger the notices are written to, and the ones below it."""


@pytest.fixture(autouse=True)
def recipient() -> None:
    """A phone that receives the alerts and has a valid subscription: the notifications have somewhere to go."""
    make_phone("iPhone")


class Story:
    """Rounds of the failures alone, on a Sieste whose boot is started."""

    def __init__(self) -> None:
        self.watch = FailureWatch()
        self.row = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)

    def run(
        self,
        start_s: int,
        end_s: int,
        *,
        detection: bool = True,
        sending: bool = True,
        camera: CameraStatus = CameraStatus.OK,
        mic: MicStatus = MicStatus.OK,
    ) -> None:
        """One round a second from ``start_s`` to ``end_s`` excluded."""
        for at_s in range(start_s, end_s):
            boot = BootReading("b", at_s)
            self.watch.observe(
                boot,
                boot_done=True,
                maintenance=False,
                detection=detection,
                sending=sending,
                camera=camera,
                mic=mic,
            )
            tell_failures(self.watch, self.row, Mode.SIESTE, mic, boot, NOW)


@pytest.mark.django_db
class TestTellFailures:
    @pytest.mark.parametrize(
        ("down_from_s", "down_until_s", "told", "kind"),
        [
            (None, None, "none", NotificationKind.SENDING_FAILED),
            (100, 241, "failed", NotificationKind.SENDING_FAILED_NO_ALERTS),
            (230, 241, "none", NotificationKind.SENDING_FAILED),
            (100, 200, "failed", NotificationKind.SENDING_FAILED),
        ],
    )
    def test_sending_failed_text(
        self, down_from_s: int | None, down_until_s: int | None, told: str, kind: NotificationKind
    ) -> None:
        """« Les alertes ne partent plus » only when the failure that stops them lasts and was announced."""
        # GIVEN: alone; the detection announced and down; down but not announced; announced, back for 40 s only
        story = Story()
        story.row.detection_notice = told
        story.row.save()
        # WHEN: the sending stops at 200 s and is told 40 s later
        for at_s in range(100, 241):
            down = down_from_s is not None and down_until_s is not None and down_from_s <= at_s < down_until_s
            story.run(at_s, at_s + 1, detection=not down, sending=at_s < 200)
        # THEN
        assert queued_kinds() == [kind]
        assert story.row.detection_notice == told

    def test_sending_failed_with_a_silent_mic_told(self) -> None:
        """A micro in failure and announced stops the alerts as a detection does."""
        # GIVEN
        story = Story()
        story.row.mic_failure_notified = True
        story.row.save()
        # WHEN
        story.run(100, 241, sending=False, mic=MicStatus.SILENT)
        # THEN
        assert queued_kinds() == [NotificationKind.SENDING_FAILED_NO_ALERTS]

    @pytest.mark.parametrize(
        ("broken", "kind"),
        [
            ("nothing", NotificationKind.SENDING_RESTORED),
            ("standby", NotificationKind.SENDING_RESTORED),
            ("micro", NotificationKind.SENDING_RESTORED_ONLY),
            ("detection", NotificationKind.SENDING_RESTORED_ONLY),
            ("camera", NotificationKind.SENDING_RESTORED_ONLY),
            ("detection_notice", NotificationKind.SENDING_RESTORED_ONLY),
            ("camera_notice", NotificationKind.SENDING_RESTORED_ONLY),
        ],
    )
    def test_sending_restored_text(self, broken: str, kind: NotificationKind) -> None:
        """« Tout fonctionne à nouveau » only when nothing else is in failure: one condition broken at a time."""
        # GIVEN: the sending told in failure, and « instable » incidents that a minute of work does not close
        story = Story()
        story.row.sending_notice = "failed"
        if broken in ("detection_notice", "camera_notice"):
            setattr(story.row, broken, "unstable")
        story.row.save()
        story.run(100, 155)
        # WHEN: a part fails too shortly to be told, as the sending is told back at 160 s
        story.run(
            155,
            161,
            detection=broken != "detection",
            mic=MicStatus.UNKNOWN if broken == "micro" else MicStatus.OK,
            camera={"camera": CameraStatus.FAILED, "standby": CameraStatus.STANDBY}.get(broken, CameraStatus.OK),
        )
        # THEN
        assert queued_kinds() == [kind]

    def test_camera_failed_then_restored(self) -> None:
        """One message for the failure, one for the return a minute later."""
        # GIVEN
        story = Story()
        story.run(100, 200, camera=CameraStatus.FAILED)
        # WHEN
        story.run(200, 261)
        # THEN
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED, NotificationKind.CAMERA_RESTORED]
        assert ModeState.load().camera_notice == "none"

    def test_unknown_camera_is_not_restored(self) -> None:
        """A camera nobody can judge is not said to be back."""
        # GIVEN
        story = Story()
        story.run(100, 200, camera=CameraStatus.FAILED)
        # WHEN
        story.run(200, 900, camera=CameraStatus.UNKNOWN)
        # THEN
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED]

    def test_camera_switched_to_on_demand_is_not_restored(self) -> None:
        """A camera that never sent, then put on demand, sleeps: nothing says that the image is back."""
        # GIVEN
        story = Story()
        story.run(100, 200, camera=CameraStatus.FAILED)
        # WHEN
        story.run(200, 900, camera=CameraStatus.STANDBY)
        before = queued_kinds()
        story.run(900, 901)
        # THEN
        assert before == [NotificationKind.CAMERA_FAILED]
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED, NotificationKind.CAMERA_RESTORED]

    def test_camera_in_standby_after_a_restart_is_not_restored(self) -> None:
        """A web that restarts finds the camera on demand asleep: the return waits for an image."""
        # GIVEN
        story = Story()
        story.run(100, 200, camera=CameraStatus.FAILED)
        story.watch = FailureWatch()
        # WHEN
        story.run(200, 900, camera=CameraStatus.STANDBY)
        before = queued_kinds()
        story.run(900, 901)
        # THEN
        assert before == [NotificationKind.CAMERA_FAILED]
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED, NotificationKind.CAMERA_RESTORED]
        assert ModeState.load().camera_notice == "none"

    def test_camera_asleep_after_an_image_is_restored(self) -> None:
        """An image came since the failure: the return is told, asleep or not, and the next failure is a new one."""
        # GIVEN: told in failure, then a parent watches a good image for 30 s
        story = Story()
        story.run(100, 200, camera=CameraStatus.FAILED)
        story.run(200, 230)
        # WHEN
        story.run(230, 260, camera=CameraStatus.STANDBY)
        before = queued_kinds()
        story.run(260, 261, camera=CameraStatus.STANDBY)
        told = queued_kinds()
        story.run(900, 941, camera=CameraStatus.FAILED)
        # THEN
        assert before == [NotificationKind.CAMERA_FAILED]
        assert told == [NotificationKind.CAMERA_FAILED, NotificationKind.CAMERA_RESTORED]
        assert queued_kinds() == [
            NotificationKind.CAMERA_FAILED,
            NotificationKind.CAMERA_FAILED,
            NotificationKind.CAMERA_RESTORED,
        ]

    def test_image_before_the_failure_proves_nothing(self) -> None:
        """An image seen before the last failure does not say that the camera is back."""
        # GIVEN
        story = Story()
        story.run(100, 130)
        story.run(130, 200, camera=CameraStatus.FAILED)
        # WHEN
        story.run(200, 900, camera=CameraStatus.STANDBY)
        # THEN
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED]

    def test_sending_failed_with_a_micro_back_but_its_notice_open(self) -> None:
        """A micro that works again stops nothing, even before « Micro rétabli » has left."""
        # GIVEN
        story = Story()
        story.row.mic_failure_notified = True
        story.row.save()
        # WHEN
        story.run(100, 141, sending=False)
        # THEN
        assert queued_kinds() == [NotificationKind.SENDING_FAILED]

    def test_return_of_the_detection_waits_for_the_micro(self) -> None:
        """An unknown micro is no proof that the alerts work."""
        # GIVEN
        story = Story()
        story.run(100, 200, detection=False)
        # WHEN
        story.run(200, 300, mic=MicStatus.UNKNOWN)
        before = queued_kinds()
        story.run(300, 301)
        # THEN
        assert before == [NotificationKind.DETECTION_FAILED]
        assert queued_kinds() == [NotificationKind.DETECTION_FAILED, NotificationKind.DETECTION_RESTORED]

    def test_order_of_the_failures_told_in_one_round(self, caplog: pytest.LogCaptureFixture) -> None:
        """The detection first, so that the message about the sending knows it; the camera last."""
        # GIVEN
        story = Story()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            story.run(100, 141, detection=False, sending=False, camera=CameraStatus.FAILED)
        # THEN
        assert [message for _, message in log_lines(caplog, LOGGER)] == [
            "Failure notice queued: kind=detection_failed",
            "Failure notice queued: kind=sending_failed_no_alerts",
            "Failure notice queued: kind=camera_failed",
        ]

    def test_unstable_detection_then_failed_rings_twice(self) -> None:
        """An unstable detection that stops for good is told again; a camera in the same case is not."""
        # GIVEN
        story = Story()
        story.run(100, 140)
        for start_s in (140, 160, 180):
            story.run(start_s, start_s + 5, detection=False, camera=CameraStatus.FAILED)
            story.run(start_s + 5, start_s + 20)
        # WHEN
        story.run(200, 260, detection=False, camera=CameraStatus.FAILED)
        # THEN
        assert queued_kinds() == sorted(
            [
                NotificationKind.DETECTION_UNSTABLE,
                NotificationKind.DETECTION_FAILED,
                NotificationKind.CAMERA_UNSTABLE,
            ]
        )

    def test_accepted_camera_is_not_told(self) -> None:
        """« J'ai compris » means that the parents know."""
        # GIVEN
        story = Story()
        story.row.camera_failure_accepted = True
        story.row.save()
        # WHEN
        story.run(100, 200, camera=CameraStatus.FAILED)
        # THEN
        assert queued_kinds() == []

    def test_service_ended_meanwhile(self) -> None:
        """The parents ended the service since the row was read: a failure out of service is not sent."""
        # GIVEN
        story = Story()
        ModeState.objects.update(service=Service.NONE.value)
        # WHEN
        story.run(100, 200, detection=False)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().detection_notice == "none"

    def test_nothing_before_the_start_up(self) -> None:
        """The start-up tells its own failures."""
        # GIVEN
        story = Story()
        story.row.boot_id = "old"
        # WHEN
        story.run(100, 200, detection=False)
        # THEN
        assert queued_kinds() == []
