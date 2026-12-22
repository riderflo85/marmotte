import pytest

from marmotte.live.utils.candidates import with_dropped_candidate

VIDEO = [
    "m=video 9 UDP/TLS/RTP/SAVPF 126",
    "a=mid:0",
    "a=sendonly",
    "a=candidate:9 1 udp 2130706431 192.0.2.10 8555 typ host",
]
"""The first section of an answer, where go2rtc writes its candidates."""

AUDIO = ["m=audio 9 UDP/TLS/RTP/SAVPF 109", "a=mid:1", "a=sendonly"]
"""The second section of an answer."""

HEAD = ["v=0", "s=-", "t=0 0"]
"""The session lines."""


def _sdp(lines: list[str], newline: str = "\r\n") -> str:
    """Join ``lines`` the way WebRTC does, a line break at the end included."""
    return newline.join(lines) + newline


def _candidates(ipv4: str) -> list[str]:
    """The two lines that announce ``ipv4``, UDP then TCP."""
    return [
        f"a=candidate:1 1 udp 2130706431 {ipv4} 8555 typ host",
        f"a=candidate:2 1 tcp 1671430143 {ipv4} 8555 typ host tcptype passive",
    ]


class TestWithDroppedCandidate:
    @pytest.mark.parametrize("ipv4", ["172.20.10.5", "172.16.0.1", "172.31.255.254"])
    def test_adds_the_address_go2rtc_drops(self, ipv4: str) -> None:
        """The first section ends with the two candidates of the address, and the rest does not change."""
        # GIVEN
        sdp = _sdp([*HEAD, *VIDEO, *AUDIO])
        # WHEN
        result = with_dropped_candidate(sdp, ipv4)
        # THEN
        assert result == _sdp([*HEAD, *VIDEO, *_candidates(ipv4), *AUDIO])

    def test_one_section_only_ends_the_sdp_with_them(self) -> None:
        """An answer with a single section gets the candidates at its end."""
        # GIVEN
        sdp = _sdp([*HEAD, *VIDEO])
        # WHEN
        result = with_dropped_candidate(sdp, "172.20.10.5")
        # THEN
        assert result == _sdp([*HEAD, *VIDEO, *_candidates("172.20.10.5")])

    @pytest.mark.parametrize("ipv4", ["192.168.1.20", "172.15.255.254", "172.32.0.1", None])
    def test_other_networks_are_left_alone(self, ipv4: str | None) -> None:
        """go2rtc keeps the addresses outside 172.16.0.0/12 (edges included), and there is none without a network."""
        # GIVEN
        sdp = _sdp([*HEAD, *VIDEO, *AUDIO])
        # WHEN / THEN
        assert with_dropped_candidate(sdp, ipv4) == sdp

    def test_address_already_there_is_not_repeated(self) -> None:
        """A go2rtc that already announces the address (a later version) does not get it twice."""
        # GIVEN
        sdp = _sdp([*HEAD, *VIDEO, *_candidates("172.20.10.5"), *AUDIO])
        # WHEN / THEN
        assert with_dropped_candidate(sdp, "172.20.10.5") == sdp

    def test_keeps_crlf(self) -> None:
        """The lines added end like the others: CRLF for an SDP in CRLF, LF for one in LF."""
        # GIVEN
        lines = [*HEAD, *VIDEO, *AUDIO]
        expected = [*HEAD, *VIDEO, *_candidates("172.20.10.5"), *AUDIO]
        # WHEN
        crlf = with_dropped_candidate(_sdp(lines), "172.20.10.5")
        lf = with_dropped_candidate(_sdp(lines, "\n"), "172.20.10.5")
        # THEN
        assert crlf == _sdp(expected)
        assert crlf.count("\n") == crlf.count("\r\n")
        assert lf == _sdp(expected, "\n")
