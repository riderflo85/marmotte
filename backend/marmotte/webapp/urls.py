"""Addresses of the app, mounted at the root by marmotte/urls.py, after every other address.

One pattern takes every address that does not belong to the API, the test pages or the admin: a file of the built
front, or ``index.html`` for a route of the app.
"""

from django.urls import URLPattern
from django.urls import re_path

from marmotte.webapp.views import app_file

urlpatterns: list[URLPattern] = [
    # "api", "push-test", "live-test" and "admin", with or without a final slash, are not routes of the app: without
    # the slash, APPEND_SLASH (CommonMiddleware) sends the test pages to theirs, and /api stays a 404.
    re_path(r"^(?!(?:api|push-test|live-test|admin)(?:/|$)).*$", app_file, name="app-file"),
]
