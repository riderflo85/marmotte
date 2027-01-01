import importlib
import re

import pytest
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

from marmotte.base.tests.migration_leaf import unapply_leaf_migration
from marmotte.base.utils import migrations
from marmotte.base.utils.migrations import PendingMigrationsError
from marmotte.base.utils.migrations import ensure_migrations_applied
from marmotte.base.utils.migrations import pending_migrations
from marmotte.base.utils.migrations import unknown_migrations


@pytest.mark.django_db
class TestPendingMigrations:
    def test_none_on_a_migrated_database(self) -> None:
        """The test database is built from the migrations: none is pending."""
        # WHEN
        pending = pending_migrations()
        # THEN
        assert pending == []

    def test_names_a_migration_that_is_not_applied(self) -> None:
        """A migration recorded as not applied is listed as ``app.name``."""
        # GIVEN
        unapplied = unapply_leaf_migration("phones")
        # WHEN
        pending = pending_migrations()
        # THEN
        assert pending == [unapplied]


@pytest.mark.django_db
class TestEnsureMigrationsApplied:
    def test_passes_on_a_migrated_database(self) -> None:
        """With every migration applied, the check returns and the service may start."""
        # WHEN / THEN
        ensure_migrations_applied()

    def test_refuses_a_database_with_pending_migrations(self) -> None:
        """A database behind its code is refused, with an error that names the command that fixes it."""
        # GIVEN
        unapplied = unapply_leaf_migration("notifications")
        # WHEN / THEN
        with pytest.raises(PendingMigrationsError, match=rf"{re.escape(unapplied)}.*manage\.py migrate"):
            ensure_migrations_applied()


@pytest.mark.django_db
class TestUnknownMigrations:
    def test_none_on_a_migrated_database(self) -> None:
        """The test database has only migrations of the code."""
        # WHEN
        unknown = unknown_migrations()
        # THEN
        assert unknown == []

    def test_unknown_migration_is_reported(self) -> None:
        """A migration applied by a newer version of the code is listed as ``app.name``."""
        # GIVEN
        MigrationRecorder(connection).record_applied("preferences", "9999_future")
        # WHEN
        unknown = unknown_migrations()
        # THEN
        assert unknown == ["preferences.9999_future"]

    def test_squashed_migration_is_known(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An applied migration that a squash of the code replaces is not unknown."""
        # GIVEN
        app, name = MigrationLoader(connection).graph.leaf_nodes("preferences")[0]
        migration = importlib.import_module(f"marmotte.{app}.migrations.{name}").Migration
        monkeypatch.setattr(migration, "replaces", [(app, "0000_squashed_away")])
        MigrationRecorder(connection).record_applied(app, "0000_squashed_away")
        # WHEN
        unknown = unknown_migrations()
        # THEN
        assert unknown == []

    def test_unknown_application_is_reported(self) -> None:
        """An application that the code does not have may be one that a newer version added."""
        # GIVEN
        MigrationRecorder(connection).record_applied("added_application", "0001_initial")
        # WHEN
        unknown = unknown_migrations()
        # THEN
        assert unknown == ["added_application.0001_initial"]

    def test_application_removed_from_the_code_is_ignored(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The rows of an application listed as removed do not make the database newer."""
        # GIVEN
        monkeypatch.setattr(migrations, "REMOVED_APPLICATIONS", frozenset({"removed_application"}))
        MigrationRecorder(connection).record_applied("removed_application", "0001_initial")
        # WHEN
        unknown = unknown_migrations()
        # THEN
        assert unknown == []
