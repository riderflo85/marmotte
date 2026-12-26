from typing import Any
from typing import Literal

import pytest
from django.test import Client
from pytest_django import Settings

from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.tests.factories import set_mode_state
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.status.tests.fakes import UPTIME_S
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import write_live

JSON = "application/json"
"""Content type of a request with a body."""

SIESTE_RUNNING = {"service": Service.SIESTE, "countdown_ends_at_s": UPTIME_S + 30.0}
"""A Sieste launched, in its countdown."""

SITUATIONS = [
    pytest.param({}, [], [], id="free"),
    pytest.param({"maintenance": True}, [RefusalCode.MAINTENANCE], [RefusalCode.MAINTENANCE], id="maintenance"),
    pytest.param(SIESTE_RUNNING, [RefusalCode.ALREADY_RUNNING], [], id="sieste_running"),
    pytest.param({"service": Service.SILENT}, [], [RefusalCode.ALREADY_RUNNING], id="silent_running"),
    pytest.param({"setup_wifi": True}, [RefusalCode.SETUP_NETWORK], [], id="setup_wifi"),
    pytest.param({"micro_works": False}, [RefusalCode.MIC_NOT_OK], [], id="dead_micro"),
    pytest.param({"recipient": "none"}, [RefusalCode.NO_RECIPIENT], [RefusalCode.NO_RECIPIENT], id="no_recipient"),
    pytest.param(
        {"recipient": "invalid"},
        [RefusalCode.NO_VALID_RECIPIENT],
        [RefusalCode.NO_VALID_RECIPIENT],
        id="no_valid_recipient",
    ),
    pytest.param(
        {"micro_works": False, "recipient": "none"},
        [RefusalCode.MIC_NOT_OK, RefusalCode.NO_RECIPIENT],
        [RefusalCode.NO_RECIPIENT],
        id="dead_micro_and_no_recipient",
    ),
    pytest.param(
        {"maintenance": True, "recipient": "none"},
        [RefusalCode.MAINTENANCE, RefusalCode.NO_RECIPIENT],
        [RefusalCode.MAINTENANCE, RefusalCode.NO_RECIPIENT],
        id="maintenance_and_no_recipient",
    ),
    pytest.param(
        {**SIESTE_RUNNING, "micro_works": False},
        [RefusalCode.ALREADY_RUNNING, RefusalCode.MIC_NOT_OK],
        [],
        id="sieste_running_and_dead_micro",
    ),
    pytest.param(
        {"service": Service.SILENT, "recipient": "none"},
        [RefusalCode.NO_RECIPIENT],
        [RefusalCode.ALREADY_RUNNING, RefusalCode.NO_RECIPIENT],
        id="silent_running_and_no_recipient",
    ),
]
"""Situations of the babyphone, with why the Sieste and the silent watch are blocked in each, in the order checked."""


def _arrange(
    settings: Settings,
    *,
    service: Service = Service.NONE,
    countdown_ends_at_s: float | None = None,
    maintenance: bool = False,
    micro_works: bool = True,
    recipient: Literal["valid", "invalid", "none"] = "valid",
    setup_wifi: bool = False,
) -> None:
    """Put the babyphone in a situation: what was launched, an update or not, a micro that hears or not, a recipient."""
    install_runtime(network=FakeProbe(link=NetworkLink.SETUP) if setup_wifi else None)
    set_mode_state(service, countdown_ends_at_s=countdown_ends_at_s, maintenance=maintenance)
    write_live(settings.RUN_DIR, make_live(UPTIME_S, mic_silent=not micro_works))
    if recipient != "none":
        phone = make_phone("iPhone")
        if recipient == "invalid":
            PushSubscription.objects.filter(phone=phone).update(invalid_at="2026-11-30T14:32:00Z", invalid_reason="410")


@pytest.mark.django_db
class TestBlockedByMatchesTheLaunches:
    """The state is built by its own rules, which copy the ones of the launches: this keeps the two in step."""

    @pytest.mark.parametrize(("situation", "sieste_blocked_by", "silent_blocked_by"), SITUATIONS)
    def test_sieste(
        self,
        phone_client: Client,
        settings: Settings,
        situation: dict[str, Any],
        sieste_blocked_by: list[RefusalCode],
        silent_blocked_by: list[RefusalCode],
    ) -> None:
        """The state lists the reasons the Sieste is refused for, the first one is the code of the refusal."""
        # GIVEN
        _arrange(settings, **situation)
        # WHEN
        listed = phone_client.get("/api/state").json()["sieste_blocked_by"]
        launch = phone_client.post("/api/modes/sieste", {}, content_type=JSON)
        # THEN
        expected = (409, listed[0]) if listed else (200, None)
        assert listed == sieste_blocked_by
        assert (launch.status_code, launch.json().get("code")) == expected

    @pytest.mark.parametrize(("situation", "sieste_blocked_by", "silent_blocked_by"), SITUATIONS)
    def test_silent(
        self,
        phone_client: Client,
        settings: Settings,
        situation: dict[str, Any],
        sieste_blocked_by: list[RefusalCode],
        silent_blocked_by: list[RefusalCode],
    ) -> None:
        """The state lists the reasons the silent watch is refused for, the first one is the code of the refusal."""
        # GIVEN
        _arrange(settings, **situation)
        # WHEN
        listed = phone_client.get("/api/state").json()["silent_blocked_by"]
        launch = phone_client.post("/api/modes/silent")
        # THEN
        expected = (409, listed[0]) if listed else (200, None)
        assert listed == silent_blocked_by
        assert (launch.status_code, launch.json().get("code")) == expected
