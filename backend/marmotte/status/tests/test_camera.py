import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import RefusalCode
from marmotte.modes.models import ModeState
from marmotte.status.utils.camera import accept_camera_failure


@pytest.mark.django_db
class TestAcceptCameraFailure:
    def test_failed_camera_is_accepted(self) -> None:
        """A parent can accept the failure of a camera that is failed: the row remembers it."""
        # WHEN
        state = accept_camera_failure(ComponentStatus.FAILED)
        # THEN
        assert state.camera_failure_accepted is True
        assert ModeState.load().camera_failure_accepted is True

    def test_accepting_twice_changes_nothing(self) -> None:
        """Accepting a failure that is already accepted is allowed and leaves it accepted."""
        # GIVEN
        accept_camera_failure(ComponentStatus.FAILED)
        # WHEN
        state = accept_camera_failure(ComponentStatus.FAILED)
        # THEN
        assert state.camera_failure_accepted is True

    @pytest.mark.parametrize("camera", [ComponentStatus.OK, ComponentStatus.UNKNOWN])
    def test_camera_that_is_not_failed_is_refused(self, camera: ComponentStatus) -> None:
        """There is no failure to accept when the camera works or is not known to fail: refused, nothing written."""
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            accept_camera_failure(camera)
        assert refusal.value.code is RefusalCode.CAMERA_NOT_FAILED
        assert ModeState.load().camera_failure_accepted is False
