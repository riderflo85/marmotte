import os
import subprocess
import sys
from pathlib import Path

from marmotte.settings.django.paths import BACKEND_DIR

PRINT_SETTINGS = "import django; django.setup(); from django.conf import settings; print(settings.FRONTEND_DIR)"
"""Starts Django, then prints the folder of the built app."""


def _run_django(**changes: str) -> subprocess.CompletedProcess[str]:
    """Run ``PRINT_SETTINGS`` in a new process, without any .env file, with ``changes`` to the test environment."""
    env = {**os.environ, "MARMOTTE_ENV_FILE": "", **changes}
    return subprocess.run([sys.executable, "-c", PRINT_SETTINGS], env=env, capture_output=True, text=True, check=False)


class TestWebappSettings:
    def test_frontend_dir_default(self) -> None:
        """Without MARMOTTE_FRONTEND_DIR, the app is served from frontend/dist, next to backend/."""
        # WHEN
        result = _run_django(MARMOTTE_FRONTEND_DIR="")
        # THEN
        assert result.stdout.strip() == str(BACKEND_DIR.parent / "frontend" / "dist"), result.stderr

    def test_frontend_dir_can_be_set(self, tmp_path: Path) -> None:
        """MARMOTTE_FRONTEND_DIR names another folder, as a path."""
        # WHEN
        result = _run_django(MARMOTTE_FRONTEND_DIR=str(tmp_path))
        # THEN
        assert result.stdout.strip() == str(tmp_path), result.stderr
