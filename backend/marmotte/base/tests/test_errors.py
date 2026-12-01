import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode


class TestActionRefused:
    def test_keeps_code_and_detail(self) -> None:
        """The refusal carries its code and its detail, for the API to answer with."""
        # WHEN
        error = ActionRefused(RefusalCode.MIC_NOT_OK, "the micro is not ok")
        # THEN
        assert error.code is RefusalCode.MIC_NOT_OK
        assert error.detail == "the micro is not ok"

    def test_is_an_exception_with_a_readable_message(self) -> None:
        """The refusal can be raised and caught, and says what it is about when printed."""
        # WHEN / THEN
        with pytest.raises(ActionRefused, match=r"^test_running: a test is already running$"):
            raise ActionRefused(RefusalCode.TEST_RUNNING, "a test is already running")
