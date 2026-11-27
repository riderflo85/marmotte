"""Test double of the push sender: it records each send and answers what the test dictates, without any network."""

import threading
from collections import deque

from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.push import outcome_for_status

BLOCK_TIMEOUT_S = 10.0
"""Longest wait of a blocked send, in seconds: a test that never releases it fails instead of hanging."""


def sent_result() -> SendResult:
    """Return the answer of a push service that took the message (201)."""
    return SendResult(SendOutcome.SENT, 201, None, 0.0)


def status_result(code: int, retry_after_s: float | None = None) -> SendResult:
    """Return the answer of a push service that replied ``code``, with its ``Retry-After`` in seconds if given."""
    outcome = outcome_for_status(code)
    error = "" if outcome == SendOutcome.SENT else f"HTTP {code}"
    return SendResult(outcome, code, retry_after_s, 0.0, error)


class FakePushSender:
    """A ``PushSender`` that answers 201 unless told otherwise, and can hold the sends to one endpoint."""

    sent: list[tuple[PushTarget, PushMessage]]
    """Every send, in the order of the calls; a blocked send is recorded before it waits."""

    def __init__(self) -> None:
        self.sent = []
        self._answers: dict[str, deque[SendResult]] = {}
        self._blocks: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def respond(self, endpoint: str, *results: SendResult) -> None:
        """Answer the next sends to ``endpoint`` with ``results``, in order; then 201 again."""
        with self._lock:
            self._answers.setdefault(endpoint, deque()).extend(results)

    def block(self, endpoint: str) -> threading.Event:
        """Hold every send to ``endpoint`` until the returned event is set."""
        release = threading.Event()
        with self._lock:
            self._blocks[endpoint] = release
        return release

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Record the send, wait if its endpoint is blocked, then give the next dictated answer, or 201."""
        with self._lock:
            self.sent.append((target, message))
            answers = self._answers.get(target.endpoint)
            result = answers.popleft() if answers else sent_result()
            release = self._blocks.get(target.endpoint)
        if release is not None and not release.wait(BLOCK_TIMEOUT_S):
            raise TimeoutError(f"a blocked send was not released within {BLOCK_TIMEOUT_S} s")
        return result
