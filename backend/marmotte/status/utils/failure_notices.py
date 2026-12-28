"""Tell the parents of a failure of the detection, of the sending or of the camera, and of its end.

What was announced is kept in ``ModeState`` (``detection_notice``…), so that a web service that restarts neither tells
it twice nor forgets to tell the return. The micro has its own tracker (``mic_incidents.py``).
"""

import logging
from datetime import datetime
from datetime import timedelta

from django.db import transaction

from marmotte.common.boot import BootReading
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.common.enums import WatchedPart
from marmotte.modes.models import ModeState
from marmotte.notifications.utils.queue import enqueue
from marmotte.status.utils.failure_watch import FailureWatch
from marmotte.status.utils.failures import FailureMemory
from marmotte.status.utils.failures import next_notice
from marmotte.status.utils.mic import is_mic_failure

logger = logging.getLogger(__name__)


def failed_at(memory: FailureMemory, boot: BootReading, now: datetime) -> datetime:
    """The time of day the current failure started: ``now`` less its duration on the boot clock; ``now`` without one.

    Never a time of day noted at the start: the clock of the Pi may have been set since.
    """
    if memory.failed_since_s is None:
        return now
    return now - timedelta(seconds=boot.uptime_s - memory.failed_since_s)


def tell_failures(
    watch: FailureWatch, row: ModeState, mode: Mode, mic: MicStatus, boot: BootReading, now: datetime
) -> None:
    """Queue what one round owes to the parts other than the micro: ``row`` is the row read in the round.

    Nothing before the start-up of this boot, while the babyphone loads, nor during a maintenance. In order: the
    detection, the sending, the camera, so that the message about the sending knows what was said of the detection.
    ``row`` follows what was written.
    """
    if row.boot_id != boot.boot_id or watch.starting or mode == Mode.MAINTENANCE:
        return
    for part in (WatchedPart.DETECTION, WatchedPart.SENDING, WatchedPart.CAMERA):
        told = FailureNotice(getattr(row, _field(part)))
        notice = next_notice(watch.memory(part), told, boot.uptime_s, escalates=part == WatchedPart.DETECTION)
        kind: NotificationKind | None
        if notice is None:
            continue
        if notice == FailureNotice.NONE:
            # A camera asleep or not judged works for the rules: it is said to be back only once an image came.
            if part == WatchedPart.CAMERA and not watch.image_seen:
                continue
            if part == WatchedPart.DETECTION and mic != MicStatus.OK:
                # « Les alertes fonctionnent » would be wrong. With « Micro en panne » already said, it takes over and
                # the incident of the detection closes without a message; otherwise the micro is waited for.
                if not (is_mic_failure(mic) and row.mic_failure_notified):
                    continue
                kind = None
            else:
                kind = _restored_kind(part, watch, row, mode, mic)
        elif row.service == Service.NONE or (part == WatchedPart.CAMERA and row.camera_failure_accepted):
            continue
        else:
            kind = _failure_kind(part, notice, watch, row, mic)
        event_at = failed_at(watch.memory(part), boot, now)
        if _announce(row, part, told, notice, kind, event_at, now) and kind is not None:
            level = logging.INFO if notice == FailureNotice.NONE else logging.WARNING
            logger.log(level, "Failure notice queued: kind=%s", kind.value)


def _field(part: WatchedPart) -> str:
    """The field of ``ModeState`` that keeps the last announcement about ``part``."""
    return f"{part.value}_notice"


def _failure_kind(
    part: WatchedPart, notice: FailureNotice, watch: FailureWatch, row: ModeState, mic: MicStatus
) -> NotificationKind:
    """The message of a failure of ``part``, ``notice`` being « en panne » or « instable »."""
    failed = notice == FailureNotice.FAILED
    match part:
        case WatchedPart.DETECTION:
            return NotificationKind.DETECTION_FAILED if failed else NotificationKind.DETECTION_UNSTABLE
        case WatchedPart.CAMERA:
            return NotificationKind.CAMERA_FAILED if failed else NotificationKind.CAMERA_UNSTABLE
        case _:
            # The safety net of the detection sends the alerts, unless something already said to stop them is down now.
            no_alerts = (
                watch.status(WatchedPart.DETECTION) == ComponentStatus.FAILED
                and row.detection_notice != FailureNotice.NONE
            ) or (is_mic_failure(mic) and row.mic_failure_notified)
            return NotificationKind.SENDING_FAILED_NO_ALERTS if no_alerts else NotificationKind.SENDING_FAILED


def _restored_kind(
    part: WatchedPart, watch: FailureWatch, row: ModeState, mode: Mode, mic: MicStatus
) -> NotificationKind:
    """The message of the return of ``part``."""
    match part:
        case WatchedPart.DETECTION:
            if mode in (Mode.COUNTDOWN, Mode.SIESTE):
                return NotificationKind.DETECTION_RESTORED
            return NotificationKind.DETECTION_RESTORED_SILENT
        case WatchedPart.CAMERA:
            return NotificationKind.CAMERA_RESTORED
        case _:
            all_work = (
                mic == MicStatus.OK
                and watch.status(WatchedPart.DETECTION) == ComponentStatus.OK
                and watch.status(WatchedPart.CAMERA) == ComponentStatus.OK
                and row.detection_notice == FailureNotice.NONE
                and row.camera_notice == FailureNotice.NONE
            )
            return NotificationKind.SENDING_RESTORED if all_work else NotificationKind.SENDING_RESTORED_ONLY


def _announce(
    row: ModeState,
    part: WatchedPart,
    told: FailureNotice,
    notice: FailureNotice,
    kind: NotificationKind | None,
    event_at: datetime,
    now: datetime,
) -> bool:
    """Write ``notice`` as the last announcement about ``part`` and queue ``kind``, if any, in one transaction.

    As ``MicIncidentTracker._notify``: the row is read again inside the transaction, only the one field is written, and
    a failure is not told if the service ended or the camera failure was accepted meanwhile. A return is told anyway.
    """
    field = _field(part)
    with transaction.atomic():
        fresh = ModeState.load()
        refused = notice != FailureNotice.NONE and (
            fresh.service == Service.NONE or (part == WatchedPart.CAMERA and fresh.camera_failure_accepted)
        )
        if getattr(fresh, field) != told or refused:
            setattr(row, field, getattr(fresh, field))
            return False
        setattr(fresh, field, notice.value)
        fresh.save(update_fields=[field, "updated_at"])
        if kind is not None:
            enqueue(kind, event_at, now=now)
    setattr(row, field, notice.value)
    return True
