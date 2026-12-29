"""The incidents of the micro: tell the parents of a failure once, and of its end after a lasting recovery."""

import logging
from datetime import datetime

from django.db import transaction

from marmotte.common.boot import BootReading
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.notifications.utils.queue import enqueue
from marmotte.status.utils.mic import is_mic_failure

logger = logging.getLogger(__name__)

MIC_BACK_AFTER_S = 5.0
"""Seconds the micro must be ``ok`` without a break before its return is told, so that a short cut does not ring."""


class MicIncidentTracker:
    """Follows the micro round after round, and queues « Micro en panne » and « Micro rétabli » (D102).

    An incident is a failure that lasts during one boot: ``ModeState.mic_failure_notified`` says that its start was
    told, and lives in the database so that a web service that restarts does not tell it twice. What is only kept here,
    in the memory of the process, is since when the micro has worked without a break: a restart of the web service
    starts that count again, which delays the return by a few seconds at most.
    """

    def __init__(self, back_after_s: float = MIC_BACK_AFTER_S) -> None:
        self._back_after_s = back_after_s
        self._ok_boot_id = ""
        self._ok_since_s: float | None = None

    def step(
        self,
        state: ModeState,
        mode: Mode,
        mic: MicStatus,
        boot: BootReading,
        now: datetime,
        *,
        detection_running: bool,
    ) -> None:
        """Do what one round owes to the micro: ``state`` is the row read at the start of the round, ``mode`` its mode.

        Nothing is queued while the mode is ``starting``, nor before the start-up of this boot is done (the start-up
        tells the failure itself, so that « Micro en panne » never follows « alertes actives »). Nor while the detection
        does not run: its failure is the one to tell, and nothing says that the alerts work. Then:

        - in service, with the micro in failure and the incident not told: « Micro en panne » (time: ``now``);
        - with the incident told and the micro ``ok`` for ``back_after_s`` seconds: « Micro rétabli », with the text of
          the Sieste in ``countdown`` or ``sieste``, the one that says to launch it again otherwise (the silent watch,
          or nothing launched any more: ending the service does not end the incident). It also waits for the end of the
          incident of the detection (``detection_notice``).

        ``state.mic_failure_notified`` follows what was written. Each notification queued writes one line in the log, a
        WARNING for the failure and an INFO for the return; a round that queues nothing writes nothing.
        """
        ok_for_s = self._follow(mic, boot)
        if mode == Mode.STARTING or state.boot_id != boot.boot_id or not detection_running:
            return
        if state.service != Service.NONE and is_mic_failure(mic) and not state.mic_failure_notified:
            if self._notify(state, True, NotificationKind.MIC_FAILED, now):
                logger.warning("Mic failure queued: mic=%s", mic.value)
        elif (
            state.mic_failure_notified
            and state.detection_notice == FailureNotice.NONE
            and ok_for_s >= self._back_after_s
        ):
            sieste_text = mode in (Mode.COUNTDOWN, Mode.SIESTE)
            kind = NotificationKind.MIC_RESTORED if sieste_text else NotificationKind.MIC_RESTORED_SILENT
            if self._notify(state, False, kind, now):
                logger.info("Mic restored queued: text=%s", "sieste" if sieste_text else "silent")

    def _follow(self, mic: MicStatus, boot: BootReading) -> float:
        """Remember since when the micro works without a break; return for how long, in seconds (0 if it does not)."""
        if mic != MicStatus.OK:
            self._ok_since_s = None
            return 0.0
        # The uptime of another boot says nothing about this one: the count begins anew.
        if self._ok_since_s is None or self._ok_boot_id != boot.boot_id:
            self._ok_boot_id = boot.boot_id
            self._ok_since_s = boot.uptime_s
        return boot.uptime_s - self._ok_since_s

    def _notify(self, state: ModeState, notified: bool, kind: NotificationKind, now: datetime) -> bool:
        """Set the flag of the incident to ``notified`` and queue ``kind`` in one transaction, if the flag changes.

        Return whether ``kind`` was queued: the caller writes the line of the log, once the transaction is over.

        The row is read again inside the transaction (SQLite opens it with ``BEGIN IMMEDIATE``), so the same incident
        is never told twice, and only the flag is written: the parents may have launched or ended a mode since the
        start of the round, and that is not written over. A failure is not told if the service ended meanwhile.
        """
        with transaction.atomic():
            row = ModeState.load()
            if row.mic_failure_notified == notified or (notified and row.service == Service.NONE):
                state.mic_failure_notified = row.mic_failure_notified
                return False
            row.mic_failure_notified = notified
            row.save(update_fields=["mic_failure_notified", "updated_at"])
            enqueue(kind, now, now=now)
        state.mic_failure_notified = notified
        return True
