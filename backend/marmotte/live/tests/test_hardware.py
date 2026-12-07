"""Tests of the real Pi: the camera, the pin of the IR-cut filter and the go2rtc of ``system/prepare-pi.sh``.

They run on the Pi only (``uv run pytest -m hardware marmotte/live``), once ``just prepare-pi`` has set go2rtc up.
Stop the web first, or leave the camera permanent: with the camera on demand, the watcher of the web removes the
preload that ``test_go2rtc_receives_video`` puts, and the camera can stop under the test.
"""

import asyncio
import contextlib
import subprocess

import pytest

from marmotte.live.tests.pinctrl_state import PinState
from marmotte.live.tests.pinctrl_state import parse_pinctrl_line
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.go2rtc import Go2rtcRefused
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.live.utils.ircut import DAY_COMMAND
from marmotte.live.utils.ircut import IRCUT_GPIO
from marmotte.live.utils.ircut import NIGHT_COMMAND
from marmotte.live.utils.ircut import run_pinctrl

GO2RTC_URL = "http://127.0.0.1:1984"
"""The API of the go2rtc of the Pi. Not ``MARMOTTE_GO2RTC_URL``: the tests set it to an address that refuses."""

VIDEO_POLLS = 30
"""How many times the test asks whether the camera runs, 0.5 s apart (15 s in all), after the preload is put."""

SAMPLE_GAP_S = 2.0
"""Seconds between the two readings of the counter of bytes of the video."""


def _gpio17_state() -> PinState:
    """Return what ``pinctrl get 17`` says of the pin of the IR-cut filter."""
    answer = subprocess.run(
        ["pinctrl", "get", str(IRCUT_GPIO)], check=True, capture_output=True, text=True, timeout=5
    ).stdout
    return parse_pinctrl_line(answer.strip())


async def _wait_for_video(client: Go2rtcClient) -> StreamInfo:
    """Return what go2rtc says of the stream once its video runs, or after ``VIDEO_POLLS`` questions."""
    info = await client.stream()
    for _ in range(VIDEO_POLLS):
        if info.video_running:
            break
        await asyncio.sleep(0.5)
        info = await client.stream()
    return info


async def _video_bytes_two_seconds_apart() -> tuple[int, int]:
    """Preload the stream if it is not, wait for the camera, and read the bytes received twice, 2 s apart.

    The preload is put back as found, so the test leaves go2rtc in the state the web chose (a web that runs with the
    camera on demand may have removed it already: see the docstring of the module).
    """
    client = Go2rtcClient(GO2RTC_URL)
    was_preloaded = await client.preloaded()
    try:
        if not was_preloaded:
            await client.set_preload(True)
        first = (await _wait_for_video(client)).video_bytes
        await asyncio.sleep(SAMPLE_GAP_S)
        second = (await client.stream()).video_bytes
    finally:
        if not was_preloaded:
            # go2rtc refuses (500, "preload not found") to remove a preload that is not there: the watcher of a web that
            # runs with the camera on demand removed it first. The state is the one wanted: nothing to restore.
            with contextlib.suppress(Go2rtcRefused):
                await client.set_preload(False)
        await client.aclose()
    return first, second


@pytest.mark.hardware
class TestHardware:
    def test_camera_is_listed(self) -> None:
        """``rpicam-hello`` sees the camera of the baby monitor (an OV5647)."""
        # GIVEN
        command = ["rpicam-hello", "--list-cameras"]
        # WHEN
        done = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        # THEN
        assert "ov5647" in (done.stdout + done.stderr).lower()

    def test_pinctrl_sets_and_releases_gpio17(self) -> None:
        """Night drives GPIO 17 low, day releases it without pull; the test always ends in day."""
        # WHEN
        try:
            run_pinctrl(NIGHT_COMMAND)
            night = _gpio17_state()
            run_pinctrl(DAY_COMMAND)
            day = _gpio17_state()
        finally:
            run_pinctrl(DAY_COMMAND)
        # THEN
        assert (night.pin, night.function, night.level) == (IRCUT_GPIO, "op", "lo")
        assert (day.pin, day.function, day.pull) == (IRCUT_GPIO, "ip", "pn")

    def test_go2rtc_receives_video(self) -> None:
        """The go2rtc of the Pi gets video from the camera: its counter of bytes grows in 2 s."""
        # WHEN
        first, second = asyncio.run(_video_bytes_two_seconds_apart())
        # THEN
        assert second > first
