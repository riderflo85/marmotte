from urllib.parse import urlsplit

import pytest
import requests

from marmotte.notifications.utils.endpoints import is_push_service_endpoint

ACCEPTED_ENDPOINTS = [
    "https://web.push.apple.com/abc",
    "https://fcm.googleapis.com/fcm/send/abc",
    "https://updates.push.services.mozilla.com/wpush/v2/abc",
    "https://web.push.apple.com:443/abc",
    "https://api.development.push.apple.com/3/device/abc?x=1&y=%2F",
]
"""Addresses of the push services, as the browsers give them."""


class TestIsPushServiceEndpoint:
    @pytest.mark.parametrize("url", ACCEPTED_ENDPOINTS)
    def test_accepts_the_push_services(self, url: str) -> None:
        """The Apple, Google and Mozilla push services are accepted."""
        # WHEN
        result = is_push_service_endpoint(url)
        # THEN
        assert result is True

    @pytest.mark.parametrize(
        "url",
        [
            "http://fcm.googleapis.com/x",
            "https://192.168.1.10/x",
            "https://fcm.googleapis.com:8443/x",
            "https://evil.example/push.apple.com",
            "https://push.apple.com.evil.example/x",
            "https://user:secret@fcm.googleapis.com/x",
            "https://evil.example@fcm.googleapis.com/x",
            "https://fcm.googleapis.com.evil.example/x",
            "https://notpush.apple.com/x",
            "https://push.apple.com/x",
            "https://web.push.apple.com.:443/x",
            # An empty label: not a host name (the suffix alone is not an Apple server either).
            "https://.push.apple.com/x",
            "https://a..push.apple.com/x",
            "https://web..push.apple.com/x",
            "https://..push.apple.com/x",
            "https://.fcm.googleapis.com/x",
            "ftp://web.push.apple.com/x",
            "not a url",
            "",
        ],
    )
    def test_refuses_anything_else(self, url: str) -> None:
        """A local address, another host, a clear-text or odd URL is refused (the server would call it, SSRF)."""
        # WHEN
        result = is_push_service_endpoint(url)
        # THEN
        assert result is False

    @pytest.mark.parametrize(
        "url",
        [
            # urlsplit keeps the backslash in the host, requests ends the host at it: another server gets the call.
            "https://evil.example\\.push.apple.com/x",
            "https://127.0.0.1\\.push.apple.com/x",
            "https://192.168.1.10\\@web.push.apple.com/x",
            "https://web.push.apple.com/a\\b",
            # A zone identifier or an escape in the host is read differently by each parser.
            "https://[::1%25.push.apple.com]/x",
            "https://[fe80::1%25eth0.push.apple.com]/x",
            "https://evil.example%2f.push.apple.com/x",
            "https://web.push.apple.com%2f@evil.example/x",
            # What is checked is what is stored and sent: no normalisation, so no space, no control character.
            " https://web.push.apple.com/x",
            "https://web.push.apple.com/x ",
            "https://web.push.apple.com/a b",
            "https://web.push.apple.com/x\n",
            "https://web.push.apple.com/\tx",
            "https://web.push.apple.com/é",
            # The browser always gives a lowercase scheme and host.
            "HTTPS://web.push.apple.com/x",
            "https://WEB.PUSH.APPLE.COM/x",
            # An address with no path, query or fragment instead of it, an empty port.
            "https://web.push.apple.com",
            "https://web.push.apple.com?@evil.example/x",
            "https://web.push.apple.com#@evil.example/x",
            "https://web.push.apple.com:/x",
        ],
    )
    def test_refuses_what_parsers_read_differently(self, url: str) -> None:
        """An address that the URL parsers of Python and of requests would read differently is refused."""
        # WHEN
        result = is_push_service_endpoint(url)
        # THEN
        assert result is False

    @pytest.mark.parametrize("url", ACCEPTED_ENDPOINTS)
    def test_requests_calls_the_host_that_was_checked(self, url: str) -> None:
        """For an accepted address, the HTTP client reaches the same host as the check, on the same address."""
        # WHEN
        prepared = requests.Request("POST", url).prepare()
        # THEN
        assert prepared.url == url
        assert urlsplit(prepared.url).hostname == urlsplit(url).hostname
