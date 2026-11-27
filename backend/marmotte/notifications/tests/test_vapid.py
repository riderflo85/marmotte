import base64
import os
import stat
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from marmotte.notifications.utils.vapid import VAPID_KEY_FILE
from marmotte.notifications.utils.vapid import VapidKey
from marmotte.notifications.utils.vapid import load_or_create_vapid_key

CONCURRENT_CALLERS = 8
"""Threads that ask for the key at the same time, like services starting together."""


class TestLoadOrCreateVapidKey:
    def test_creates_a_private_key_readable_by_owner_only(self, tmp_path: Path) -> None:
        """The first call writes the private key, mode 600, and returns the public key in base64url."""
        # WHEN
        key = load_or_create_vapid_key(tmp_path)
        # THEN
        assert key.private_key_path == tmp_path / VAPID_KEY_FILE
        assert stat.S_IMODE(key.private_key_path.stat().st_mode) == 0o600
        assert len(key.public_key) == 87
        assert key.public_key.startswith("B")
        assert set(key.public_key) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")

    def test_public_key_is_the_point_of_the_private_key(self, tmp_path: Path) -> None:
        """The public key is the uncompressed P-256 point of the private key written in the file."""
        # GIVEN
        key = load_or_create_vapid_key(tmp_path)
        # WHEN
        private_key = serialization.load_pem_private_key(key.private_key_path.read_bytes(), password=None)
        # THEN
        assert isinstance(private_key, ec.EllipticCurvePrivateKey)
        assert isinstance(private_key.curve, ec.SECP256R1)
        point = private_key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        assert base64.urlsafe_b64decode(key.public_key + "=") == point

    def test_flushes_the_key_then_its_name_to_disk(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The key file, then the folder that names it, reach the disk: a power cut cannot lose the new key."""
        # GIVEN
        synced: list[str] = []
        real_fsync = os.fsync

        def recording_fsync(descriptor: int) -> None:
            synced.append("folder" if stat.S_ISDIR(os.fstat(descriptor).st_mode) else "file")
            real_fsync(descriptor)

        monkeypatch.setattr(os, "fsync", recording_fsync)
        # WHEN
        load_or_create_vapid_key(tmp_path)
        load_or_create_vapid_key(tmp_path)
        # THEN
        assert synced == ["file", "folder"]

    def test_reuses_the_existing_key(self, tmp_path: Path) -> None:
        """A second call reads the key already written instead of making a new one."""
        # GIVEN
        first = load_or_create_vapid_key(tmp_path)
        pem = first.private_key_path.read_bytes()
        # WHEN
        second = load_or_create_vapid_key(tmp_path)
        # THEN
        assert second == first
        assert second.private_key_path.read_bytes() == pem

    def test_concurrent_creation_yields_one_key(self, tmp_path: Path) -> None:
        """Callers racing to create the key all get the same one, and no temporary file is left behind."""
        # GIVEN
        start = threading.Barrier(CONCURRENT_CALLERS)

        def create() -> VapidKey:
            start.wait()
            return load_or_create_vapid_key(tmp_path)

        # WHEN
        with ThreadPoolExecutor(CONCURRENT_CALLERS) as pool:
            keys = list(pool.map(lambda _: create(), range(CONCURRENT_CALLERS)))
        # THEN
        assert len({key.public_key for key in keys}) == 1
        assert list(tmp_path.iterdir()) == [tmp_path / VAPID_KEY_FILE]
