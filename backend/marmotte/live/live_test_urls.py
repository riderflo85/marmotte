"""Address of the live test page, mounted under /live-test/ by marmotte/urls.py.

Always mounted: the view answers 404 itself when the setting ``LIVE_TEST_PAGE`` is off.
"""

from django.urls import URLPattern
from django.urls import path

from marmotte.live.views import live_test_index

urlpatterns: list[URLPattern] = [
    path("", live_test_index, name="live-test"),
]
