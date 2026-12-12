"""Write the OpenAPI schema of the API to a file, from which the app generates its typed client."""

import json
from argparse import ArgumentParser
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from marmotte.api import api


class Command(BaseCommand):
    help = "Write the OpenAPI schema of the API (default: frontend/openapi.json)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--output", type=Path, help="file to write instead of frontend/openapi.json")

    def handle(self, *args: object, **options: object) -> None:
        # ``call_command`` passes ``output`` as given (a ``str`` or a ``Path``); the command line gives a ``Path``.
        output = options["output"]
        path = Path(settings.BACKEND_DIR).parent / "frontend" / "openapi.json" if output is None else Path(str(output))
        # Sorted keys and a final newline: the same schema always gives the same bytes, so that CI can diff the file.
        text = json.dumps(api.get_openapi_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        path.write_text(text, encoding="utf-8")
        self.stdout.write(f"Wrote {path}")
