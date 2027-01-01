import contextlib
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import CommandError
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from marmotte.base.tests.migration_leaf import unapply_leaf_migration
from marmotte.settings.django.paths import BACKEND_DIR


def _manage(database: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run ``manage.py`` in a new process on ``database``, without any .env file."""
    env = {
        **os.environ,
        "MARMOTTE_ENV_FILE": "",
        "MARMOTTE_DATA_DIR": str(database.parent),
        "MARMOTTE_DATABASE_PATH": str(database),
    }
    return subprocess.run(
        [sys.executable, str(BACKEND_DIR / "manage.py"), *args],
        env=env,
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=False,
    )


def _applied_rows(database: Path) -> list[tuple[str, str]]:
    """Return the migrations that ``database`` records as applied."""
    with contextlib.closing(sqlite3.connect(database)) as opened:
        return opened.execute("SELECT app, name FROM django_migrations ORDER BY id").fetchall()


class TestUpgradeDatabaseCommand:
    @pytest.mark.django_db
    def test_newer_database_is_refused_and_left_as_it_is(self) -> None:
        """A database migrated by a newer version is refused, even with migrations of the code still to apply."""
        # GIVEN
        unapply_leaf_migration("phones")
        recorder = MigrationRecorder(connection)
        recorder.record_applied("preferences", "9999_future")
        before = set(recorder.applied_migrations())
        # WHEN / THEN
        with pytest.raises(CommandError, match=r"preferences\.9999_future"):
            call_command("upgrade_database")
        assert set(recorder.applied_migrations()) == before

    def test_unknown_application_is_refused_on_a_database_file(self, tmp_path: Path) -> None:
        """The command exits with an error and changes nothing when a newer version added an application."""
        # GIVEN
        database = tmp_path / "marmotte.sqlite3"
        older = _manage(database, "migrate", "phones")
        assert older.returncode == 0, older.stderr
        with contextlib.closing(sqlite3.connect(database)) as opened, opened:
            opened.execute(
                "INSERT INTO django_migrations (app, name, applied) VALUES (?, ?, CURRENT_TIMESTAMP)",
                ("added_application", "0001_initial"),
            )
        before = _applied_rows(database)
        # WHEN
        result = _manage(database, "upgrade_database")
        # THEN
        assert result.returncode == 1, result.stderr
        assert "added_application.0001_initial" in result.stderr
        assert _applied_rows(database) == before

    def test_missing_migrations_are_applied(self, tmp_path: Path) -> None:
        """A database that lacks migrations, as the one copied from an older image, is migrated."""
        # GIVEN
        database = tmp_path / "marmotte.sqlite3"
        older = _manage(database, "migrate", "phones")
        assert older.returncode == 0, older.stderr
        assert _manage(database, "migrate", "--check").returncode != 0
        # WHEN
        result = _manage(database, "upgrade_database")
        # THEN
        assert result.returncode == 0, result.stderr
        check = _manage(database, "migrate", "--check")
        assert check.returncode == 0, check.stdout + check.stderr
        with contextlib.closing(sqlite3.connect(database)) as opened:
            assert opened.execute("SELECT COUNT(*) FROM phones_phone").fetchone() == (0,)
