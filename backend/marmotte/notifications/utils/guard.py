"""Guard of the steps of a service loop: a step that fails is logged, and the loop goes on."""

import logging
from collections.abc import Callable

from django.db import DatabaseError


def guarded(log: logging.Logger, step: str, action: Callable[[], object]) -> bool:
    """Run ``action``; log its failure by ``log`` instead of raising it, and return whether it succeeded.

    A ``DatabaseError`` is expected now and then (``database is locked``, a full disk): a warning without a traceback,
    which would add nothing. Any other error is a bug: logged with its traceback. ``step`` names the action in the log.
    Only ``Exception`` is caught: a stop asked by a signal still goes through.
    """
    try:
        action()
    except DatabaseError as error:
        log.warning("%s failed on the database, tried again: %s", step, error)
    except Exception:
        log.exception("%s failed, tried again", step)
    else:
        return True
    return False
