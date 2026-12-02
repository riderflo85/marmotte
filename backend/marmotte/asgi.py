"""ASGI entry point, served by Uvicorn: ``uvicorn marmotte.asgi:application``.

Django does not handle the lifespan of the server, so the application wraps it: the loop of the web service starts with
Uvicorn and stops with it (``marmotte/status/utils/loop_task.py``).
"""

from django.core.asgi import get_asgi_application

from marmotte.settings import prepare_environment

prepare_environment()

# Django is set up by get_asgi_application(): the modules that use its settings are imported after it.
django_application = get_asgi_application()

from marmotte.base.utils.lifespan import LifespanApp  # noqa: E402
from marmotte.status.utils.loop_task import start_web_loop  # noqa: E402
from marmotte.status.utils.loop_task import stop_web_loop  # noqa: E402

application = LifespanApp(django_application, start_web_loop, stop_web_loop)
