import os
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_django import Settings

from marmotte.settings.project import runtime

NO_SYSTEM_RUN_DIR = pytest.mark.skipif(
    Path("/run/marmotte").is_dir(), reason="/run/marmotte wins over the defaults on a prepared Pi"
)
"""Skips a test of the defaults used on a machine without the system run folder."""

PRINT_RUNTIME = (
    "import django; django.setup(); from django.conf import settings; print(settings.RUN_DIR, settings.SIMULATION)"
)
"""Starts Django, then prints the run folder and whether the simulation is on."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Run Django in a new process, without any .env file, with ``changes`` to the environment of the tests."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_RUNTIME], env=env, capture_output=True, text=True, check=False)


class TestRuntimeSettings:
    @NO_SYSTEM_RUN_DIR
    def test_run_dir_defaults_to_xdg_runtime_dir(self) -> None:
        """Without MARMOTTE_RUN_DIR, the run folder is "marmotte" in the user's runtime folder."""
        # WHEN
        result = _run_django(MARMOTTE_RUN_DIR="", XDG_RUNTIME_DIR="/x")
        # THEN
        assert result.stdout.split() == ["/x/marmotte", "False"], result.stderr

    @NO_SYSTEM_RUN_DIR
    def test_run_dir_falls_back_to_data_dir(self, tmp_path: Path) -> None:
        """Without MARMOTTE_RUN_DIR nor XDG_RUNTIME_DIR, the run folder is "run" in the data folder."""
        # WHEN
        result = _run_django(MARMOTTE_RUN_DIR="", XDG_RUNTIME_DIR="", MARMOTTE_DATA_DIR=str(tmp_path))
        # THEN
        assert result.stdout.split() == [str(tmp_path / "run"), "False"], result.stderr

    def test_run_dir_is_the_system_one_when_it_exists(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The system run folder, once created, comes before the user's runtime folder."""
        # GIVEN
        monkeypatch.setattr(runtime, "SYSTEM_RUN_DIR", tmp_path)
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/x")
        # WHEN
        run_dir = runtime._default_run_dir()
        # THEN
        assert run_dir == str(tmp_path)

    def test_system_run_dir_is_skipped_when_not_writable(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A system run folder that belongs to another user (the services') is not used."""
        # GIVEN
        system_run_dir = tmp_path / "system"
        system_run_dir.mkdir(mode=0o500)
        monkeypatch.setattr(runtime, "SYSTEM_RUN_DIR", system_run_dir)
        monkeypatch.setenv("XDG_RUNTIME_DIR", "/x")
        # WHEN
        run_dir = runtime._default_run_dir()
        # THEN
        assert run_dir == "/x/marmotte"

    def test_run_dir_from_the_environment_wins(self) -> None:
        """MARMOTTE_RUN_DIR is used instead of the default."""
        # WHEN
        result = _run_django(MARMOTTE_RUN_DIR="/chosen", XDG_RUNTIME_DIR="/x")
        # THEN
        assert result.stdout.split() == ["/chosen", "False"], result.stderr

    def test_simulation_is_off_by_default(self) -> None:
        """Without MARMOTTE_SIMULATION, the simulation is off."""
        # WHEN
        result = _run_django(MARMOTTE_SIMULATION="")
        # THEN
        assert result.stdout.split()[-1] == "False", result.stderr

    def test_simulation_can_be_turned_on(self) -> None:
        """MARMOTTE_SIMULATION=true turns the simulation on."""
        # WHEN
        result = _run_django(MARMOTTE_SIMULATION="true")
        # THEN
        assert result.stdout.split()[-1] == "True", result.stderr


class TestIsolatedRuntime:
    def test_tests_never_use_the_real_run_dir(self, settings: Settings, tmp_path: Path) -> None:
        """The automatic fixture puts the run folder in the test's temporary folder and turns the simulation off."""
        # THEN
        assert tmp_path / "run" == settings.RUN_DIR
        assert settings.SIMULATION is False
