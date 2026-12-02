"""Test helper that reads what the code under test wrote in the log."""

import pytest


def log_lines(caplog: pytest.LogCaptureFixture, logger: str) -> list[tuple[int, str]]:
    """Return the level and the message of each record of ``logger`` or of a logger below it, in the order written.

    Records of other loggers (the database, the queue of the notifications…) are left out: a test asks for the lines of
    the module it checks. ``caplog.at_level(…, logger=…)`` must be active for the level it wants to see.
    """
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == logger or record.name.startswith(f"{logger}.")
    ]
