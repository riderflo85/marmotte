from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone
from pytest_django import Settings

from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.status.runtime import WebRuntime
from marmotte.status.tests.fakes import UPTIME_S
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import write_live

JSON = "application/json"
"""Content type of a request with a body."""


@pytest.fixture
def runtime() -> WebRuntime:
    """The runtime of the web service for the test: the boot ``b``, ``UPTIME_S`` seconds after the switch on."""
    return install_runtime()


@pytest.fixture
def recipient() -> Phone:
    """A phone that receives the alerts and has a valid subscription: the babyphone can be launched."""
    return make_phone("iPhone")


@pytest.fixture
def healthy_babyphone(runtime: WebRuntime, recipient: Phone, settings: Settings) -> None:
    """Put the babyphone in setup, with a micro that works and a recipient."""
    set_mode_state()
    write_live(settings.RUN_DIR, make_live(UPTIME_S))


@pytest.mark.django_db
class TestModeViews:
    def test_launch_sieste_returns_countdown(self, phone_client: Client, healthy_babyphone: None) -> None:
        """POST /api/modes/sieste launches the Sieste and gives the state: the countdown of the setting, now running."""
        # WHEN
        response = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        assert response.status_code == 200
        body = response.json()
        assert body["mode"] == "countdown"
        assert body["service"] == "sieste"
        assert body["countdown_remaining_s"] == 30
        assert body["sieste_blocked_by"] == ["already_running"]
        assert ModeState.load().service == Service.SIESTE
        assert queued_kinds() == [NotificationKind.SIESTE_STARTED]

    @pytest.mark.parametrize(("path", "told"), [("/api/modes/sieste", True), ("/api/modes/silent", False)])
    def test_only_the_sieste_tells_of_a_silent_recipient(
        self, phone_client: Client, healthy_babyphone: None, recipient: Phone, path: str, told: bool
    ) -> None:
        """A recipient not seen for over 7 days is told at the launch of the Sieste, not of the silent watch."""
        # GIVEN
        Phone.objects.filter(pk=recipient.pk).update(last_seen_at=timezone.now() - timedelta(days=8))
        make_phone("iPad")
        # WHEN
        response = phone_client.post(path, {}, content_type=JSON)
        # THEN
        assert response.status_code == 200
        assert (NotificationKind.DEVICE_ABSENT in queued_kinds()) is told

    def test_launch_sieste_with_given_countdown(self, phone_client: Client, healthy_babyphone: None) -> None:
        """The countdown of the body replaces the setting for this launch."""
        # WHEN
        response = phone_client.post("/api/modes/sieste", {"countdown_s": 60}, content_type=JSON)
        # THEN
        assert response.status_code == 200
        assert response.json()["countdown_remaining_s"] == 60

    def test_launch_sieste_with_dead_micro_is_409(
        self, phone_client: Client, runtime: WebRuntime, recipient: Phone, settings: Settings
    ) -> None:
        """A micro that hears only silence refuses the Sieste (409, ``mic_not_ok``): nothing is written or queued."""
        # GIVEN
        set_mode_state()
        write_live(settings.RUN_DIR, make_live(UPTIME_S, mic_silent=True))
        # WHEN
        response = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "mic_not_ok"
        assert ModeState.load().service == Service.NONE
        assert Notification.objects.count() == 0

    def test_launch_sieste_after_failed_test_is_409(self, phone_client: Client, healthy_babyphone: None) -> None:
        """A micro that failed the noise test refuses the Sieste even if the detection hears a signal."""
        # GIVEN
        ModeState.objects.update(mic_test_failed=True)
        # WHEN
        response = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "mic_not_ok"

    def test_launch_sieste_without_recipient_is_409(
        self, phone_client: Client, runtime: WebRuntime, settings: Settings
    ) -> None:
        """Nobody to tell refuses the Sieste (409, ``no_recipient``)."""
        # GIVEN
        set_mode_state()
        write_live(settings.RUN_DIR, make_live(UPTIME_S))
        # WHEN
        response = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "no_recipient"

    @pytest.mark.parametrize("countdown_s", [4, 301, 0, -1])
    def test_launch_sieste_rejects_countdown_out_of_bounds(
        self, phone_client: Client, healthy_babyphone: None, countdown_s: int
    ) -> None:
        """A countdown below 5 or above 300 seconds is refused (422) and nothing is launched."""
        # WHEN
        response = phone_client.post("/api/modes/sieste", {"countdown_s": countdown_s}, content_type=JSON)
        # THEN
        assert response.status_code == 422
        assert ModeState.load().service == Service.NONE

    def test_launch_sieste_twice_is_409(self, phone_client: Client, healthy_babyphone: None) -> None:
        """The Sieste launched is not launched again (409, ``already_running``)."""
        # GIVEN
        phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # WHEN
        response = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "already_running"

    def test_launch_during_maintenance_is_409(self, phone_client: Client, healthy_babyphone: None) -> None:
        """An update that is running refuses both launches (409, ``maintenance``)."""
        # GIVEN
        ModeState.objects.update(maintenance=True)
        # WHEN
        sieste = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        silent = phone_client.post("/api/modes/silent")
        # THEN
        assert (sieste.status_code, sieste.json()["code"]) == (409, "maintenance")
        assert (silent.status_code, silent.json()["code"]) == (409, "maintenance")

    def test_silent_then_end(self, phone_client: Client, healthy_babyphone: None) -> None:
        """The silent watch is launched, then ended: the state says so each time, and the parents are told."""
        # WHEN
        launched = phone_client.post("/api/modes/silent")
        ended = phone_client.post("/api/modes/end")
        # THEN
        assert launched.status_code == 200
        assert launched.json()["mode"] == "silent"
        assert launched.json()["service"] == "silent"
        assert launched.json()["silent_blocked_by"] == ["already_running"]
        assert ended.status_code == 200
        assert ended.json()["mode"] == "setup"
        assert ended.json()["service"] == "none"
        assert queued_kinds() == sorted([NotificationKind.SILENT_STARTED, NotificationKind.SILENT_ENDED])

    def test_silent_does_not_need_the_micro(self, phone_client: Client, runtime: WebRuntime, recipient: Phone) -> None:
        """The silent watch is launched without the detection: it does not depend on the micro."""
        # GIVEN
        set_mode_state()
        # WHEN
        response = phone_client.post("/api/modes/silent")
        # THEN
        assert response.status_code == 200
        assert response.json()["mode"] == "silent"

    def test_silent_watch_is_allowed_on_the_setup_wifi(self, phone_client: Client, recipient: Phone) -> None:
        """The setup Wi-Fi refuses the Sieste only: the silent watch is launched."""
        # GIVEN
        install_runtime(network=FakeProbe(ComponentStatus.FAILED, link=NetworkLink.SETUP))
        set_mode_state()
        # WHEN
        response = phone_client.post("/api/modes/silent")
        # THEN
        assert response.status_code == 200
        assert response.json()["mode"] == "silent"

    def test_silent_twice_is_409(self, phone_client: Client, healthy_babyphone: None) -> None:
        """The silent watch launched is not launched again (409, ``already_running``)."""
        # GIVEN
        phone_client.post("/api/modes/silent")
        # WHEN
        response = phone_client.post("/api/modes/silent")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "already_running"

    def test_silent_without_recipient_is_409(self, phone_client: Client, runtime: WebRuntime) -> None:
        """Nobody to tell refuses the silent watch (409, ``no_recipient``)."""
        # GIVEN
        set_mode_state()
        # WHEN
        response = phone_client.post("/api/modes/silent")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "no_recipient"

    def test_end_during_countdown(self, phone_client: Client, healthy_babyphone: None) -> None:
        """A Sieste can be ended during its countdown: the babyphone is back in setup."""
        # GIVEN
        phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # WHEN
        response = phone_client.post("/api/modes/end")
        # THEN
        assert response.status_code == 200
        assert response.json()["mode"] == "setup"
        assert response.json()["countdown_remaining_s"] is None

    def test_end_without_service_is_409(self, phone_client: Client, healthy_babyphone: None) -> None:
        """Nothing launched, nothing to end (409, ``not_in_service``)."""
        # WHEN
        response = phone_client.post("/api/modes/end")
        # THEN
        assert response.status_code == 409
        assert response.json()["code"] == "not_in_service"
