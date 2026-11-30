"""Safety net of the alerts (P73): the detection writes each alert to the send queue, and sends it itself if need be.

``emit`` only puts the alert in a queue in memory: the loop of the micro never waits for the database, nor for the
network. A writer thread writes each alert to the send queue of the notifications service, with the identifier of the
alert, then hands it to the fallback thread. Every ``FALLBACK_POLL_S``, that thread claims what the service has left
among the alerts it follows (a delivery due for ``FALLBACK_DELAY``, or a claim older than ten seconds), sends it from a
small pool of threads and records the result; an alert is followed until all its deliveries have ended.

If the database refuses to store an alert, the writer thread hands it to the last resort (``last_resort``), which
sends it from a copy in memory of the subscriptions: the safety net relies on the database, this one does not.

This module imports Django, unlike the rest of the detection: only the command line loads it, and only without
``--print``.
"""

import logging
import queue
import threading
import time
from collections.abc import Callable
from collections.abc import Iterable
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID

from django.db import DatabaseError
from django.db import connection
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.detection.last_resort import LastResort
from marmotte.detection.types import AlertEvent
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.queue import enqueue

logger = logging.getLogger(__name__)

FALLBACK_DELAY = timedelta(seconds=2)
"""How long a delivery is due before the safety net takes it: the service had 2 s to send it, so it is not running."""
FALLBACK_POLL_S = 0.5
"""Pause between two steps of the fallback thread, in seconds."""
ENQUEUE_RETRY_S = 2.0
"""How long a write to the database is tried again, in seconds, before the alert is given up (logged as critical).

A single attempt can itself wait for the lock of another process, up to the SQLite busy timeout (5 s, ``OPTIONS`` of
the database): the delay before giving up can then be about 5 s. Accepted: a lock held that long is abnormal."""
ENQUEUE_PAUSE_S = 0.1
"""Pause between two tries of a write that fails, in seconds."""
DRAIN_TIMEOUT_S = 15.0
"""Longest wait of ``close`` for the alerts to be written and sent, in seconds: enough for a takeover after 10 s.

Only that wait is bounded: ``close`` then joins the threads and the pool, which can take longer (a send under way ends
at the HTTP limits of the sender, a write under way at its retry window)."""
DRAIN_POLL_S = 0.05
"""Pause between two looks of ``close`` at what is left to write and send, in seconds."""
FALLBACK_WORKERS = 2
"""Threads that send at the same time for the safety net: a slow push service holds one of them, not the other."""
THREAD_PREFIX = "queue-sink"
"""Start of the name of every thread of the sink (writer, fallback, senders)."""

_UNFINISHED = (DeliveryStatus.PENDING, DeliveryStatus.SENDING)
"""Statuses of a delivery that is not over; the others (sent, gone, failed, expired) are final."""


class _ConnectionClosingPool(ThreadPoolExecutor):
    """A pool whose tasks close the database connection of their thread when done (Django opens one per thread)."""

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        """Submit ``fn``, made to close the connection of its thread once it has run."""

        def closing(*args: P.args, **kwargs: P.kwargs) -> T:
            try:
                return fn(*args, **kwargs)
            finally:
                connection.close()

        return super().submit(closing, *args, **kwargs)


