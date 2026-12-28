"""Actions of the parents on the modes, and the start-up after a boot.

Each function is one transaction that writes the ``ModeState`` row and queues the notifications together: a mode is
never written without its message, nor a message without its mode. The row is read again inside the transaction, and
the database opens its transactions with ``BEGIN IMMEDIATE`` (settings/django/databases.py), so the mode is computed,
the refusals are checked and the row is written with no other request in between. A refused action raises
``ActionRefused`` before anything is written or queued, and writes nothing in the log: a refusal is an answer, not an
event. An action that succeeded writes one INFO line, after its transaction.
"""

import logging
from datetime import datetime
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import STARTUP_MAX_S
from marmotte.modes.utils.machine import effective_mode
from marmotte.modes.utils.machine import in_service
from marmotte.notifications.utils.queue import enqueue
from marmotte.phones.models import Phone
from marmotte.phones.utils.absence import tell_absent_recipients
from marmotte.phones.utils.recipients import launch_refusal
from marmotte.preferences.models import Preferences

logger = logging.getLogger(__name__)


def _mark_boot_started(state: ModeState, boot: BootReading) -> None:
    """Record that the web service has done the start-up of ``boot``, and begin its incident counts anew.

    A boot already recorded is left as it is, ``mic_failure_notified`` and the announced failures included: they belong
    to incidents of this boot. The caller writes ``state``.
    """
    if state.boot_id != boot.boot_id:
        state.boot_id = boot.boot_id
        state.mic_failure_notified = False
        state.detection_notice = FailureNotice.NONE.value
        state.sending_notice = FailureNotice.NONE.value
        state.camera_notice = FailureNotice.NONE.value


def _tell_start_failure(state: ModeState, mic: MicStatus, detection_failed_at: datetime | None, now: datetime) -> None:
    """Queue the failure that stops the alerts at the start-up, and record it in ``state``: one message for one failure.

    A detection that does not run (``detection_failed_at``) is told alone: the micro cannot be judged without it.
    """
    if detection_failed_at is None:
        enqueue(NotificationKind.MIC_FAILED, now, now=now)
        state.mic_failure_notified = True
    else:
        enqueue(NotificationKind.DETECTION_FAILED, detection_failed_at, now=now)
        state.detection_notice = FailureNotice.FAILED.value


def _refuse_launch(mode: Mode, already_running: tuple[Mode, ...]) -> None:
    """Raise the refusal that applies to a launch in ``mode``, if one does: maintenance, then a mode already running."""
    if mode == Mode.MAINTENANCE:
        raise ActionRefused(RefusalCode.MAINTENANCE, "An update is running.")
    if mode in already_running:
        raise ActionRefused(RefusalCode.ALREADY_RUNNING, f"The babyphone is already in the mode {mode.value}.")


def _refuse_without_recipient() -> None:
    """Raise the refusal for a launch with nobody to tell, if there is one; call it inside the launch transaction."""
    refusal = launch_refusal()
    if refusal is not None:
        raise ActionRefused(refusal, "No phone with a valid subscription receives the alerts.")


