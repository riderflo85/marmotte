from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

SINGLETON_PK = 1
"""Primary key of the only row (the migration does not import the model: it must keep working as the code changes)."""


def create_mode_state(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Create the single row with its default values, so that every service always finds it."""
    mode_state = apps.get_model("modes", "ModeState")
    mode_state.objects.get_or_create(pk=SINGLETON_PK)


def delete_mode_state(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Remove the single row."""
    mode_state = apps.get_model("modes", "ModeState")
    mode_state.objects.filter(pk=SINGLETON_PK).delete()


class Migration(migrations.Migration):
    dependencies = [("modes", "0001_initial")]

    operations = [migrations.RunPython(create_mode_state, delete_mode_state)]
