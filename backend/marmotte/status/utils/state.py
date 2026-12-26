"""The whole state of the babyphone: what the app shows, and what the event stream pushes."""

import time
from collections.abc import Callable

from marmotte.__version__ import __version__
from marmotte.common.enums import DayNight
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import countdown_remaining_s
from marmotte.modes.utils.machine import effective_mode
from marmotte.modes.utils.machine import startup_remaining_s
from marmotte.naming.utils.certificate import CertificateStatus
from marmotte.phones.models import Phone
from marmotte.phones.schemas import phones_out
from marmotte.phones.utils.recipients import launch_refusal
from marmotte.preferences.models import Preferences
from marmotte.status.runtime import WebRuntime
from marmotte.status.runtime import read_live
from marmotte.status.schemas import CameraOut
from marmotte.status.schemas import CertificateOut
from marmotte.status.schemas import MicOut
from marmotte.status.schemas import MicTestOut
from marmotte.status.schemas import NetworkOut
from marmotte.status.schemas import StateOut
from marmotte.status.utils.mic import mic_status

LATEST_STATE_MAX_AGE_S = 2.0
"""Age from which the state kept by the loop of the web is no longer trusted: the loop builds one every half second, so
an older one means that it is late or stopped."""


def sieste_blocked_by(
    mode: Mode, mic: MicStatus, recipient_refusal: RefusalCode | None, setup_open: bool
) -> list[RefusalCode]:
    """Return every reason the launch of the Sieste would be refused now, in the order ``launch_sieste`` checks them.

    ``recipient_refusal`` is what ``launch_refusal()`` says, ``setup_open`` whether the setup Wi-Fi is open. The list
    is empty when the Sieste can be launched.
    """
    reasons: list[RefusalCode] = []
    if mode == Mode.MAINTENANCE:
        reasons.append(RefusalCode.MAINTENANCE)
    if mode in (Mode.COUNTDOWN, Mode.SIESTE):
        reasons.append(RefusalCode.ALREADY_RUNNING)
    if setup_open:
        reasons.append(RefusalCode.SETUP_NETWORK)
    if mic != MicStatus.OK:
        reasons.append(RefusalCode.MIC_NOT_OK)
    if recipient_refusal is not None:
        reasons.append(recipient_refusal)
    return reasons


def silent_blocked_by(mode: Mode, recipient_refusal: RefusalCode | None) -> list[RefusalCode]:
    """Return every reason the launch of the silent watch would be refused now, in the order ``launch_silent`` checks.

    The micro is not one of them: the silent watch does not depend on it. The list is empty when it can be launched.
    """
    reasons: list[RefusalCode] = []
    if mode == Mode.MAINTENANCE:
        reasons.append(RefusalCode.MAINTENANCE)
    if mode == Mode.SILENT:
        reasons.append(RefusalCode.ALREADY_RUNNING)
    if recipient_refusal is not None:
        reasons.append(recipient_refusal)
    return reasons


def build_state(runtime: WebRuntime) -> StateOut:
    """Read everything and give the state of the babyphone now; it only reads, and writes no file.

    The exceptions are ``ModeState.load()`` and ``Preferences.load()``, which would create their row if it were
    missing (the migration normally creates them). The boot clock is read once, so that the mode and the durations
    agree. The state of the camera and of the network comes from the probes, and the one of the certificate from its
    watcher; the simulated ones may create the simulation file of the run folder, if it is missing.
    """
    boot = runtime.boot_clock.read()
    live = read_live(runtime, boot)
    row = ModeState.load()
    snapshot = row.snapshot()
    mode = effective_mode(snapshot, boot)
    mic = mic_status(live, row.mic_test_failed)
    recipient_refusal = launch_refusal()
    certificate = CertificateStatus() if runtime.certificate_watcher is None else runtime.certificate_watcher.status()
    network = runtime.network.status()
    return StateOut(
        mode=mode,
        service=snapshot.service,
        countdown_remaining_s=countdown_remaining_s(snapshot, boot),
        startup_remaining_s=startup_remaining_s(snapshot, boot),
        mic=MicOut(status=mic, level_db=runtime.tester.level_db(live)),
        mic_test=MicTestOut(state=runtime.tester.state, remaining_s=runtime.tester.remaining_s(boot)),
        camera=CameraOut(
            status=runtime.camera.status(),
            failure_accepted=row.camera_failure_accepted,
            day_night=DayNight(Preferences.load().day_night),
        ),
        network=NetworkOut(status=network.status, link=network.link, ssid=network.ssid, band=network.band),
        certificate=CertificateOut(expires_in_days=certificate.expires_in_days, renewal_late=certificate.renewal_late),
        recipients=phones_out(list(Phone.objects.order_by("id"))),
        sieste_blocked_by=sieste_blocked_by(mode, mic, recipient_refusal, network.link == NetworkLink.SETUP),
        silent_blocked_by=silent_blocked_by(mode, recipient_refusal),
        version=__version__,
    )


def current_state(runtime: WebRuntime, monotonic: Callable[[], float] = time.monotonic) -> StateOut:
    """Return the state the loop of the web built less than ``LATEST_STATE_MAX_AGE_S`` ago, else build one now.

    The state built here is not kept: only the loop writes ``latest_state``. ``monotonic`` is injected for the tests.
    """
    latest_state = runtime.latest_state
    latest_at_s = runtime.latest_at_s
    if latest_state is not None and latest_at_s is not None and monotonic() - latest_at_s < LATEST_STATE_MAX_AGE_S:
        return latest_state
    return build_state(runtime)
