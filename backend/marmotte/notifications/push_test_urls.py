"""Addresses of the Web Push test page, mounted under /push-test/ by marmotte/urls.py.

Always mounted: each view answers 404 itself when the setting ``PUSH_TEST_PAGE`` is off.
"""

from django.urls import URLPattern
from django.urls import path

from marmotte.notifications.views import push_test_index
from marmotte.notifications.views import push_test_manifest
from marmotte.notifications.views import push_test_service_worker

urlpatterns: list[URLPattern] = [
    path("", push_test_index, name="push-test"),
    path("sw.js", push_test_service_worker, name="push-test-service-worker"),
    path("manifest.webmanifest", push_test_manifest, name="push-test-manifest"),
]
