import pytest

from marmotte.network.utils.nearby import AccessPoint
from marmotte.network.utils.nearby import WifiKind
from marmotte.network.utils.nearby import group_access_points
from marmotte.network.utils.nearby import network_id


def _point(
    ssid: str,
    signal: int = 50,
    *,
    channel: int = 1,
    freq_mhz: int = 2412,
    rate: str = "130 Mbit/s",
    security: str = "WPA2",
) -> AccessPoint:
    """An access point of ``ssid``."""
    return AccessPoint(
        ssid=ssid,
        bssid="00:00:00:00:00:00",
        channel=channel,
        freq_mhz=freq_mhz,
        rate=rate,
        signal=signal,
        security=security,
    )


class TestGroupAccessPoints:
    def test_one_line_per_name(self) -> None:
        """Access points of one name make one line, with the strongest one, "5 GHz" as soon as one offers it."""
        # GIVEN
        points = [
            _point("Maison", 40),
            _point("Maison", 80, channel=11, rate="270 Mbit/s", security="WPA2 WPA3"),
            _point("Maison", 20, freq_mhz=5180),
        ]
        # WHEN
        [network] = group_access_points(points, ())
        # THEN
        assert (network.ssid, network.signal, network.has_5ghz) == ("Maison", 80, True)
        assert (network.channel, network.rate, network.security) == (11, "270 Mbit/s", "WPA2 WPA3")
        assert network.id == network_id("Maison")

    def test_sorted_by_signal_then_name(self) -> None:
        """The strongest network comes first; two of the same signal are sorted by name."""
        # GIVEN
        points = [_point("Voisins", 30), _point("Maison", 90), _point("Livebox-1234", 30)]
        # WHEN
        networks = group_access_points(points, ())
        # THEN
        assert [network.ssid for network in networks] == ["Maison", "Livebox-1234", "Voisins"]

    def test_saved(self) -> None:
        """A network is saved when its name is one of the saved ones."""
        # WHEN
        networks = group_access_points([_point("Maison", 90), _point("Voisins", 30)], {"Maison"})
        # THEN
        assert [network.saved for network in networks] == [True, False]

    @pytest.mark.parametrize(
        ("security", "kind"),
        [
            ("", WifiKind.OPEN),
            ("OWE", WifiKind.OPEN),
            ("WPA2", WifiKind.PASSWORD),
            ("WPA1 WPA2", WifiKind.PASSWORD),
            ("WPA2 WPA3", WifiKind.PASSWORD),
            ("WPA2 802.1X", WifiKind.UNSUPPORTED),
            ("WEP", WifiKind.UNSUPPORTED),
        ],
    )
    def test_kind(self, security: str, kind: WifiKind) -> None:
        """The security of the access point says what joining the network takes."""
        # WHEN
        [network] = group_access_points([_point("Maison", security=security)], ())
        # THEN
        assert network.kind is kind

    def test_odd_names(self) -> None:
        """Emoji, colon, typographic apostrophe and 32 bytes are kept as they are; an empty name is ignored."""
        # GIVEN
        names = ["🏠 Maison", "a:b", "Chez l’autre", "é" * 16]  # noqa: RUF001 (the apostrophe of iPhone names)
        # WHEN
        networks = group_access_points([_point(name) for name in [*names, ""]], ())
        # THEN
        assert sorted(network.ssid for network in networks) == sorted(names)
        assert all(bytes.fromhex(network.id).decode() == network.ssid for network in networks)
