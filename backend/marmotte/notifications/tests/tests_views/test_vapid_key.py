from pathlib import Path

from django.test import Client
from pytest_django import Settings

from marmotte.notifications.utils.vapid import load_or_create_vapid_key


class TestVapidKeyView:
    def test_returns_the_public_key(self, phone_client: Client, settings: Settings, tmp_path: Path) -> None:
        """GET /api/notifications/vapid-key gives the public key the phones subscribe with."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        # WHEN
        response = phone_client.get("/api/notifications/vapid-key")
        # THEN
        assert response.status_code == 200
        assert response.json() == {"public_key": load_or_create_vapid_key(tmp_path).public_key}

    def test_creates_the_key_on_first_use(self, phone_client: Client, settings: Settings, tmp_path: Path) -> None:
        """The first request writes the private key in the data folder, and the next ones return the same public key."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        # WHEN
        first = phone_client.get("/api/notifications/vapid-key")
        second = phone_client.get("/api/notifications/vapid-key")
        # THEN
        assert (tmp_path / "vapid_private.pem").is_file()
        assert first.json() == second.json()
