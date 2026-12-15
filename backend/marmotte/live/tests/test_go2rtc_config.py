from pathlib import Path
from typing import Any

import pytest
import yaml

GO2RTC_DIR = Path(__file__).resolve().parents[4] / "system" / "go2rtc"
"""The folder of the repository that holds the configurations of go2rtc."""

PI_CONFIG = GO2RTC_DIR / "go2rtc.yaml"
"""The configuration of the Pi, copied to ``/var/lib/go2rtc/`` by ``system/prepare-pi.sh``."""

DEV_CONFIG = GO2RTC_DIR / "go2rtc.dev.yaml"
"""The configuration of the PC (``just go2rtc``): the same hardening, other sources."""

VIDEO_COMMAND = (
    "exec:rpicam-vid -t 0 -n --inline --flush --codec h264 --width 1920 --height 1080 --framerate 25"
    " --bitrate 3000000 --profile baseline --intra 50 -o -"
)
"""The command of the camera, without the options that go2rtc reads after the ``#``."""


def _load(path: Path) -> dict[str, Any]:
    """Return the YAML file ``path`` as a dictionary."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


@pytest.fixture
def config() -> dict[str, Any]:
    """The configuration of the Pi."""
    return _load(PI_CONFIG)


class TestGo2rtcConfig:
    def test_api_listens_on_localhost_only(self, config: dict[str, Any]) -> None:
        """The HTTP API of go2rtc is reachable from the Pi only: the web service relays it for the phones."""
        # WHEN / THEN
        assert config["api"]["listen"] == "127.0.0.1:1984"

    def test_rtsp_listens_on_localhost_only(self, config: dict[str, Any]) -> None:
        """The RTSP server stays on (the source of the sound publishes through it) but only for the Pi itself."""
        # WHEN / THEN
        assert config["rtsp"]["listen"] == "127.0.0.1:8554"

    def test_no_stun_server(self, config: dict[str, Any]) -> None:
        """The list of STUN servers is empty, not missing: go2rtc would use public ones by default."""
        # WHEN / THEN
        assert config["webrtc"]["ice_servers"] == []
        assert config["webrtc"]["listen"] == ":8555"

    def test_only_needed_modules(self, config: dict[str, Any]) -> None:
        """No web interface, no SRTP port, none of the other protocols: only what the live uses."""
        # WHEN / THEN
        assert sorted(config["app"]["modules"]) == ["api", "exec", "ffmpeg", "rtsp", "webrtc"]

    def test_api_allows_only_needed_paths(self, config: dict[str, Any]) -> None:
        """The API answers only the four paths that Marmotte calls (offer, state of the stream, preload, restart)."""
        # WHEN / THEN
        assert sorted(config["api"]["allow_paths"]) == ["/api/exit", "/api/preload", "/api/streams", "/api/webrtc"]

    def test_exec_allows_only_rpicam_vid_and_ffmpeg(self, config: dict[str, Any]) -> None:
        """go2rtc runs the camera, and the ``ffmpeg:`` source of the sound as ``exec:ffmpeg``: nothing else."""
        # WHEN / THEN
        assert sorted(config["exec"]["allow_paths"]) == ["ffmpeg", "rpicam-vid"]

    def test_video_source_is_rpicam_vid_with_flush_sigint_and_short_kill_timeout(self, config: dict[str, Any]) -> None:
        """The camera is flushed at each frame, stopped by SIGINT (clean exit) and killed after 1 s at most."""
        # GIVEN
        video = config["streams"]["baby"][0]
        # WHEN / THEN
        assert video == f"{VIDEO_COMMAND}#killsignal=2#killtimeout=1"

    def test_audio_keeps_the_left_channel(self, config: dict[str, Any]) -> None:
        """The micro talks on its left channel only: the sound is read in stereo and mono keeps that channel."""
        # GIVEN
        audio = config["streams"]["baby"][1]
        # WHEN / THEN
        assert audio == "ffmpeg:micro#input=alsa#audio=opus#raw=-af pan=mono|c0=c0"
        assert config["ffmpeg"]["alsa"] == "-f alsa -i {input}"

    def test_baby_is_preloaded(self, config: dict[str, Any]) -> None:
        """The stream ``baby`` is preloaded: the camera runs from the start, and the web turns that off or on."""
        # WHEN / THEN
        assert "baby" in config["preload"]
        assert len(config["streams"]["baby"]) == 2

    def test_dev_config_has_the_same_hardening(self, config: dict[str, Any]) -> None:
        """The PC runs go2rtc with the same ``api``, ``rtsp``, ``webrtc`` and ``app`` as the Pi."""
        # GIVEN
        dev = _load(DEV_CONFIG)
        # WHEN / THEN
        for section in ("api", "rtsp", "webrtc", "app"):
            assert dev[section] == config[section], section
