import pytest
from django.test import Client

from marmotte.common.enums import ComponentStatus
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import set_mode_state
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import install_runtime


@pytest.fixture
def camera() -> FakeProbe:
    """The camera of the test, working, and the runtime of the web service that uses it."""
    camera = FakeProbe()
    install_runtime(camera=camera)
    return camera


@pytest.mark.django_db
class TestCameraView:
    def test_accept_failed_camera(self, client: Client, camera: FakeProbe) -> None:
        """POST /api/camera/accept-failure accepts the failure of a failed camera and gives the state."""
        # GIVEN
        set_mode_state()
        camera.value = ComponentStatus.FAILED
        # WHEN
        response = client.post("/api/camera/accept-failure")
        # THEN
        assert response.status_code == 200
        assert response.json()["camera"] == {"status": "failed", "failure_accepted": True}
        assert ModeState.load().camera_failure_accepted is True

    def test_accept_working_camera_is_409(self, client: Client, camera: FakeProbe) -> None:
        """There is no failure to accept when the camera works: 409, ``camera_not_failed``, nothing written."""
        # GIVEN
        set_mode_state()
        # WHEN
        response = client.post("/api/camera/accept-failure")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "camera_not_failed"
        assert ModeState.load().camera_failure_accepted is False
