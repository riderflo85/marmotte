"""Settings for the app: the built front, served by Django on the same address as the API."""

from pathlib import Path

from marmotte.settings import get_config_value
from marmotte.settings.django.paths import BACKEND_DIR

# frontend/dist/, filled by "npm run build" (on the Pi, by "just deploy").
FRONTEND_DIR = get_config_value(
    "MARMOTTE_FRONTEND_DIR", default=str(BACKEND_DIR.parent / "frontend" / "dist"), cast=Path
)
"""Folder of the built app (``index.html``, ``assets/``, ``sw.js``, the manifest): what ``marmotte.webapp`` serves."""
