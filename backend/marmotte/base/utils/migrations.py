"""Check that the database is up to date with the migrations of the code, before a service uses it.

``manage.py migrate`` is the only thing that changes the schema, and nothing runs it for the services that are not the
web one (``marmotte-detection``, ``marmotte-notifications``). Started on a database that lacks a migration, they would
fail at their first query, every time one of them runs: for the detection, an alert would be written nowhere. So they
refuse to start instead, with a message that says what to run.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader

REMOVED_APPLICATIONS: frozenset[str] = frozenset()
"""Labels of the applications with migrations that the code once had: add the label when one is removed, or its rows
make every existing database look newer than the code, and the update is refused."""


class PendingMigrationsError(RuntimeError):
    """The database lacks migrations of the code: ``manage.py migrate`` has to run before the service starts."""


def pending_migrations() -> list[str]:
    """Return the migrations of the code that the database has not applied, as ``app.name``, in the order they run.

    A migration that the database has and the code does not (an older version of the code) is not reported.
    """
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f"{migration.app_label}.{migration.name}" for migration, _backwards in plan]


def unknown_migrations() -> list[str]:
    """Return the migrations that the database has applied and the code does not have, as ``app.name``: a newer version
    of the code has migrated it.

    A migration replaced by a squash is known only while the squash keeps its ``replaces``, and the replaced files must
    stay too. An application that the code does not have is reported, unless listed in ``REMOVED_APPLICATIONS``.
    """
    loader = MigrationLoader(connection)
    known = set(loader.disk_migrations)
    for migration in loader.disk_migrations.values():
        known.update(migration.replaces)
    return sorted(
        f"{app}.{name}"
        for app, name in loader.applied_migrations
        if app not in REMOVED_APPLICATIONS and (app, name) not in known
    )


def ensure_migrations_applied() -> None:
    """Raise ``PendingMigrationsError`` if the database has migrations to apply; return otherwise."""
    pending = pending_migrations()
    if pending:
        raise PendingMigrationsError(
            f"The database has {len(pending)} migration(s) to apply ({', '.join(pending)}): run `manage.py migrate` "
            "(from backend/, with the same settings), then start the service again."
        )
