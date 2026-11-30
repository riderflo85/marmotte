"""Command line of the notifications service: `python -m marmotte.notifications`.

Sends the queued notifications until SIGTERM (systemd) or Ctrl+C, then waits for the sends in progress.
The log goes to the error output.
"""

import argparse
import logging
import signal
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import django

from marmotte.__version__ import __version__
from marmotte.settings import prepare_environment

STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)
"""Signals that stop the service cleanly: SIGTERM from systemd, SIGINT from Ctrl+C."""

# Named after the package: run with -m, this module is "__main__".
logger = logging.getLogger("marmotte.notifications")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m marmotte.notifications", description=__doc__)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    prepare_environment()
    django.setup()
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
    service = NotificationService(sender, pool=ThreadPoolExecutor(SERVICE_WORKERS, thread_name_prefix="push"))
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
