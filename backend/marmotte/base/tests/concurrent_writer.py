"""Write phones in a loop, as one of the processes sharing the database (test_database.py).

Run: ``python -m marmotte.base.tests.concurrent_writer <count>``.
"""

import sys

import django
from django.db import transaction

from marmotte.settings import prepare_environment


def main(count: int) -> None:
    """Read then write ``count`` times, each time in one transaction."""
    prepare_environment()
    django.setup()
    from marmotte.phones.models import Phone  # The models load only once Django is set up.

    for index in range(count):
        with transaction.atomic():
            # A read first: without IMMEDIATE, its upgrade to a write fails at once when another process wrote.
            Phone.objects.count()
            Phone.objects.create(name=f"Phone {index}")


if __name__ == "__main__":
    main(int(sys.argv[1]))
