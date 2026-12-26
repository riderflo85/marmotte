import json
from pathlib import Path

import pytest

from marmotte.network.utils.decide import NetworkMemory
from marmotte.network.utils.memory import NETWORK_MEMORY_FILE_NAME
from marmotte.network.utils.memory import read_memory
from marmotte.network.utils.memory import write_memory

FULL = NetworkMemory("boot", True, 1.0, 2.0, None, True, 3.0)


class TestNetworkMemoryFile:
    def test_what_is_written_is_read(self, tmp_path: Path) -> None:
        """A memory written is read again during the same boot."""
        # GIVEN
        write_memory(tmp_path, FULL)
        # WHEN
        memory = read_memory(tmp_path, "boot")
        # THEN
        assert memory == FULL

    def test_missing_file_gives_a_new_memory(self, tmp_path: Path) -> None:
        """Without a file, the memory is new."""
        # WHEN / THEN
        assert read_memory(tmp_path, "boot") == NetworkMemory("boot")

    def test_another_boot_gives_a_new_memory(self, tmp_path: Path) -> None:
        """The memory of another boot is not used."""
        # GIVEN
        write_memory(tmp_path, FULL)
        # WHEN / THEN
        assert read_memory(tmp_path, "other") == NetworkMemory("other")

    @pytest.mark.parametrize(
        "content",
        [
            "{",
            "[]",
            '{"boot_id": "boot"}',
            json.dumps({**FULL.__dict__, "connected_once": "yes"}),
            json.dumps({**FULL.__dict__, "phase_since_s": None}),
            json.dumps({**FULL.__dict__, "cable_lost_at_s": True}),
        ],
    )
    def test_damaged_file_gives_a_new_memory(self, tmp_path: Path, content: str) -> None:
        """A corrupted file or a field of the wrong type is ignored."""
        # GIVEN
        (tmp_path / NETWORK_MEMORY_FILE_NAME).write_text(content, encoding="utf-8")
        # WHEN / THEN
        assert read_memory(tmp_path, "boot") == NetworkMemory("boot")
