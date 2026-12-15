"""The ICE candidates that go2rtc leaves out of its answers.

go2rtc removes every 172.16.0.0/12 address from its answers: it takes them for the ones of Docker (issue
AlexxIT/go2rtc#1859). An iPhone hotspot hands out 172.20.10.x, so a phone on it would not be told where the Pi is.
"""

from ipaddress import IPv4Address
from ipaddress import IPv4Network

WEBRTC_PORT = 8555
"""The port go2rtc listens on for WebRTC (``webrtc.listen`` of its configuration)."""

DROPPED_NETWORK = IPv4Network("172.16.0.0/12")
"""The addresses go2rtc 1.9.15 takes for Docker's and leaves out of its answers, though a hotspot uses them
(https://github.com/AlexxIT/go2rtc/issues/1859)."""


def with_dropped_candidate(sdp: str, ipv4: str | None) -> str:
    """Return the answer ``sdp`` with the candidates of ``ipv4`` added, when go2rtc drops that address.

    They end the first ``m=`` section, where go2rtc writes its own (the sections are bundled), in UDP then TCP like
    its own. The SDP does not change for another address, or when it already announces this one.
    """
    if ipv4 is None or IPv4Address(ipv4) not in DROPPED_NETWORK or f" {ipv4} {WEBRTC_PORT} " in sdp:
        return sdp
    newline = "\r\n" if "\r\n" in sdp else "\n"
    lines = sdp.split(newline)
    sections = [index for index, line in enumerate(lines) if line.startswith("m=")]
    if not sections:
        return sdp
    # The last element is empty when the SDP ends with a line break: the lines go before it.
    end = sections[1] if len(sections) > 1 else len(lines) - (lines[-1] == "")
    lines[end:end] = [
        f"a=candidate:1 1 udp 2130706431 {ipv4} {WEBRTC_PORT} typ host",
        f"a=candidate:2 1 tcp 1671430143 {ipv4} {WEBRTC_PORT} typ host tcptype passive",
    ]
    return newline.join(lines)
