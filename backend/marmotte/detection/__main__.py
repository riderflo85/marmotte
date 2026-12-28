"""Command line of the detection service: `python -m marmotte.detection --wav FILE` or `--alsa DEVICE`.

By default the alerts go to the send queue of the notifications (`QueueSink`, which sends them itself if the service
does not, P73, and from memory if the database refuses them, D99); the command then needs the Django settings, the
database and the VAPID key. With `--print`, they are printed as JSON lines instead, with no database and no Django.
The stats are logged on the error output every 10 seconds. Ctrl+C or SIGTERM (systemd stop) stops the listening; the
alerts still in the queue are then waited for, 15 seconds at most.

With the database, the detection follows the real mode and the settings of the app (`mode_reader`: a thread reads
them every second, the micro loop only reads what is in memory), and writes its live status to the run folder at every
hop. `--sensitivity` then only serves until the first read of the database works. With `--print`, the mode is fixed to
`sieste`, the sensitivity is the one of `--sensitivity` and no file is written. With `--wav`, `--realtime` reads the
file at the pace of real time, as a micro does (otherwise it goes as fast as the processor allows).

Each hop is also a sign of life for systemd, which restarts a detection that gives none (`service_notify`).
"""

import argparse
import contextlib
import logging
import signal
import sys
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC
from datetime import datetime
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING

from marmotte.common.boot import BootClock
from marmotte.common.boot import make_boot_clock
from marmotte.common.enums import Mode
from marmotte.common.enums import Sensitivity
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.service_notify import ServiceNotifier
from marmotte.detection.audio import AlsaSource
from marmotte.detection.audio import AudioSource
from marmotte.detection.audio import PacedSource
from marmotte.detection.audio import WavFileSource
from marmotte.detection.classifier import YamnetClassifier
from marmotte.detection.live_writer import LiveStatusWriter
from marmotte.detection.mode_reader import ModeReader
from marmotte.detection.mode_reader import current_mode
from marmotte.detection.mode_reader import follow_preferences
from marmotte.detection.mode_reader import load_inputs_from_db
from marmotte.detection.model_files import DEFAULT_MODELS_DIR
from marmotte.detection.model_files import ensure_yamnet
from marmotte.detection.pipeline import DetectionConfig
from marmotte.detection.pipeline import DetectionPipeline
from marmotte.detection.pipeline import PipelineStats
from marmotte.detection.service import run
from marmotte.detection.sinks import AlertSink
from marmotte.detection.sinks import JsonLinesSink

if TYPE_CHECKING:
    # Only for the annotation: the module imports Django, which `--print` must not load.
    from marmotte.detection.queue_sink import QueueSink

STATS_EVERY_S = 10.0
"""Seconds of sound between two stats lines in the log."""

# Named after the package: run with -m, this module is "__main__".
logger = logging.getLogger("marmotte.detection")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m marmotte.detection", description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wav", type=Path, metavar="PATH", help="sound file to read (WAV, FLAC…)")
    source.add_argument("--alsa", metavar="DEVICE", help="ALSA device to listen to (e.g. micro)")
    parser.add_argument("--loop", action="store_true", help="read the sound file again and again")
    parser.add_argument(
        "--realtime", action="store_true", help="read the sound file at the pace of real time, as a micro does"
    )
    parser.add_argument(
        "--print", action="store_true", help="print the alerts as JSON lines instead of queuing them (no database)"
    )
    parser.add_argument(
        "--sensitivity",
        choices=[s.value for s in Sensitivity],
        default=Sensitivity.MEDIUM.value,
        help="used only with --print, or when the settings of the app cannot be read",
    )
    parser.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR, metavar="PATH")
    args = parser.parse_args(argv)
    if args.realtime and not args.wav:
        parser.error("--realtime needs --wav")
    return args


def _queue_sink() -> QueueSink:
    """Build the sink that queues the alerts: set Django up, load the VAPID key and make the real sender.

    The Django imports are here, so that `--print` and the bench never load Django. A wrong configuration (key,
    subject, settings) raises, and a database with migrations to apply stops the program (status 1) after an error in
    the log: the detection must refuse to start, not run without being able to alert.
    """
    import django
    from django.conf import settings

    from marmotte.settings import prepare_environment

    prepare_environment()
    django.setup()
    # Imported once Django is ready: they load the models.
    from marmotte.base.utils.migrations import PendingMigrationsError
    from marmotte.base.utils.migrations import ensure_migrations_applied
    from marmotte.detection.last_resort import LastResort
    from marmotte.detection.queue_sink import QueueSink
    from marmotte.notifications.utils.push import PywebpushSender

    sender = PywebpushSender.from_settings()
    try:
        ensure_migrations_applied()
    except PendingMigrationsError as error:
        logger.error("Detection not started: %s", error)
        raise SystemExit(1) from error
    return QueueSink(sender, last_resort=LastResort(sender, settings.APP_URL))


