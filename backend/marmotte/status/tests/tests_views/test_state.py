import time
from pathlib import Path

import pytest
from django.test import Client
from pytest_django import Settings

from marmotte.__version__ import __version__
from marmotte.common import clock_sync
from marmotte.modes.tests.factories import set_mode_state
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.status.runtime import WebRuntime
from marmotte.status.tests.fakes import UPTIME_S
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.state import build_state

KEPT_FOR_EVER_S = 100.0
"""Added to the clock to date the state of the loop in the future: whatever the speed of the test, it looks recent."""


def _recipient(phone: Phone, receives_alerts: bool, subscription_valid: bool) -> dict[str, object]:
    phone.refresh_from_db()
    return {
        "id": phone.pk,
        "name": phone.name,
        "person_id": phone.person_id,
        "last_seen_at": phone.last_seen_at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "receives_alerts": receives_alerts,
        "subscription_valid": subscription_valid,
    }


@pytest.fixture
def runtime() -> WebRuntime:
    """The runtime of the web service for the test: the boot ``b``, ``UPTIME_S`` seconds after the switch on."""
    return install_runtime()


@pytest.mark.django_db
class TestStateView:
    def test_get_state(
        self,
        phone_client: Client,
        admin_phone: Phone,
        runtime: WebRuntime,
        settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """GET /api/state gives the whole state of the babyphone."""
        # GIVEN
        set_mode_state()
        # A machine without systemd-timesyncd: its clock is taken as set, whatever the one that runs the test.
        monkeypatch.setattr(clock_sync, "TIMESYNC_DIR", tmp_path / "timesync")
        phone = make_phone("iPhone")
        write_live(settings.RUN_DIR, make_live(UPTIME_S))
        # WHEN
        response = phone_client.get("/api/state")
        # THEN
        assert response.status_code == 200
        assert response.json() == {
            "mode": "setup",
            "service": "none",
            "countdown_remaining_s": None,
            "startup_remaining_s": None,
            "mic": {"status": "ok", "level_db": None, "warning": "none"},
            "mic_test": {"state": "idle", "remaining_s": None},
            "camera": {"status": "ok", "failure_accepted": False, "day_night": "day", "last_image_age_s": None},
            "detection": {"status": "unknown", "warning": "none"},
            "sending": {"status": "unknown", "warning": "none"},
            "network": {"status": "ok", "link": "ethernet", "ssid": None, "band": None, "internet_lost": False},
            "certificate": {"expires_in_days": None, "renewal_late": False},
            "climate": {
                "temperature_c": None,
                "temperature_level": None,
                "humidity": None,
                "humidity_level": None,
                "age_s": None,
            },
            "board": {"temperature_c": None, "hot": False},
            "clock_synced": True,
            "last_repaired": None,
            "reboot_allowed": False,
            "recipients": [
                _recipient(admin_phone, False, False),
                _recipient(phone, True, True),
            ],
            "sieste_blocked_by": [],
            "silent_blocked_by": [],
            "version": __version__,
        }

    def test_reads_everything_without_the_loop(self, phone_client: Client, runtime: WebRuntime) -> None:
        """Without a state from the loop, GET /api/state reads everything: the start-up is shown as it is."""
        # GIVEN
        set_mode_state(boot_id="")
        # WHEN
        response = phone_client.get("/api/state")
        # THEN
        assert response.status_code == 200
        assert response.json()["mode"] == "starting"
        assert response.json()["startup_remaining_s"] == 20.0

    def test_shows_an_action_at_once_whatever_the_loop_built(self, phone_client: Client, runtime: WebRuntime) -> None:
        """GET /api/state right after an action shows its result, not the state the loop built just before it."""
        # GIVEN
        set_mode_state()
        make_phone("iPhone")
        runtime.latest_state = build_state(runtime)
        runtime.latest_at_s = time.monotonic() + KEPT_FOR_EVER_S
        # WHEN
        phone_client.post("/api/modes/silent")
        response = phone_client.get("/api/state")
        # THEN
        assert runtime.latest_state.mode == "setup"
        assert response.status_code == 200
        assert response.json()["mode"] == "silent"
