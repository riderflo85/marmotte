"""Test helper: put a database one migration behind the code, whatever migrations the module has now or gains later."""

from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder


def unapply_leaf_migration(app_label: str) -> str:
    """Record the last migration of ``app_label`` as not applied, and return its name as ``app.name``.

    The last migration (the leaf) is the only one that is reported as pending when it alone is missing: Django skips an
    earlier migration of a module whose leaf is applied. The name is read from the migrations of the code, so a test
    that uses it keeps working when the module gets a new migration.
    """
    app, name = MigrationLoader(connection).graph.leaf_nodes(app_label)[0]
    MigrationRecorder(connection).record_unapplied(app, name)
    return f"{app}.{name}"
