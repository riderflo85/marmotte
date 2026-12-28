"""A pool of threads for the sends of a program that does not keep its database connections."""

from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor

from django.db import connection


class ConnectionClosingPool(ThreadPoolExecutor):
    """A pool whose tasks close the database connection of their thread when done (Django opens one per thread)."""

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        """Submit ``fn``, made to close the connection of its thread once it has run."""

        def closing(*args: P.args, **kwargs: P.kwargs) -> T:
            try:
                return fn(*args, **kwargs)
            finally:
                connection.close()

        return super().submit(closing, *args, **kwargs)