@contextlib.contextmanager
def _sigterm_as_ctrl_c() -> Generator[None]:
    """Turn SIGTERM into the ``KeyboardInterrupt`` of Ctrl+C while the block runs, then put the old handler back.

    Python runs the handler in the main thread, which reads the micro: the interruption stops that loop, where the
    ``finally`` of ``main`` waits for the queued alerts. Without it, systemd would kill the process at once.
    Must run in the main thread, the only one that may set a signal handler.
    """

    def interrupt(_signal_number: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    previous_handler = signal.signal(signal.SIGTERM, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


@dataclass(frozen=True)
class _DatabaseLink:
    """What the detection plugs in when it runs with the database (without `--print`)."""

    reader: ModeReader
    """Keeps the mode state and the settings of the app in memory (read once, not started yet)."""
    boot_clock: BootClock
    """Clock of the boot: the mode is computed with it, and the live status is dated with it."""
    live_status: LiveStatusWriter
    """Writes the live status of the micro to the run folder, at every hop."""

    def mode(self) -> Mode:
        """The mode now, from what the reader holds in memory and from the boot clock."""
        return current_mode(self.reader, self.boot_clock)


def _link_to_database() -> _DatabaseLink:
    """Make what follows the database: the boot clock, the reader (with its first read) and the live status writer.

    Django must be ready: `_queue_sink` sets it up, and runs first. The reader is not started here: the first read lets
    the pipeline start with the settings of the app, and the thread begins when the loop of the micro does.
    """
    from django.conf import settings

    boot_clock = make_boot_clock(settings.SIMULATION, settings.RUN_DIR)
    reader = ModeReader(load_inputs_from_db)
    reader.refresh()
    live_status = LiveStatusWriter(settings.RUN_DIR / LIVE_STATUS_FILE_NAME, boot_clock)
    return _DatabaseLink(reader, boot_clock, live_status)


def _starting_config(sensitivity: Sensitivity, link: _DatabaseLink | None) -> DetectionConfig:
    """The settings the pipeline starts with: the app's if read, else `--sensitivity` and the default pause."""
    inputs = None if link is None else link.reader.inputs
    if inputs is None:
        return DetectionConfig(sensitivity=sensitivity)
    return DetectionConfig(sensitivity=inputs.sensitivity, pause_s=inputs.pause_s)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    # Built before the model loads: a wrong configuration stops the start-up at once, with its error in view.
    queue_sink = None if args.print else _queue_sink()
    # Django is set up by now (the sink did it): the database can be read, and only the first read waits for it.
    link = None if args.print else _link_to_database()
    config = _starting_config(Sensitivity(args.sensitivity), link)
    pipeline = DetectionPipeline(
        YamnetClassifier(ensure_yamnet(args.models_dir)),
        config,
        (lambda: Mode.SIESTE) if link is None else link.mode,
        lambda: datetime.now(UTC),
    )
    # The micro opens once the model is ready: no sound piles up while it loads.
    source: AudioSource
    if args.wav:
        source = WavFileSource(args.wav, loop=args.loop)
        if args.realtime:
            source = PacedSource(source)
    else:
        source = AlsaSource(args.alsa)
    sink: AlertSink = JsonLinesSink(sys.stdout) if queue_sink is None else queue_sink
    notifier = ServiceNotifier.from_environment()

    def on_hop(stats: PipelineStats) -> None:
        # From the loop of the micro itself: a micro that gives no more sound gets the detection restarted.
        notifier.alive()
        if link is not None:
            link.live_status.on_hop(stats)

    with _sigterm_as_ctrl_c():
        try:
            # Ctrl+C and SIGTERM stop listening without a traceback.
            with contextlib.suppress(KeyboardInterrupt):
                if queue_sink is not None:
                    queue_sink.start()
                try:
                    if link is not None:
                        link.reader.start()
                    notifier.ready()
                    run(
                        source,
                        pipeline,
                        sink,
                        stats_every_s=STATS_EVERY_S,
                        # New settings are applied between two hops, by the loop of the micro itself.
                        before_chunk=None if link is None else follow_preferences(pipeline, link.reader, config),
                        on_hop=on_hop,
                    )
                finally:
                    if link is not None:
                        link.reader.stop()
        finally:
            try:
                # The loop is over: the wait for the last alerts must not be cut by the watchdog.
                notifier.stopping()
                source.close()
            finally:
                if queue_sink is not None:
                    # Waits for the alerts to be written and sent, 15 s at most; a second signal gives up the wait.
                    with contextlib.suppress(KeyboardInterrupt):
                        queue_sink.close()
    logger.info("Detection stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
