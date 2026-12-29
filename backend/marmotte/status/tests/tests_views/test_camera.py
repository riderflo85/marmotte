import pytest
from django.test import Client

from marmotte.common.enums import CameraStatus
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import set_mode_state
from marmotte.status.tests.fakes import FakeCameraProbe
from marmotte.status.tests.fakes import install_runtime


@pytest.fixture
def camera() -> FakeCameraProbe:
    """The camera of the test, working, and the runtime of the web service that uses it."""
    camera = FakeCameraProbe()
    install_runtime(camera=camera)
    return camera


@pytest.mark.django_db
class TestCameraView:
    def test_accept_failed_camera(self, phone_client: Client, camera: FakeCameraProbe) -> None:
        """POST /api/camera/accept-failure accepts the failure of a failed camera and gives the state."""
        # GIVEN
        set_mode_state()
        camera.value = CameraStatus.FAILED
        # WHEN
        response = phone_client.post("/api/camera/accept-failure")
        # THEN
        assert response.status_code == 200
        assert response.json()["camera"] == {
            "status": "failed",
            "failure_accepted": True,
            "day_night": "day",
            "last_image_age_s": None,
        }
        assert ModeState.load().camera_failure_accepted is True

    def test_accept_working_camera_is_409(self, phone_client: Client, camera: FakeCameraProbe) -> None:
        """There is no failure to accept when the camera works: 409, ``camera_not_failed``, nothing written."""
        # GIVEN
        set_mode_state()
        # WHEN
        response = phone_client.post("/api/camera/accept-failure")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "camera_not_failed"
        assert ModeState.load().camera_failure_accepted is False

    def test_accept_standby_camera_is_409(self, phone_client: Client, camera: FakeCameraProbe) -> None:
        """A camera on demand that sleeps has no failure to accept: 409, ``camera_not_failed``, nothing written."""
        # GIVEN
        set_mode_state()
        camera.value = CameraStatus.STANDBY
        # WHEN
        response = phone_client.post("/api/camera/accept-failure")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "camera_not_failed"
        assert ModeState.load().camera_failure_accepted is False
