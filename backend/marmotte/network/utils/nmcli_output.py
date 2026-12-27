"""Reading what ``nmcli`` and ``iw`` print: pure functions, checked on the outputs recorded on the Pi."""

import re
from dataclasses import dataclass
from ipaddress import ip_interface

from marmotte.common.enums import WifiBand
from marmotte.common.local_address import GLOBAL_IPV6_NETWORK
from marmotte.common.local_address import LOCAL_NETWORKS
from marmotte.network.utils.nearby import AccessPoint

PROFILE_FIELDS = (
    "connection.uuid,connection.id,connection.autoconnect,"
    "802-11-wireless.ssid,802-11-wireless.hidden,802-11-wireless.mode"
)
"""The fields of a profile, in the order ``parse_profiles`` reads them."""
DEVICE_FIELDS = "GENERAL.DEVICE,GENERAL.STATE,GENERAL.CONNECTION,GENERAL.CON-UUID,IP4.ADDRESS,IP6.ADDRESS"
"""The fields of an interface that ``parse_devices`` reads; without ``-f``, nmcli 1.52 leaves out ``CON-UUID``."""
SCAN_FIELDS = "SSID-HEX,BSSID,CHAN,FREQ,RATE,SIGNAL,SECURITY"
"""The columns of the access points, in the order ``parse_access_points`` reads them."""


@dataclass(frozen=True)
class Device:
    """One interface, as ``nmcli device show`` describes it."""

    state: int
    """Number of ``GENERAL.STATE``."""
    connection: str
    """Name of its active profile; empty without one."""
    uuid: str
    """Identifier of that profile."""
    has_address: bool
    """Whether it has a local IPv4 address or a global IPv6 one."""


@dataclass(frozen=True)
class Profile:
    """A Wi-Fi profile of NetworkManager."""

    uuid: str
    """Its identifier."""
    name: str
    """Its own name, not the one of the network."""
    autoconnect: bool
    """Whether NetworkManager may join it by itself."""
    ssid: str
    """Name of the network; empty when it is not UTF-8."""
    hidden: bool
    """Whether the network does not announce its name."""
    ap: bool
    """Whether it makes an access point instead of joining one."""

    @property
    def is_5ghz(self) -> bool:
        """Whether it is the 5 GHz profile of the two that ``create`` makes."""
        return self.name == f"marmotte {self.ssid} 5 GHz"

    @property
    def unproven(self) -> bool:
        """Whether it was made here and never proven."""
        return self.name.startswith("marmotte ") and not self.autoconnect and not self.ap


def _is_local(address: str) -> bool:
    ip = ip_interface(address).ip
    return any(ip in network for network in (*LOCAL_NETWORKS, GLOBAL_IPV6_NETWORK))


def parse_devices(output: str) -> dict[str, Device]:
    """Read ``nmcli -t -f DEVICE_FIELDS device show``: the interfaces by name."""
    devices = {}
    for block in output.split("\n\n"):
        values = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        if "GENERAL.DEVICE" in values and "GENERAL.STATE" in values:
            devices[values["GENERAL.DEVICE"]] = Device(
                int(values["GENERAL.STATE"].split()[0]),
                values.get("GENERAL.CONNECTION", ""),
                values.get("GENERAL.CON-UUID", ""),
                any(
                    _is_local(value) for key, value in values.items() if key.startswith(("IP4.ADDRESS", "IP6.ADDRESS"))
                ),
            )
    return devices


def parse_profiles(output: str) -> list[Profile]:
    """Read ``nmcli --escape no -g PROFILE_FIELDS connection show``: a field per line, a blank line between two."""
    profiles = []
    for block in output.strip("\n").split("\n\n"):
        lines = block.split("\n")
        if len(lines) == len(PROFILE_FIELDS.split(",")):
            uuid, name, autoconnect, ssid, hidden, mode = lines
            ssid = "" if "\ufffd" in ssid else ssid
            profiles.append(Profile(uuid, name, autoconnect == "yes", ssid, hidden == "yes", mode == "ap"))
    return profiles


def _ssid_of(hexadecimal: str) -> str:
    """The name of a network; empty when it is not UTF-8, like a hidden one."""
    try:
        return bytes.fromhex(hexadecimal).decode()
    except ValueError:
        return ""


def parse_access_points(output: str) -> list[AccessPoint]:
    """Read ``nmcli -t -f SCAN_FIELDS device wifi list``."""
    points = []
    for line in output.splitlines():
        fields = [re.sub(r"\\(.)", r"\1", value) for value in re.split(r"(?<!\\):", line)]
        if len(fields) == len(SCAN_FIELDS.split(",")):
            ssid, bssid, channel, freq, rate, signal, security = fields
            points.append(
                AccessPoint(_ssid_of(ssid), bssid, int(channel), int(freq.split()[0]), rate, int(signal), security)
            )
    return points


def parse_band(output: str) -> WifiBand | None:
    """Read the ``freq:`` line of ``iw dev … link``."""
    found = re.search(r"^\s*freq: (\d+)", output, re.MULTILINE)
    if found is None:
        return None
    return WifiBand.GHZ_5 if int(found[1]) >= 5000 else WifiBand.GHZ_2_4
