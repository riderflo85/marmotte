import logging
from typing import Any

import pytest
from django.test import Client

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.enums import DayNight
from marmotte.common.enums import Sensitivity
from marmotte.preferences.models import Preferences

LOGGER = "marmotte.preferences"
"""The logger the view writes to, and the ones below it."""

DEFAULTS = {
    "sensitivity": "medium",
    "anti_burst_pause_s": 60,
    "camera_on_demand": False,
    "day_night": "day",
    "temperature_offset_c": 0.0,
    "countdown_s": 30,
}
"""Settings of a new babyphone, as the API gives them."""


@pytest.mark.django_db
class TestPreferencesView:
    def test_get_returns_defaults(self, client: Client) -> None:
        """GET /api/preferences gives the six settings, at their defaults on a new babyphone."""
        # WHEN
        response = client.get("/api/preferences")
        # THEN
        assert response.status_code == 200
        assert response.json() == DEFAULTS

    def test_patch_changes_only_given_fields(self, client: Client) -> None:
        """PATCH changes the given fields, leaves the others as they were, and saves."""
        # WHEN
        response = client.patch("/api/preferences", {"countdown_s": 45}, content_type="application/json")
        # THEN
        assert response.status_code == 200
        assert response.json() == {**DEFAULTS, "countdown_s": 45}
        preferences = Preferences.load()
        assert preferences.countdown_s == 45
        assert preferences.sensitivity == Sensitivity.MEDIUM
        assert preferences.anti_burst_pause_s == 60
        assert preferences.camera_on_demand is False
        assert preferences.day_night == DayNight.DAY
        assert preferences.temperature_offset_c == 0.0

    def test_patch_logs_the_changed_settings(self, client: Client, caplog: pytest.LogCaptureFixture) -> None:
        """A PATCH writes one INFO line with the settings it changed and their new values."""
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            client.patch(
                "/api/preferences", {"sensitivity": "high", "countdown_s": 45}, content_type="application/json"
            )
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Settings changed: sensitivity=high countdown_s=45")]

    def test_patch_that_changes_nothing_logs_nothing(self, client: Client, caplog: pytest.LogCaptureFixture) -> None:
        """An empty PATCH, or one that gives the values the settings already have, writes no line."""
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            client.patch("/api/preferences", {}, content_type="application/json")
            client.patch("/api/preferences", {"countdown_s": 30}, content_type="application/json")
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_refused_patch_logs_nothing(self, client: Client, caplog: pytest.LogCaptureFixture) -> None:
        """A value outside the bounds is refused (422) and writes no line."""
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            response = client.patch("/api/preferences", {"countdown_s": 4}, content_type="application/json")
        # THEN
        assert response.status_code == 422
        assert log_lines(caplog, LOGGER) == []

    def test_patch_keeps_earlier_changes(self, client: Client) -> None:
        """A second PATCH on another field keeps what the first one changed."""
        # GIVEN
        client.patch("/api/preferences", {"sensitivity": "high"}, content_type="application/json")
        # WHEN
        response = client.patch("/api/preferences", {"camera_on_demand": True}, content_type="application/json")
        # THEN
        assert response.json() == {**DEFAULTS, "sensitivity": "high", "camera_on_demand": True}
        assert client.get("/api/preferences").json() == response.json()

    def test_patch_with_nothing_changes_nothing(self, client: Client) -> None:
        """An empty PATCH is accepted and returns the settings as they are."""
        # WHEN
        response = client.patch("/api/preferences", {}, content_type="application/json")
        # THEN
        assert response.status_code == 200
        assert response.json() == DEFAULTS

    @pytest.mark.parametrize(
        "body",
        [
            {"countdown_s": 4},
            {"countdown_s": 301},
            {"anti_burst_pause_s": 29},
            {"anti_burst_pause_s": 601},
            {"temperature_offset_c": -5.1},
            {"temperature_offset_c": 5.1},
            {"sensitivity": "max"},
            {"countdown_s": None},
            {"sensitivity": None},
            {"camera_on_demand": None},
        ],
    )
    def test_patch_rejects_out_of_bounds(self, client: Client, body: dict[str, Any]) -> None:
        """A value outside the bounds, an unknown sensitivity or a null is refused (422) and nothing is saved."""
        # WHEN
        response = client.patch("/api/preferences", body, content_type="application/json")
        # THEN
        assert response.status_code == 422
        assert client.get("/api/preferences").json() == DEFAULTS

    @pytest.mark.parametrize(
        "body",
        [
            {"countdown_s": 5},
            {"countdown_s": 300},
            {"anti_burst_pause_s": 30},
            {"anti_burst_pause_s": 600},
            {"temperature_offset_c": -5.0},
            {"temperature_offset_c": 5.0},
        ],
    )
    def test_patch_accepts_bounds(self, client: Client, body: dict[str, Any]) -> None:
        """The bounds themselves are valid values."""
        # WHEN
        response = client.patch("/api/preferences", body, content_type="application/json")
        # THEN
        assert response.status_code == 200
        assert response.json() == {**DEFAULTS, **body}


@pytest.mark.django_db
class TestPreferencesDayNight:
    def test_default_is_day(self, client: Client) -> None:
        """A new babyphone is on ``day``: the filter is in and the image is in colour."""
        # WHEN
        response = client.get("/api/preferences")
        # THEN
        assert response.status_code == 200
        assert response.json()["day_night"] == "day"

    def test_patch_night(self, client: Client) -> None:
        """PATCH ``night`` is saved and given back, and the other settings keep their value."""
        # WHEN
        response = client.patch("/api/preferences", {"day_night": "night"}, content_type="application/json")
        # THEN
        assert response.status_code == 200
        assert response.json() == {**DEFAULTS, "day_night": "night"}
        assert Preferences.load().day_night == DayNight.NIGHT
        assert client.get("/api/preferences").json()["day_night"] == "night"

    def test_patch_logs_the_new_position(self, client: Client, caplog: pytest.LogCaptureFixture) -> None:
        """The choice of the parents is one INFO line like the other settings; the same choice again writes none."""
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            client.patch("/api/preferences", {"day_night": "night"}, content_type="application/json")
            client.patch("/api/preferences", {"day_night": "night"}, content_type="application/json")
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Settings changed: day_night=night")]

    def test_patch_unknown_value_is_422(self, client: Client) -> None:
        """A position that is not ``day`` or ``night`` (``auto`` is for a later version) is refused, nothing saved."""
        # WHEN
        response = client.patch("/api/preferences", {"day_night": "auto"}, content_type="application/json")
        # THEN
        assert response.status_code == 422
        assert client.get("/api/preferences").json() == DEFAULTS

    def test_patch_null_is_422(self, client: Client) -> None:
        """A ``null`` is refused: the column accepts none, leaving the field out keeps its value."""
        # GIVEN
        client.patch("/api/preferences", {"day_night": "night"}, content_type="application/json")
        # WHEN
        response = client.patch("/api/preferences", {"day_night": None}, content_type="application/json")
        # THEN
        assert response.status_code == 422
        assert client.get("/api/preferences").json()["day_night"] == "night"