def launch_sieste(
    boot: BootReading,
    mic: MicStatus,
    *,
    countdown_s: int | None = None,
    now: datetime | None = None,
    launched_by: Phone | None = None,
    setup_open: bool = False,
) -> ModeState:
    """Launch the Sieste: a countdown, then the alerts; return the row as written.

    ``countdown_s`` is the length of the countdown, the setting of the parents without it (the caller checks the
    range of a given one). « Sieste lancée » is queued with the end of the countdown as its time. Refused, in this
    order: ``MAINTENANCE``, ``ALREADY_RUNNING`` (``countdown`` or ``sieste``), ``SETUP_NETWORK`` (``setup_open``: no
    alert would leave the setup Wi-Fi), ``MIC_NOT_OK`` (``mic`` is not ``ok``), then ``NO_RECIPIENT`` or
    ``NO_VALID_RECIPIENT``. Launching while the mode is ``starting`` is allowed: it does the start-up of this boot
    (``boot_id``, and a new micro incident count). With ``launched_by``, the device that asks, the recipients that
    give no sign of life are told (``tell_absent_recipients``); they refuse nothing.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        state = ModeState.load()
        _refuse_launch(effective_mode(state.snapshot(), boot), (Mode.COUNTDOWN, Mode.SIESTE))
        if setup_open:
            raise ActionRefused(RefusalCode.SETUP_NETWORK, "No alert can leave while the setup Wi-Fi is open.")
        if mic != MicStatus.OK:
            raise ActionRefused(RefusalCode.MIC_NOT_OK, f"The micro is not working ({mic.value}).")
        _refuse_without_recipient()
        length_s: int = Preferences.load().countdown_s if countdown_s is None else countdown_s
        _mark_boot_started(state, boot)
        state.service = Service.SIESTE.value
        state.countdown_s = length_s
        state.countdown_ends_at_s = boot.uptime_s + length_s
        state.save()
        # The text says when the alerts become active: the end of the countdown.
        enqueue(NotificationKind.SIESTE_STARTED, now + timedelta(seconds=length_s), now=now)
        if launched_by is not None:
            tell_absent_recipients(now, launched_by)
    logger.info("Sieste launched: countdown_s=%s ends_at_s=%.1f", length_s, boot.uptime_s + length_s)
    return state


def launch_silent(boot: BootReading, *, now: datetime | None = None) -> ModeState:
    """Launch the silent watch, with no alert; return the row as written.

    It does not depend on the micro: « Micro en panne » is sent by the loop of the web when the micro is not working.
    Refused, in this order: ``MAINTENANCE``, ``ALREADY_RUNNING`` (``silent``), then ``NO_RECIPIENT`` or
    ``NO_VALID_RECIPIENT``. Launching while the mode is ``starting`` is allowed, as for the Sieste.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        state = ModeState.load()
        _refuse_launch(effective_mode(state.snapshot(), boot), (Mode.SILENT,))
        _refuse_without_recipient()
        _mark_boot_started(state, boot)
        state.service = Service.SILENT.value
        state.countdown_ends_at_s = None
        state.save()
        enqueue(NotificationKind.SILENT_STARTED, now, now=now)
    logger.info("Silent watch launched")
    return state


