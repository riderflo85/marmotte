"""The real network of the Pi. It only reads and searches: nothing is changed, and no name is printed."""

import asyncio
from pathlib import Path

import pytest

from marmotte.network.utils.command import run_command
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nmcli import NmcliControl

pytestmark = pytest.mark.hardware


class TestRealNetwork:
    def test_reads_searches_and_counts(self, tmp_path: Path) -> None:
        """``read``, ``scan`` and ``phones`` answer."""
        # GIVEN
        control = NmcliControl(run_command, tmp_path)

        async def scenario() -> None:
            # WHEN
            reading = await control.read()
            points = await control.scan(rescan=True)
            phones = await control.phones()
            # THEN
            # Not the reading itself in the message: it holds the name of a real network.
            named = bool(reading.ssid)
            assert named or reading.wifi != WifiState.CONNECTED
            assert all(point.freq_mhz > 0 for point in points)
            assert phones >= 0

        asyncio.run(scenario())