class QueueSink:
    """An ``AlertSink`` that writes the alerts to the send queue, and sends them itself if the service does not."""

    def __init__(
        self,
        sender: PushSender,
        clock: Clock = timezone.now,
        *,
        enqueue_retry_s: float = ENQUEUE_RETRY_S,
        last_resort: LastResort | None = None,
    ) -> None:
        """``sender`` sends what the safety net takes; ``enqueue_retry_s`` is how long a failing write is tried again.

        ``last_resort`` sends the alerts that the database refuses to store, from memory; without it, such an alert is
        only logged as critical. Nothing runs before ``start``: the methods can then be called one by one, from a
        single thread.
        """
        self._sender = sender
        self._clock = clock
        self._enqueue_retry_s = enqueue_retry_s
        self._last_resort = last_resort
        self._writes: queue.Queue[AlertEvent] = queue.Queue()
        self._tracked: set[UUID] = set()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._pool = _ConnectionClosingPool(FALLBACK_WORKERS, thread_name_prefix=f"{THREAD_PREFIX}-push")
        self._threads: list[threading.Thread] = []
        self._writing: UUID | None = None
        self._closed = False

    @property
    def last_resort(self) -> LastResort | None:
        """The last resort that sends the alerts the database refuses to store, or ``None`` without one."""
        return self._last_resort

    @property
    def tracked(self) -> frozenset[UUID]:
        """The alerts written to the queue whose deliveries are not all over: the ones the safety net follows."""
        with self._lock:
            return frozenset(self._tracked)

    def emit(self, event: AlertEvent) -> None:
        """Hand the alert to the writer thread; never waits for the database nor the network."""
        try:
            self._writes.put_nowait(event)
        except queue.ShutDown:
            # The sink is closed: nothing may stop the loop of the micro, so the alert is only logged.
            logger.error("Alert %s emitted after the sink was closed, dropped", event.id.hex)

    def write_pending(self) -> None:
        """Write every alert waiting in memory to the send queue, and follow it; for use before ``start``.

        Once started, the writer thread does the same, blocking on the queue. A failed write is tried again for
        ``enqueue_retry_s`` (the database may be locked for a moment); an alert still not written then is logged as
        critical, and sent by the last resort if there is one. Never raises.
        """
        while True:
            try:
                event = self._writes.get_nowait()
            except queue.Empty, queue.ShutDown:
                return
            self._write_and_follow(event)

    def fallback_step(self) -> None:
        """Expire what is overdue, send what the service left among the followed alerts, then unfollow the ended ones.

        The safety net takes a delivery due for ``FALLBACK_DELAY`` or more, and a claim of ten seconds or more.
        A delivery past the deadline of its notification and tried three times expires, as in the service: it is never
        sent late.
        """
        tracked = self.tracked
        if not tracked:
            # Nothing to follow: the database is left alone.
            return
        # The service does it when it runs; without it, an alert would be tried again after its deadline, and followed
        # for ever, while the push service is unreachable.
        expire_overdue(self._clock())
        process_due(
            self._sender,
            Claimant.DETECTION,
            self._clock,
            notification_ids=tracked,
            min_due_age=FALLBACK_DELAY,
            pool=self._pool,
        )
        unfinished = set(
            Delivery.objects.filter(notification_id__in=tracked, status__in=_UNFINISHED)
            .values_list("notification_id", flat=True)
            .distinct()
        )
        # An alert without any delivery is over too: nobody is left to send it to.
        with self._lock:
            self._tracked -= tracked - unfinished

    def start(self) -> None:
        """Start the writer thread, which waits on the queue, and the fallback thread, which steps every poll."""
        if self._closed or self._threads:
            raise RuntimeError("The queue sink was already started")
        for target, name in ((self._write_loop, "writer"), (self._fallback_loop, "fallback")):
            thread = threading.Thread(target=target, name=f"{THREAD_PREFIX}-{name}", daemon=True)
            thread.start()
            # Listed once started: an interruption between the two leaves only live threads for ``close`` to join.
            self._threads.append(thread)

    def close(self, timeout_s: float = DRAIN_TIMEOUT_S) -> None:
        """Wait for the alerts to be written and sent, ``timeout_s`` at most, then stop the threads; harmless twice.

        Only the wait for the alerts is bounded by ``timeout_s``. Joining the threads and the pool comes after and can
        take longer: a send under way ends at the HTTP limits of the sender, a write under way at its retry window.
        What is still not sent after the delay stays in the queue: the service sends it when it is back. The sends of
        the last resort are waited for too, while the fallback thread goes on retrying them; nothing keeps them after
        the delay, they are lost with the process. After the delay, the fallback thread finishes its current step,
        which may send several due retries one after the other, each up to the HTTP limits of the sender: the join of
        the threads can last that long, to keep in mind for the stop timeout of systemd (lot 11).
        """
        if self._closed:
            return
        self._closed = True
        try:
            if self._threads:
                self._drain(timeout_s)
        finally:
            # The writer finishes the alerts already queued, then ends; the fallback thread ends after its step.
            self._stop.set()
            self._writes.shutdown()
            for thread in self._threads:
                thread.join()
            self._pool.shutdown(wait=True)
            logger.info("Queue sink closed")

    def _drain(self, timeout_s: float) -> None:
        """Wait until no alert is waiting to be written, none is followed and the last resort has nothing to retry.

        Gives up after ``timeout_s``.
        """
        deadline = time.monotonic() + timeout_s
        while self._writes.unfinished_tasks or self.tracked or self._unsent_from_memory():
            if time.monotonic() >= deadline:
                message = (
                    "Closed before every alert was written and sent. Not written: %s. Written, not sent: %s. "
                    "The notifications service sends what was written when it is back"
                )
                args = [_hex_list(self._unwritten()), _hex_list(self.tracked)]
                from_memory = self._unsent_from_memory()
                if from_memory:
                    # Nobody else knows these alerts: nothing sends them after this.
                    message += ". Sent from memory, not delivered, lost with the process: %s"
                    args.append(_hex_list(from_memory))
                logger.warning(message, *args)
                return
            time.sleep(DRAIN_POLL_S)

    def _unsent_from_memory(self) -> frozenset[UUID]:
        """Return the alerts the last resort still has to send to a phone; none without a last resort."""
        return frozenset() if self._last_resort is None else self._last_resort.pending_alerts

    def _unwritten(self) -> list[UUID]:
        """Return the alerts being written, then those waiting in memory."""
        with self._writes.mutex:
            waiting = [event.id for event in self._writes.queue]
        writing = self._writing
        return waiting if writing is None else [writing, *waiting]

    def _write_loop(self) -> None:
        """Write the alerts as they come, until the queue is shut down and empty."""
        try:
            while True:
                try:
                    event = self._writes.get()
                except queue.ShutDown:
                    return
                self._write_and_follow(event)
        finally:
            connection.close()

    def _fallback_loop(self) -> None:
        """Run a step every ``FALLBACK_POLL_S`` until the stop is asked; a failed step is logged, never fatal.

        Each turn is the step of the safety net, then, with a last resort, its copy and its retries. Each part has its
        own guard: when the database fails, the step of the safety net fails every turn, and the last resort, made for
        that case, must still get its turn.
        """
        try:
            while not self._stop.is_set():
                self._guarded("Fallback step", self.fallback_step)
                if self._last_resort is not None:
                    self._guarded("Last resort refresh", self._last_resort.refresh_if_due)
                    self._guarded("Last resort step", self._last_resort.step)
                self._stop.wait(FALLBACK_POLL_S)
        finally:
            connection.close()

    @staticmethod
    def _guarded(name: str, step: Callable[[], None]) -> None:
        """Run ``step``; a failure is logged as ``name`` failed, never raised."""
        try:
            step()
        except DatabaseError as error:
            # "database is locked", a full disk…: expected now and then, the traceback would add nothing.
            logger.warning("%s failed on the database, tried again: %s", name, error)
        except Exception:
            logger.exception("%s failed, tried again", name)

    def _write_and_follow(self, event: AlertEvent) -> None:
        """Write ``event`` to the send queue and follow it; any failure is logged as critical, never raised."""
        self._writing = event.id
        try:
            self._enqueue_within_window(event)
        except Exception as error:
            # Not only the database's errors: the thread outlives anything, but an alert never vanishes unlogged.
            logger.critical("Alert %s could not be written to the send queue", event.id.hex, exc_info=True)
            self._send_from_memory(event, error)
        else:
            with self._lock:
                self._tracked.add(event.id)
        finally:
            self._writing = None
            # After the alert is followed, or handed over to the last resort: ``_send_from_memory`` returns once the
            # first attempts are made and the retries are listed, so ``close`` never sees the alert in neither state.
            self._writes.task_done()

    def _send_from_memory(self, event: AlertEvent, cause: Exception) -> None:
        """Hand an alert that could not be written to the last resort, if there is one; never raises."""
        if self._last_resort is None:
            return
        try:
            self._last_resort.send(event, cause)
        except Exception:
            logger.exception("Alert %s could not be sent from memory either", event.id.hex)

    def _enqueue_within_window(self, event: AlertEvent) -> None:
        """Write ``event``, again after a failure on the database, until ``enqueue_retry_s`` has passed.

        Raises the last error of the database when the window ends.
        """
        started = time.monotonic()
        deadline = started + self._enqueue_retry_s
        attempts = 0
        while True:
            attempts += 1
            try:
                enqueue(NotificationKind(event.kind.value), event.at, notification_id=event.id)
            except DatabaseError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(ENQUEUE_PAUSE_S)
            else:
                if attempts > 1:
                    logger.warning(
                        "Alert %s written to the send queue after %d attempts in %.1f s: the database was refusing",
                        event.id.hex,
                        attempts,
                        time.monotonic() - started,
                    )
                return


def _hex_list(ids: Iterable[UUID]) -> str:
    """Return the identifiers in hex, sorted and comma separated; ``none`` without any."""
    return ", ".join(sorted(event_id.hex for event_id in ids)) or "none"
