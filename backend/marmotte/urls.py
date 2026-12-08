from django.urls import URLPattern
from django.urls import URLResolver
from django.urls import include
from django.urls import path

from marmotte.api import api

urlpatterns: list[URLPattern | URLResolver] = [
    path("api/", api.urls),
    # Always mounted: the views answer 404 themselves unless MARMOTTE_PUSH_TEST_PAGE is on.
    path("push-test/", include("marmotte.notifications.push_test_urls")),
    # Same for the live test page and MARMOTTE_LIVE_TEST_PAGE.
    path("live-test/", include("marmotte.live.live_test_urls")),
    # Last: it takes every other address (a file of the built app, or index.html for a route of the app).
    path("", include("marmotte.webapp.urls")),
]
