import json
import re

import pytest
from django.test import Client
from pytest_django import Settings

PAGES = ["/push-test/", "/push-test/sw.js", "/push-test/manifest.webmanifest"]
"""The three addresses of the test page."""


class TestPushTestViews:
    @pytest.mark.parametrize("url", PAGES)
    def test_absent_without_the_setting(self, client: Client, settings: Settings, url: str) -> None:
        """Each address answers 404 with MARMOTTE_PUSH_TEST_PAGE off and 200 with it on: the setting hides it."""
        # WHEN
        settings.PUSH_TEST_PAGE = False
        off = client.get(url)
        settings.PUSH_TEST_PAGE = True
        on = client.get(url)
        # THEN
        assert off.status_code == 404
        assert on.status_code == 200

    def test_served_with_the_setting(self, client: Client, settings: Settings) -> None:
        """With the setting on, each address answers 200 with its content type; the service worker is never cached."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        page = client.get("/push-test/")
        service_worker = client.get("/push-test/sw.js")
        manifest = client.get("/push-test/manifest.webmanifest")
        # THEN
        assert (page.status_code, service_worker.status_code, manifest.status_code) == (200, 200, 200)
        assert page["Content-Type"] == "text/html; charset=utf-8"
        assert service_worker["Content-Type"] == "text/javascript; charset=utf-8"
        assert service_worker["Cache-Control"] == "no-cache"
        assert manifest["Content-Type"] == "application/manifest+json"

    def test_manifest_is_installable(self, client: Client, settings: Settings) -> None:
        """The manifest makes the page an app of the home screen: standalone, scoped to the test page, in French."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        response = client.get("/push-test/manifest.webmanifest")
        # THEN
        manifest = json.loads(response.content)
        assert manifest["name"] == "Marmotte — test des notifications"
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == "/push-test/"
        assert manifest["scope"] == "/push-test/"
        assert manifest["lang"] == "fr"

    def test_service_worker_shows_declarative_payloads(self, client: Client, settings: Settings) -> None:
        """The service worker reads the declarative payload and always shows a notification for it."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        response = client.get("/push-test/sw.js")
        # THEN
        source = response.content.decode()
        assert "web_push" in source
        assert "8030" in source
        assert "showNotification" in source
        assert "notificationclick" in source

    def test_page_links_the_manifest_and_loads_nothing_from_elsewhere(self, client: Client, settings: Settings) -> None:
        """The page is in French, links the manifest and loads no script, style, font or image from another host."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        response = client.get("/push-test/")
        # THEN
        html = response.content.decode()
        assert '<html lang="fr">' in html
        assert '<link rel="manifest" href="/push-test/manifest.webmanifest">' in html
        assert re.findall(r"""(?:src|href|action)\s*=\s*["']?(?:https?:)?//""", html) == []
        assert re.findall(r"""url\(\s*["']?(?:https?:)?//""", html) == []
        assert "@import" not in html

    def test_page_subscribes_in_the_gesture_of_the_tap(self, client: Client, settings: Settings) -> None:
        """The tap asks the permission before any other await, then subscribes; the worker is registered at opening."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        response = client.get("/push-test/")
        # THEN
        html = response.content.decode()
        tap = html[html.index("async function onSubscribeTap") : html.index("async function onSendTestTap")]
        assert tap.index("await ") == tap.index("await Notification.requestPermission(")
        assert tap.index("Notification.requestPermission(") < tap.index("pushManager.subscribe(")
        assert "register(" not in tap
        assert tap.index("if (serviceWorkerFailed)") < tap.index("await ")
        assert ".register(SERVICE_WORKER_URL" in html
        assert "userVisibleOnly: true" in html
        assert "/api/notifications/subscriptions" in html
        assert "/api/notifications/test" in html

    def test_answers_head_but_refuses_other_methods(self, client: Client, settings: Settings) -> None:
        """The pages are read only: HEAD works, POST answers 405."""
        # GIVEN
        settings.PUSH_TEST_PAGE = True
        # WHEN
        head = client.head("/push-test/")
        post = client.post("/push-test/")
        # THEN
        assert head.status_code == 200
        assert post.status_code == 405
