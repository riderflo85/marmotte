import re

import pytest

from marmotte.base.tests.migration_leaf import unapply_leaf_migration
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
