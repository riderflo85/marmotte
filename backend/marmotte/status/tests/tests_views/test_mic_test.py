import pytest
from django.forms.models import model_to_dict
from django.test import Client
from pytest_django import Settings

from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import set_mode_state
from marmotte.status.runtime import WebRuntime
from marmotte.status.tests.fakes import UPTIME_S
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import write_live


@pytest.fixture
def runtime() -> WebRuntime:
    """The runtime of the web service for the test: the boot ``b``, ``UPTIME_S`` seconds after the switch on."""
    return install_runtime()


@pytest.mark.django_db
class TestMicTestView:
    def test_starts_test(self, phone_client: Client, runtime: WebRuntime, settings: Settings) -> None:
        """POST /api/mic-test starts the noise test (202) and gives the state with the test running and the gauge."""
        # GIVEN
        set_mode_state()
        write_live(settings.RUN_DIR, make_live(UPTIME_S, level_db=-45.0))
        # WHEN
        response = phone_client.post("/api/mic-test")
        # THEN
        assert response.status_code == 202
        body = response.json()
        assert body["mic_test"] == {"state": "running", "remaining_s": 5.0}
        assert body["mic"]["level_db"] == -45.0

    def test_second_test_is_409(self, phone_client: Client, runtime: WebRuntime, settings: Settings) -> None:
        """A test asked while another one runs is refused (409, ``test_running``)."""
        # GIVEN
        set_mode_state()
        write_live(settings.RUN_DIR, make_live(UPTIME_S))
        phone_client.post("/api/mic-test")
        # WHEN
        response = phone_client.post("/api/mic-test")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "test_running"

    def test_without_detection_is_503(self, phone_client: Client, runtime: WebRuntime) -> None:
        """Without the detection (no fresh live status) there is nothing to hear: 503, ``detection_unavailable``."""
        # GIVEN
        set_mode_state()
        # WHEN
        response = phone_client.post("/api/mic-test")
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "detection_unavailable"
        assert runtime.tester.state == "idle"

    def test_while_the_detection_is_starting_is_503(
        self, phone_client: Client, runtime: WebRuntime, settings: Settings
    ) -> None:
        """A detection that listens for less than 30 s is not ready: 503, ``detection_starting``, nothing changes."""
        # GIVEN
        set_mode_state()
        write_live(settings.RUN_DIR, make_live(UPTIME_S, listening_s=29.9))
        before = model_to_dict(ModeState.load())
        # WHEN
        response = phone_client.post("/api/mic-test")
        # THEN
        assert response.status_code == 503
        assert response.json()["code"] == "detection_starting"
        assert runtime.tester.state == "idle"
        assert model_to_dict(ModeState.load()) == before
