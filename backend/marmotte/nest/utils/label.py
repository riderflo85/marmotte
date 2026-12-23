"""The code of the label stuck on the babyphone: it creates the nest and brings the super admin back.

It is kept in a file of the data folder, not in the database, so that it survives a reset.
"""

import logging

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.contrib.auth.hashers import identify_hasher
from django.contrib.auth.hashers import make_password

from marmotte.common.files import write_private_file
from marmotte.nest.utils.codes import LABEL_CODE_LENGTH
from marmotte.nest.utils.codes import make_code
from marmotte.nest.utils.codes import normalize_code

LABEL_CODE_FILE_NAME = "label_code"
"""Name, in the data folder, of the file that holds the hash of the label code."""

logger = logging.getLogger(__name__)


def create_label_code(*, replace: bool = False) -> str:
    """Draw a new label code, write its hash and return the code, which cannot be read again.

    Raises ``FileExistsError`` if there is already one, unless ``replace``. The file is readable by its owner only and
    is never seen half written.
    """
    path = settings.DATA_DIR / LABEL_CODE_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    code = make_code(LABEL_CODE_LENGTH)
    write_private_file(path, make_password(code).encode(), replace=replace)
    return code


def check_label_code(typed: str) -> bool:
    """Return whether ``typed`` is the label code; ``False``, and a line in the log, without a usable file."""
    try:
        hashed = (settings.DATA_DIR / LABEL_CODE_FILE_NAME).read_text(encoding="utf-8")
        # check_password answers False, without a word, to a hash whose algorithm it cannot read: this raises.
        identify_hasher(hashed)
        return check_password(normalize_code(typed), hashed)
    except FileNotFoundError:
        logger.warning("No label code on this babyphone: create one with `manage.py create_label_code`.")
    except ValueError:
        # A damaged hash, or bytes that are not text. No traceback: it would quote the content of the file.
        logger.error("The label code file is damaged: replace it with `manage.py create_label_code --replace`.")
    return False
