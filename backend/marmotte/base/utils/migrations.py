"""Check that the database is up to date with the migrations of the code, before a service uses it.

``manage.py migrate`` is the only thing that changes the schema, and nothing runs it for the services that are not the
web one (``marmotte-detection``, ``marmotte-notifications``). Started on a database that lacks a migration, they would
fail at their first query, every time one of them runs: for the detection, an alert would be written nowhere. So they
refuse to start instead, with a message that says what to run.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor


class PendingMigrationsError(RuntimeError):
    """The database lacks migrations of the code: ``manage.py migrate`` has to run before the service starts."""


def pending_migrations() -> list[str]:
    """Return the migrations of the code that the database has not applied, as ``app.name``, in the order they run.

    A migration that the database has and the code does not (an older version of the code) is not reported.
    """
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    return [f"{migration.app_label}.{migration.name}" for migration, _backwards in plan]


def ensure_migrations_applied() -> None:
    """Raise ``PendingMigrationsError`` if the database has migrations to apply; return otherwise."""
    pending = pending_migrations()
    if pending:
        raise PendingMigrationsError(
            f"The database has {len(pending)} migration(s) to apply ({', '.join(pending)}): run `manage.py migrate` "
            "(from backend/, with the same settings), then start the service again."
        )
