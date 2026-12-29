"""Command line of the notifications service: `python -m marmotte.notifications`.

Sends the queued notifications until SIGTERM (systemd) or Ctrl+C, then waits for the sends in progress.
The log goes to the error output. systemd is told when the first round is over, then given a sign of life by the loop;
each successful round is written to the run folder, for the web service.
"""

import argparse
import logging
import signal
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import django

from marmotte.__version__ import __version__
from marmotte.common.boot import BootClock
from marmotte.common.boot import make_boot_clock
from marmotte.common.log_limit import LogLimiter
from marmotte.common.round_status import ROUND_STATUS_FILE_NAME
from marmotte.common.round_status import write_round_status
from marmotte.common.service_notify import ServiceNotifier
from marmotte.settings import prepare_environment

STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)
"""Signals that stop the service cleanly: SIGTERM from systemd, SIGINT from Ctrl+C."""

# Named after the package: run with -m, this module is "__main__".
logger = logging.getLogger("marmotte.notifications")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m marmotte.notifications", description=__doc__)
    return parser.parse_args(argv)


def _round_writer(path: Path, boot_clock: BootClock) -> Callable[[], None]:
    """Return what writes the status of a successful round to ``path``.

    A write that fails is logged at most once a minute, never raised: it is also called while sends are in progress.
    """
    log_limiter = LogLimiter()

    def write() -> None:
        try:
            write_round_status(path, boot_clock.read())
        except OSError as error:
            if log_limiter.allow("round_status"):
                logger.warning("Status of the round not written: %s", error)

    return write


def main(argv: list[str] | None = None) -> int:
    _parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    prepare_environment()
    django.setup()
    from django.conf import settings

    # Imported once Django is ready: they load the models.
    from marmotte.base.utils.migrations import PendingMigrationsError
    from marmotte.base.utils.migrations import ensure_migrations_applied
    from marmotte.notifications.service import POLL_INTERVAL_S
    from marmotte.notifications.service import SERVICE_WORKERS
    from marmotte.notifications.service import NotificationService
    from marmotte.notifications.utils.push import PywebpushSender

    sender = PywebpushSender.from_settings()
    try:
        ensure_migrations_applied()
    except PendingMigrationsError as error:
        # Refuse to start: a missing table would fail every round. systemd shows this line, and tries again later.
        logger.error("Notifications service not started: %s", error)
        return 1
    notifier = ServiceNotifier.from_environment()
    boot_clock = make_boot_clock(settings.SIMULATION, settings.RUN_DIR)
    service = NotificationService(
        sender,
        pool=ThreadPoolExecutor(SERVICE_WORKERS, thread_name_prefix="push"),
        on_alive=notifier.alive,
        on_success=_round_writer(settings.RUN_DIR / ROUND_STATUS_FILE_NAME, boot_clock),
        on_ready=notifier.ready,
    )
    stop = threading.Event()
    # The loop runs in its own thread: Python runs the signal handlers in the main thread, between two instructions.
    # Were the loop there, a handler could interrupt stop.wait() while it holds the lock of the event, and stop.set()
    # would then wait for that lock for ever.
    loop = threading.Thread(target=service.run, args=(stop,), name="loop")
    previous_handlers = {number: signal.signal(number, lambda _number, _frame: stop.set()) for number in STOP_SIGNALS}
    try:
        logger.info(
            "Notifications service %s started: %d push threads, a pause of %d ms after each round",
            __version__,
            SERVICE_WORKERS,
            round(POLL_INTERVAL_S * 1000),
        )
        loop.start()
        loop.join()
    finally:
        # As they were: a caller in the same process (the tests) gets its own handlers back.
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
    if not stop.is_set():
        # The loop ended by itself (an error out of reach of its guard): fail, for systemd to restart the service.
        logger.error("Notifications service loop ended without a stop being asked")
        return 1
    logger.info("Notifications service stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
