"""Settings for the database: one SQLite file shared by every Marmotte service (web, detection, notifications)."""

from pathlib import Path

from marmotte.settings import get_config_value
from marmotte.settings.project.data import DATA_DIR

# SQLite creates its file, but not the folder that holds it.
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _database_file(value: str) -> Path:
    """The database file, whose folder must exist: made here, a command would work on a new empty database that the
    preparation of the image's database would then take for the right one."""
    path = Path(value)
    if not path.parent.is_dir():
        raise ValueError(f"the folder {path.parent} does not exist or cannot be read")
    return path


# https://docs.djangoproject.com/en/6.0/ref/settings/#databases
# Options: https://docs.djangoproject.com/en/6.0/ref/databases/#sqlite-notes
# ("Database is locked errors", "Setting pragma options").
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        # One file per system image on the Pi: never opened by an older version than the one that migrated it.
        "NAME": get_config_value(
            "MARMOTTE_DATABASE_PATH", default=str(DATA_DIR / "marmotte.sqlite3"), cast=_database_file
        ),
        "OPTIONS": {
            # Wait for the lock (timeout) instead of failing on a read-to-write upgrade.
            "transaction_mode": "IMMEDIATE",
            # Seconds of waiting before "database is locked".
            "timeout": 5,
            # WAL: readers and the writer do not block each other; NORMAL is safe in WAL, and faster.
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
        },
        # A WAL file like production: the in-memory test database locks whole tables between threads.
        "TEST": {"NAME": DATA_DIR / "test-marmotte.sqlite3"},
    }
}
