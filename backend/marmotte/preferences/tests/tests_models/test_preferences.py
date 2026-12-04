import pytest
from django.core.exceptions import ValidationError

from marmotte.common.enums import DayNight
from marmotte.common.enums import Sensitivity
from marmotte.preferences.models import SINGLETON_PK
from marmotte.preferences.models import Preferences


@pytest.mark.django_db
class TestPreferences:
    def test_defaults(self) -> None:
        """The data migration creates the single row, with the default settings."""
        # GIVEN / WHEN
        exists_before_load = Preferences.objects.filter(pk=SINGLETON_PK).exists()
        preferences = Preferences.load()
        # THEN
        # Checked before load(), which would create the row itself: only the migration can have written it.
        assert exists_before_load
        assert preferences.pk == SINGLETON_PK
        assert Preferences.objects.count() == 1
        assert preferences.sensitivity == Sensitivity.MEDIUM
        assert preferences.anti_burst_pause_s == 60
        assert preferences.camera_on_demand is False
        assert preferences.day_night == DayNight.DAY
        assert preferences.temperature_offset_c == 0.0
        assert preferences.countdown_s == 30

    def test_load_returns_the_same_row(self) -> None:
        """Loading twice never creates a second row."""
        # GIVEN
        first = Preferences.load()
        # WHEN
        second = Preferences.load()
        # THEN
        assert first.pk == second.pk
        assert Preferences.objects.count() == 1

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("countdown_s", 4),
            ("countdown_s", 301),
            ("anti_burst_pause_s", 29),
            ("anti_burst_pause_s", 601),
            ("temperature_offset_c", -5.1),
            ("temperature_offset_c", 5.1),
            ("sensitivity", "max"),
            ("day_night", "dusk"),
        ],
    )
    def test_validation_rejects_out_of_bounds(self, field: str, value: object) -> None:
        """A value outside the bounds (or an unknown sensitivity or position) fails the validation of the model."""
        # GIVEN
        preferences = Preferences.load()
        setattr(preferences, field, value)
        # WHEN / THEN
        with pytest.raises(ValidationError) as error:
            preferences.full_clean()
        assert set(error.value.message_dict) == {field}
