"""VAPID key of the babyphone (RFC 8292): it signs every push, so that Apple and Google know who sends it.

The private key is created once, on the device, in the data folder, and never changed: a new key would make every
subscription of the phones invalid. It never leaves the device and never goes into the repository.
"""

import base64
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from marmotte.common.files import write_private_file

VAPID_KEY_FILE = "vapid_private.pem"
"""Name of the private key file in the data folder (PEM, PKCS8, readable by its owner only)."""


@dataclass(frozen=True)
class VapidKey:
    """The VAPID key of the babyphone: where its private part is, and its public part for the phones."""

    private_key_path: Path
    """File of the private key, read by the sender."""
    public_key: str
    """Public key given to the phones when they subscribe: uncompressed P-256 point, base64url without ``=``."""


def load_or_create_vapid_key(data_dir: Path) -> VapidKey:
    """Return the VAPID key of ``data_dir``, created there by the first caller.

    The creation is atomic, even between services that start together: the key is written whole in a temporary file
    of the same folder, mode 600, then linked under its final name. The link fails if another caller got there first;
    its key is then read instead. The temporary file is always removed.
    """
    path = data_dir / VAPID_KEY_FILE
    if not path.exists():
        _create(path)
    return VapidKey(private_key_path=path, public_key=_public_key_of(read_private_key(path)))


def read_private_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """Read a VAPID private key from its PEM file; anything but a P-256 key is refused with ``ValueError``."""
    private_key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(private_key.curve, ec.SECP256R1):
        raise ValueError(f"{path} does not hold a P-256 private key")
    return private_key


def _create(path: Path) -> None:
    """Write a new private key at ``path``, unless another caller wrote one first."""
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    try:
        write_private_file(path, pem)
    except FileExistsError:
        # The first caller wins, the others read its key.
        return


def _public_key_of(private_key: ec.EllipticCurvePrivateKey) -> str:
    """Return the public key as the phones expect it: uncompressed point, base64url without ``=``."""
    point = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(point).rstrip(b"=").decode("ascii")
