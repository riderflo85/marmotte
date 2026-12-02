"""Fixtures shared by every test of the package."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_django import Settings

from marmotte.status.runtime import set_runtime


@pytest.fixture(autouse=True)
def _isolated_runtime(settings: Settings, tmp_path: Path) -> None:
    """Give each test its own run folder and turn the simulation off: a test never touches the real ``RUN_DIR``."""
    settings.RUN_DIR = tmp_path / "run"
    settings.SIMULATION = False


@pytest.fixture(autouse=True)
def _fresh_web_runtime() -> Iterator[None]:
    """Forget the runtime of the web service after each test: none leaks its noise test or its clock into another."""
    yield
    set_runtime(None)
