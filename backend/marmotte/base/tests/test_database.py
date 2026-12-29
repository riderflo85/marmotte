import contextlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from django.conf import settings

from marmotte.settings.django.paths import BACKEND_DIR

WRITES_PER_PROCESS = 200
"""Phones written by each concurrent process."""
PROCESS_COUNT = 3
"""Processes writing at the same time: web, detection and notifications."""
WRITERS_TIMEOUT_S = 60
"""Seconds given to the writers before the test fails instead of hanging."""


def _marmotte_env(data_dir: Path) -> dict[str, str]:
    """Return an environment that runs Marmotte in production mode on its own data folder, without any .env file."""
    return {
        **os.environ,
        "MARMOTTE_ENV_FILE": "",
        "MARMOTTE_DATA_DIR": str(data_dir),
        "DJANGO_SETTINGS_MODULE": "marmotte.settings.prod",
    }


class TestDatabaseSettings:
    def test_uses_sqlite_in_wal_with_immediate_transactions(self) -> None:
        """The database is a SQLite file in WAL mode, whose transactions take the write lock when they begin."""
        # WHEN
        database = settings.DATABASES["default"]
        # THEN
        assert database["OPTIONS"] == {
            "transaction_mode": "IMMEDIATE",
            "timeout": 5,
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        }
        # pytest-xdist adds the name of its worker at the end ("_gw0").
        assert "marmotte.sqlite3" in Path(database["NAME"]).name

    def test_creates_the_data_folder(self, tmp_path: Path) -> None:
        """Loading the settings creates the data folder, where SQLite then creates its file."""
        # GIVEN
        data_dir = tmp_path / "data" / "nested"
        # WHEN
        result = subprocess.run(
            [sys.executable, "-c", "import django; django.setup()"],
            env=_marmotte_env(data_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        # THEN
        assert result.returncode == 0, result.stderr
        assert data_dir.is_dir()


class TestConcurrentWriters:
    def test_three_processes_write_without_lock_errors(self, tmp_path: Path) -> None:
        """Three processes that read then write in one transaction wait for each other instead of failing."""
        # GIVEN
        env = _marmotte_env(tmp_path)
        migrate = subprocess.run(
            [sys.executable, str(BACKEND_DIR / "manage.py"), "migrate"],
            env=env,
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        assert migrate.returncode == 0, migrate.stderr
        # WHEN
        writers = [
            subprocess.Popen(
                [sys.executable, "-m", "marmotte.base.tests.concurrent_writer", str(WRITES_PER_PROCESS)],
                env=env,
                cwd=BACKEND_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(PROCESS_COUNT)
        ]
        outputs = [writer.communicate(timeout=WRITERS_TIMEOUT_S) for writer in writers]
        # THEN
        assert [writer.returncode for writer in writers] == [0] * PROCESS_COUNT, [stderr for _, stderr in outputs]
        assert all("database is locked" not in stderr for _, stderr in outputs)
        with contextlib.closing(sqlite3.connect(tmp_path / "marmotte.sqlite3")) as connection:
            assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            assert connection.execute("SELECT COUNT(*) FROM phones_phone").fetchone() == (
                WRITES_PER_PROCESS * PROCESS_COUNT,
            )
