import os
import subprocess
import sys
from pathlib import Path

from pytest_django import Settings

PRINT_RUNTIME = (
    "import django; django.setup(); from django.conf import settings; print(settings.RUN_DIR, settings.SIMULATION)"
)
"""Starts Django, then prints the run folder and whether the simulation is on."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Run Django in a new process, without any .env file, with ``changes`` to the environment of the tests."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_RUNTIME], env=env, capture_output=True, text=True, check=False)


class TestRuntimeSettings:
    def test_run_dir_defaults_to_xdg_runtime_dir(self) -> None:
        """Without MARMOTTE_RUN_DIR, the run folder is "marmotte" in the user's runtime folder."""
        # WHEN
        result = _run_django(MARMOTTE_RUN_DIR="", XDG_RUNTIME_DIR="/x")
        # THEN
        assert result.stdout.split() == ["/x/marmotte", "False"], result.stderr

    def test_run_dir_falls_back_to_data_dir(self, tmp_path: Path) -> None:
        """Without MARMOTTE_RUN_DIR nor XDG_RUNTIME_DIR, the run folder is "run" in the data folder."""
        # WHEN
        result = _run_django(MARMOTTE_RUN_DIR="", XDG_RUNTIME_DIR="", MARMOTTE_DATA_DIR=str(tmp_path))
        # THEN
        assert result.stdout.split() == [str(tmp_path / "run"), "False"], result.stderr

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
