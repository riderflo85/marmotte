import pytest

from marmotte.common.enums import Service
from marmotte.modes.models import SINGLETON_PK
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import ModeSnapshot


@pytest.mark.django_db
class TestModeState:
    def test_row_exists_after_migrations(self) -> None:
        """The data migration creates the single row, with nothing in service."""
        # GIVEN / WHEN
        exists_before_load = ModeState.objects.filter(pk=SINGLETON_PK).exists()
        state = ModeState.load()
        # THEN
        # Checked before load(), which would create the row itself: only the migration can have written it.
        assert exists_before_load
        assert state.pk == SINGLETON_PK
        assert ModeState.objects.count() == 1
        assert state.service == Service.NONE
        assert state.countdown_s == 30

    def test_load_returns_the_same_row(self) -> None:
        """Loading twice never creates a second row."""
        # GIVEN
        first = ModeState.load()
        # WHEN
        second = ModeState.load()
        # THEN
        assert first.pk == second.pk
        assert ModeState.objects.count() == 1

    def test_snapshot_copies_fields(self) -> None:
        """The snapshot carries the fields the mode is computed from."""
        # GIVEN
        state = ModeState.load()
        state.service = Service.SIESTE
        state.boot_id = "b2"
        state.countdown_ends_at_s = 100.5
        state.countdown_s = 45
        state.maintenance = True
        state.save()
        # WHEN
        snapshot = ModeState.load().snapshot()
        # THEN
        assert snapshot == ModeSnapshot(
            service=Service.SIESTE, boot_id="b2", countdown_ends_at_s=100.5, countdown_s=45, maintenance=True
        )
