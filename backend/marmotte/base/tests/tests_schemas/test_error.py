from marmotte.base.schemas import ErrorOut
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
