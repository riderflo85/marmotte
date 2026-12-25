"""The codes typed by the parents and the hashes kept of them (no Django here)."""

import hashlib
import secrets
import unicodedata

CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
"""Signs of the drawn codes: 31 of them, without 0, O, 1, I and L, which are mistaken for one another."""
INVITATION_CODE_LENGTH = 6
"""Signs of an invitation code."""
LABEL_CODE_LENGTH = 10
"""Signs of the code of the label."""
SECURITY_CODE_MIN_LENGTH = 8
"""Shortest security code a super admin may choose."""
SECURITY_CODE_MAX_LENGTH = 128
"""Longest security code, so that hashing it stays cheap enough."""


def make_code(length: int) -> str:
    """Draw a code of ``length`` signs of ``CODE_ALPHABET``."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def normalize_code(typed: str) -> str:
    """Return a drawn code as it was made, whatever the case, spaces and dashes it was typed with."""
    return "".join(typed.split()).replace("-", "").upper()


def hash_token(value: str) -> str:
    """Return the SHA-256 of ``value`` in hexadecimal, for a secret long or short-lived enough to need no slow hash."""
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_name(name: str) -> str:
    """Return the name of a nest or of a person as it is compared: without case, accents or outer spaces."""
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(sign for sign in decomposed if not unicodedata.combining(sign)).casefold().strip()
