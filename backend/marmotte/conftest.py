"""Fixtures shared by every test of the package."""

from pathlib import Path

import pytest
from pytest_django import Settings


@pytest.fixture(autouse=True)
def _isolated_runtime(settings: Settings, tmp_path: Path) -> None:
    """Give each test its own run folder and turn the simulation off: a test never touches the real ``RUN_DIR``."""
    settings.RUN_DIR = tmp_path / "run"
    settings.SIMULATION = False
