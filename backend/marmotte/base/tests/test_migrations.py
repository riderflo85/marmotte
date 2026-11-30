import pytest
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from marmotte.base.utils.migrations import PendingMigrationsError
from marmotte.base.utils.migrations import ensure_migrations_applied
from marmotte.base.utils.migrations import pending_migrations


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
        MigrationRecorder(connection).record_unapplied("phones", "0001_initial")
        # WHEN
        pending = pending_migrations()
        # THEN
        assert pending == ["phones.0001_initial"]


@pytest.mark.django_db
class TestEnsureMigrationsApplied:
    def test_passes_on_a_migrated_database(self) -> None:
        """With every migration applied, the check returns and the service may start."""
        # WHEN / THEN
        ensure_migrations_applied()

    def test_refuses_a_database_with_pending_migrations(self) -> None:
        """A database behind its code is refused, with an error that names the command that fixes it."""
        # GIVEN
        MigrationRecorder(connection).record_unapplied("notifications", "0001_initial")
        # WHEN / THEN
        with pytest.raises(PendingMigrationsError, match=r"notifications\.0001_initial.*manage\.py migrate"):
            ensure_migrations_applied()
