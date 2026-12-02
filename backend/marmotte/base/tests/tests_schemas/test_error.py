from marmotte.base.schemas import ErrorOut
from marmotte.base.schemas import refusal_response
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.enums import RefusalCode


class TestErrorOut:
    def test_from_refusal_keeps_the_code_and_the_detail(self) -> None:
        """The answer of a refused action carries the readable code of the refusal and its detail."""
        # GIVEN
        refusal = ActionRefused(RefusalCode.LAST_RECIPIENT, "this phone is the last recipient")
        # WHEN
        error = ErrorOut.from_refusal(refusal)
        # THEN
        assert error.model_dump() == {"detail": "this phone is the last recipient", "code": "last_recipient"}


class TestRefusalResponse:
    def test_is_the_error_with_the_status_of_the_refusal(self) -> None:
        """A refused action is answered with its ``ErrorOut`` and the status that goes with its code."""
        # GIVEN
        refused = ActionRefused(RefusalCode.MIC_NOT_OK, "the micro is not working")
        unavailable = ActionRefused(RefusalCode.DETECTION_UNAVAILABLE, "the detection is not running")
        # WHEN
        conflict = refusal_response(refused)
        down = refusal_response(unavailable)
        # THEN
        assert conflict.status_code == 409
        assert conflict.value == ErrorOut(detail="the micro is not working", code="mic_not_ok")
        assert down.status_code == 503
        assert down.value == ErrorOut(detail="the detection is not running", code="detection_unavailable")
