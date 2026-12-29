import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.base.utils.errors import refusal_status
from marmotte.common.enums import RefusalCode

UNAVAILABLE_CODES = (
    RefusalCode.DETECTION_UNAVAILABLE,
    RefusalCode.DETECTION_STARTING,
    RefusalCode.LIVE_UNAVAILABLE,
    RefusalCode.NETWORK_UNAVAILABLE,
    RefusalCode.REBOOT_UNAVAILABLE,
)
"""The refusals that answer 503: the network, the detection, go2rtc or systemd does not answer (yet)."""
OWN_STATUS_CODES = (
    RefusalCode.NOT_PAIRED,
    RefusalCode.CROSS_SITE,
    RefusalCode.ADMIN_ONLY,
    RefusalCode.TOO_MANY_ATTEMPTS,
    RefusalCode.SETUP_WIFI_CLOSED,
)
"""The refusals about who calls, or how often: 401, 403 and 429."""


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


class TestRefusalStatus:
    @pytest.mark.parametrize(
        ("code", "status"),
        [
            (RefusalCode.NOT_PAIRED, 401),
            (RefusalCode.CROSS_SITE, 403),
            (RefusalCode.ADMIN_ONLY, 403),
            (RefusalCode.TOO_MANY_ATTEMPTS, 429),
            (RefusalCode.SETUP_WIFI_CLOSED, 403),
        ],
    )
    def test_pairing_statuses(self, code: RefusalCode, status: int) -> None:
        """A missing key, a refused caller and too many tries have their own statuses."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(code, "refused")) == status

    def test_unavailable_reboot_is_503(self) -> None:
        """A systemd that does not accept the reboot is a service that does not answer: 503."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(RefusalCode.REBOOT_UNAVAILABLE, "systemd did not accept")) == 503

    def test_missing_detection_is_503(self) -> None:
        """A detection that is not running is a service that does not answer: 503."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(RefusalCode.DETECTION_UNAVAILABLE, "the detection is not running")) == 503

    def test_starting_detection_is_503(self) -> None:
        """A detection that is still starting does not answer yet either: 503, like a detection that is not running."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(RefusalCode.DETECTION_STARTING, "the detection is starting")) == 503

    def test_unavailable_live_is_503(self) -> None:
        """A go2rtc that does not answer the offer of a phone is a service that does not answer: 503."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(RefusalCode.LIVE_UNAVAILABLE, "go2rtc does not answer")) == 503

    def test_unavailable_network_is_503(self) -> None:
        """A NetworkManager that cannot be asked is a service that does not answer: 503."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(RefusalCode.NETWORK_UNAVAILABLE, "nmcli does not answer")) == 503

    @pytest.mark.parametrize("code", [code for code in RefusalCode if code not in UNAVAILABLE_CODES + OWN_STATUS_CODES])
    def test_other_refusals_are_409(self, code: RefusalCode) -> None:
        """Every other refusal is an action that cannot be done in the state of the babyphone: 409."""
        # WHEN / THEN
        assert refusal_status(ActionRefused(code, "refused")) == 409
