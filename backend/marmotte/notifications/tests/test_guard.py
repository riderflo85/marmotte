import logging

import pytest
from django.db import OperationalError

from marmotte.notifications.utils.guard import guarded

GUARD_LOGGER = "marmotte.test.guard"
"""Logger given to ``guarded`` by its tests."""


class TestGuarded:
    def test_returns_true_when_the_action_succeeds(self, caplog: pytest.LogCaptureFixture) -> None:
        """An action that goes through is run once, nothing is logged, and the guard says it succeeded."""
        # GIVEN
        calls: list[str] = []
        # WHEN
        with caplog.at_level(logging.DEBUG, logger=GUARD_LOGGER):
            succeeded = guarded(logging.getLogger(GUARD_LOGGER), "Step", lambda: calls.append("run"))
        # THEN
        assert succeeded is True
        assert calls == ["run"]
        assert caplog.records == []

    @pytest.mark.parametrize(
        ("error", "level", "message"),
        [
            (OperationalError("database is locked"), logging.WARNING, "Step failed on the database, tried again: "),
            (RuntimeError("unexpected"), logging.ERROR, "Step failed, tried again"),
        ],
    )
    def test_logs_a_failure_instead_of_raising_it(
        self, error: Exception, level: int, message: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A database error is a warning without its traceback; any other error is an error with its traceback."""

        # GIVEN
        def fails() -> None:
            raise error

        # WHEN
        with caplog.at_level(logging.WARNING, logger=GUARD_LOGGER):
            succeeded = guarded(logging.getLogger(GUARD_LOGGER), "Step", fails)
        # THEN
        [record] = caplog.records
        assert succeeded is False
        assert (record.name, record.levelno, record.exc_info is not None) == (
            GUARD_LOGGER,
            level,
            level == logging.ERROR,
        )
        assert record.getMessage().startswith(message)
        if level == logging.WARNING:
            assert record.getMessage().endswith("database is locked")

    def test_lets_a_stop_through(self) -> None:
        """A ``KeyboardInterrupt`` is not an error of the step: it goes on, so that the program can stop."""

        # GIVEN
        def interrupted() -> None:
            raise KeyboardInterrupt

        # WHEN / THEN
        with pytest.raises(KeyboardInterrupt):
            guarded(logging.getLogger(GUARD_LOGGER), "Step", interrupted)