def end_service(boot: BootReading, *, now: datetime | None = None) -> ModeState:
    """End the Sieste or the silent watch, back to the setup, and tell the parents; return the row as written.

    Refused: ``MAINTENANCE``, then ``NOT_IN_SERVICE`` (nothing was launched). A Sieste can be ended during its
    countdown. Ending while the mode is ``starting`` does the start-up of this boot, as a launch does: the parents see
    the setup at once, not after the wait, and ``start_boot`` has nothing left to do.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        state = ModeState.load()
        snapshot = state.snapshot()
        if effective_mode(snapshot, boot) == Mode.MAINTENANCE:
            raise ActionRefused(RefusalCode.MAINTENANCE, "An update is running.")
        if not in_service(snapshot):
            raise ActionRefused(RefusalCode.NOT_IN_SERVICE, "Nothing was launched, so there is nothing to end.")
        kind = NotificationKind.SIESTE_ENDED if snapshot.service == Service.SIESTE else NotificationKind.SILENT_ENDED
        _mark_boot_started(state, boot)
        state.service = Service.NONE.value
        state.countdown_ends_at_s = None
        state.save()
        enqueue(kind, now, now=now)
    logger.info("Service ended: service=%s", snapshot.service.value)
    return state


def start_boot(
    boot: BootReading,
    mic: MicStatus,
    *,
    detection_failed_at: datetime | None = None,
    now: datetime | None = None,
) -> ModeState:
    """Do the start-up of ``boot``: resume the mode in service and tell the parents (D100, D105, D106).

    Nothing is done when the start-up of this boot is already done. Otherwise ``boot_id`` is recorded, the micro
    incident count begins anew, and, by the service kept across the reboot:

    - ``sieste``: the countdown starts again, with the setting as its length, and it ends at most ``STARTUP_MAX_S``
      plus the length of the launch kept in the row after the boot, which is when the detection resumes the Sieste
      alone, so a late web does not put a resumed Sieste back in a countdown. « Babyphone redémarré » is queued with
      the end of the countdown as its time (now if it is over), unless the micro is not ``ok``: then « Micro en
      panne » is queued instead, never an « alertes actives » that would be wrong;
    - ``silent``: « Babyphone démarré en Surveillance », then « Micro en panne » if the micro is not ``ok``;
    - ``none``: nothing to send, the mode becomes the setup.

    « Micro en panne » is recorded in ``mic_failure_notified``, so that the loop of the web does not send it twice.
    ``detection_failed_at`` is ``None`` when the detection runs, else the time its failure started: « Détection en
    panne » then replaces « Micro en panne », whatever ``mic`` says, and is recorded in ``detection_notice``.

    During a maintenance (an update that restarted the Pi) the service is resumed in the row but nothing is queued, not
    even « Micro en panne »: the update owns the moment, and the loop of the web tells a micro still failing.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        state = ModeState.load()
        if state.boot_id == boot.boot_id:
            return state
        _mark_boot_started(state, boot)
        tell_parents = not state.maintenance
        service = Service(state.service)
        match service:
            case Service.SIESTE:
                countdown_s = Preferences.load().countdown_s
                # The cap is the countdown of the launch kept in the row, read before it is overwritten: it is the one
                # the detection used to resume alone (machine.effective_mode), whatever the setting is now.
                ends_at_s = min(boot.uptime_s + countdown_s, STARTUP_MAX_S + state.countdown_s)
                state.countdown_s = countdown_s
                state.countdown_ends_at_s = ends_at_s
                if tell_parents:
                    if mic == MicStatus.OK and detection_failed_at is None:
                        remaining_s = max(0.0, ends_at_s - boot.uptime_s)
                        enqueue(NotificationKind.SIESTE_RESUMED, now + timedelta(seconds=remaining_s), now=now)
                    else:
                        _tell_start_failure(state, mic, detection_failed_at, now)
            case Service.SILENT:
                if tell_parents:
                    enqueue(NotificationKind.SILENT_RESUMED, now, now=now)
                    if mic != MicStatus.OK or detection_failed_at is not None:
                        _tell_start_failure(state, mic, detection_failed_at, now)
            case Service.NONE:
                pass
        state.save()
    # One line for the whole start-up, written once per boot: a boot already done returned above.
    logger.info(
        "Start-up done: service=%s resumed=%s mic=%s maintenance=%s",
        service.value,
        service != Service.NONE,
        mic.value,
        state.maintenance,
    )
    return state


def enter_maintenance(boot: BootReading) -> ModeState:
    """Put the babyphone in maintenance, for an update (lot 11); nothing is queued; return the row as written.

    Refused with ``SIESTE_RUNNING`` as soon as a Sieste is in service (F-53): during its countdown and the Sieste, and
    also while it only awaits its resumption after a reboot (the mode is ``starting``). ``boot`` is the reading of the
    caller, as for the other actions; the refusal does not need it, since the service says it all.
    """
    with transaction.atomic():
        state = ModeState.load()
        if Service(state.service) == Service.SIESTE:
            raise ActionRefused(RefusalCode.SIESTE_RUNNING, "An update cannot start during a Sieste.")
        state.maintenance = True
        state.save()
    logger.info("Maintenance entered")
    return state


def leave_maintenance() -> ModeState:
    """End the maintenance, for the update (lot 11); the service kept is back as it was; return the row as written."""
    with transaction.atomic():
        state = ModeState.load()
        state.maintenance = False
        state.save()
    logger.info("Maintenance left")
    return state
