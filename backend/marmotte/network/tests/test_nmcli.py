"""``NmcliControl`` on the outputs recorded on the Pi (``fixtures/``): no command is started.

Marked "not seen on the Pi" where the output or the exit code is assumed from the documentation of ``nmcli``.
"""

import asyncio
import re
from collections.abc import Mapping
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import replace
from pathlib import Path

import pytest

from marmotte.common.enums import WifiBand
from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.nearby import network_id
from marmotte.network.utils.nmcli import NmcliControl
from marmotte.network.utils.nmcli_output import Profile
from marmotte.network.utils.nmcli_output import parse_profiles

FIXTURES = Path(__file__).parent / "fixtures"
PASSWORD = "top-secret-word"  # noqa: S105 (a fictitious password)
OK = CommandResult(0, "", "")


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def echo(password: str) -> str:
    """What ``connection edit`` prints of the typed password, once, as seen on the Pi."""
    return f"nmcli> set 802-11-wireless-security.psk\nEnter 'psk' value: {password}\nnmcli> save persistent\n"


def devices(*lines: tuple[str, int, str]) -> str:
    """A short ``device show``: interface, state, connection (not seen on the Pi in this short form)."""
    return "\n".join(
        f"GENERAL.DEVICE:{name}\nGENERAL.STATE:{state} (x)\nGENERAL.CONNECTION:{connection}\nGENERAL.CON-UUID:\n"
        for name, state, connection in lines
    )


@dataclass
class Call:
    args: list[str]
    stdin: str | None
    env: dict[str, str]


class FakeNmcli:
    """Answers the commands from a small list of profiles; ``answers`` replaces the answer of a verb."""

    def __init__(self, *profiles: Profile) -> None:
        self.profiles = {profile.uuid: profile for profile in profiles}
        self.devices = fixture("device_show_cable_and_wifi.txt")
        self.wifi_list = fixture("wifi_list.txt")
        # Not recorded on the Pi: only the "freq:" line was noted.
        self.iw_link = "Connected to 02:00:00:00:00:03 (on wlan0)\n\tfreq: 2437.0\n"
        self.answers: dict[str, list[CommandResult]] = {}
        self.hanging: set[str] = set()
        self.calls: list[Call] = []
        self.history_modes: list[int] = []
        self.killed: list[str] = []
        self.added = 0

    def verb(self, args: Sequence[str]) -> str:
        if args[0].endswith("iw"):
            return "iw " + " ".join(args[3:])
        for words in ("connection add", "connection edit", "connection modify", "connection up", "connection down",
                      "connection delete", "connection show", "device show", "device wifi", "device set",
                      "device modify", "device reapply"):  # fmt: skip
            if f" {words} " in f" {' '.join(args)} ":
                return words
        raise AssertionError(args)

    def of(self, verb: str) -> list[list[str]]:
        return [call.args for call in self.calls if self.verb(call.args) == verb]

    async def __call__(self, args: Sequence[str], stdin: str | None, env: Mapping[str, str]) -> CommandResult:
        args = list(args)
        self.calls.append(Call(args, stdin, dict(env)))
        verb = self.verb(args)
        if verb == "connection edit":
            folder = Path(env["XDG_CACHE_HOME"])
            self.history_modes.append(folder.stat().st_mode & 0o777)  # noqa: ASYNC240 (a test folder)
            (folder / "nmcli-history").write_text(stdin or "")
        if verb in self.hanging:
            try:
                await asyncio.Event().wait()
            finally:
                self.killed.append(verb)
        if self.answers.get(verb):
            return self.answers[verb].pop(0)
        return self.answer(verb, args)

    def answer(self, verb: str, args: list[str]) -> CommandResult:
        if verb == "device show":
            return CommandResult(0, self.device_show(args), "")
        if verb == "device wifi":
            return CommandResult(0, self.wifi_list, "")
        if verb.startswith("iw"):
            return CommandResult(0, self.iw_link, "")
        if verb == "connection show":
            return CommandResult(0, self.show(args), "")
        if verb == "connection add":
            self.added += 1
            uuid = f"00000000-0000-4000-9000-{self.added:012}"
            values = dict(zip(args[5::2], args[6::2], strict=True))
            name = values["con-name"]
            ap = values.get("802-11-wireless.mode") == "ap"
            self.profiles[uuid] = Profile(uuid, name, False, values["802-11-wireless.ssid"], False, ap)
            return CommandResult(0, f"Connection '{name}' ({uuid}) successfully added.\n", "")
        if verb == "connection modify" and args[-2] == "connection.id":
            self.profiles[args[-3]] = replace(self.profiles[args[-3]], name=args[-1])
        if verb == "connection delete":
            self.profiles.pop(args[-1], None)
        return OK

    def device_show(self, args: list[str]) -> str:
        """The recorded output (``-f all``), cut as nmcli 1.52 does: the fields asked with ``-f``, else no CON-UUID."""
        asked = args[args.index("-f") + 1].split(",") if "-f" in args else None
        kept = []
        for line in self.devices.split("\n"):
            field = line.split(":", 1)[0].split("[")[0]
            if not line or (field in asked if asked else field != "GENERAL.CON-UUID"):
                kept.append(line)
        return "\n".join(kept)

    def show(self, args: list[str]) -> str:
        # The outputs of "-g NAME" and of "UUID,TYPE" are written here from the profiles of the fake: "-g NAME" was not
        # recorded on the Pi; the recorded "UUID,TYPE" list (connection_list.txt) is read in TestSaved.
        if "NAME" in args:
            return "".join(f"{profile.name}\n" for profile in self.profiles.values())
        if "UUID,TYPE" in args:
            return "".join(f"{uuid}:802-11-wireless\n" for uuid in self.profiles) + "9:loopback\n"
        yes = {True: "yes", False: "no"}
        return "\n".join(
            f"{p.uuid}\n{p.name}\n{yes[p.autoconnect]}\n{p.ssid}\n{yes[p.hidden]}\n"
            f"{'ap' if p.ap else 'infrastructure'}\n"
            for uuid in args[args.index("show") + 1 :]
            for p in [self.profiles[uuid]]
        )


SETUP = Profile("s", "marmotte-setup", False, "Marmotte", False, True)
HOME_5 = Profile("h5", "marmotte iPhone 5 GHz", True, "iPhone", False, False)
HOME = Profile("h", "marmotte iPhone", True, "iPhone", False, False)


async def no_sleep(seconds: float) -> None:
    await asyncio.sleep(0)


def control(nmcli: FakeNmcli, tmp_path: Path) -> NmcliControl:
    return NmcliControl(nmcli, tmp_path / "run", sleep=no_sleep)


class TestRead:
    def read(self, nmcli: FakeNmcli, tmp_path: Path) -> NetworkReading:
        return asyncio.run(control(nmcli, tmp_path).read())

    def joined(self, output: str) -> FakeNmcli:
        nmcli = FakeNmcli(SETUP, Profile("00000001-0000-4000-8000-000000000000", "x", True, "Maison", False, False))
        nmcli.devices = fixture(output)
        return nmcli

    @pytest.mark.parametrize(
        ("output", "ethernet"), [("device_show_cable_and_wifi.txt", True), ("device_show_wifi.txt", False)]
    )
    def test_on_a_wifi(self, tmp_path: Path, output: str, ethernet: bool) -> None:
        """The name comes from the profile, not from its name; the band from ``iw``."""
        # GIVEN / WHEN
        reading = self.read(self.joined(output), tmp_path)
        # THEN
        assert reading == NetworkReading(ethernet, WifiState.CONNECTED, "Maison", WifiBand.GHZ_2_4, True)

    def test_cable_alone(self, tmp_path: Path) -> None:
        """A Wi-Fi that is on and joined to nothing searches."""
        # GIVEN / WHEN
        reading = self.read(self.joined("device_show_cable.txt"), tmp_path)
        # THEN
        assert reading == NetworkReading(True, WifiState.SEARCHING, None, None, True)

    def test_setup_open(self, tmp_path: Path) -> None:
        """The setup Wi-Fi is not a joined network."""
        # GIVEN / WHEN
        reading = self.read(self.joined("device_show_cable_and_setup.txt"), tmp_path)
        # THEN
        assert reading == NetworkReading(True, WifiState.SETUP, None, None, True)

    def test_wifi_off_and_no_setup_profile(self, tmp_path: Path) -> None:
        """Unmanaged is off; an interface missing from the output is absent."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = fixture("device_show_wlan0_unmanaged.txt")
        # WHEN / THEN
        assert self.read(nmcli, tmp_path) == NetworkReading(False, WifiState.OFF, None, None, False)

    @pytest.mark.parametrize(
        ("state", "expected"),
        [
            (20, WifiState.OFF),
            (40, WifiState.CONNECTING),
            (90, WifiState.CONNECTING),
            (100, WifiState.CONNECTING),
            (110, WifiState.SEARCHING),
            (120, WifiState.SEARCHING),
        ],
    )
    def test_the_number_of_the_state_decides(self, tmp_path: Path, state: int, expected: WifiState) -> None:
        """Connected without an address is still connecting."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = devices(("wlan0", state, "other"))
        # WHEN / THEN
        assert self.read(nmcli, tmp_path).wifi == expected

    def test_without_iw_the_band_is_unknown(self, tmp_path: Path) -> None:
        """The reading still holds."""
        # GIVEN
        nmcli = self.joined("device_show_wifi.txt")
        nmcli.answers["iw link"] = [CommandResult(1, "", "")]
        # WHEN
        reading = self.read(nmcli, tmp_path)
        # THEN
        assert (reading.wifi, reading.band) == (WifiState.CONNECTED, None)

    def test_a_failing_nmcli_is_unavailable(self, tmp_path: Path) -> None:
        """NetworkManager stopped (exit code 8, not seen on the Pi)."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["device show"] = [CommandResult(8, "", "Error: NetworkManager is not running.")]
        # WHEN / THEN
        with pytest.raises(NetworkUnavailable):
            self.read(nmcli, tmp_path)


class TestSaved:
    def test_reads_the_recorded_profiles(self) -> None:
        """Fields as printed with ``--escape no``."""
        # GIVEN / WHEN
        profiles = parse_profiles(fixture("connection_show_odd_name_no_escape.txt"))
        both = parse_profiles(fixture("connection_show_two.txt"))
        # THEN
        assert [profile.ssid for profile in profiles] == ["Café d’été : 🦫 a\\b"]  # noqa: RUF001 (the name seen on the Pi)
        assert [(profile.name, profile.ap) for profile in both] == [("essai odd", False), ("marmotte-setup", True)]

    def test_one_line_per_name(self, tmp_path: Path) -> None:
        """Hand-made profiles included, the 5 GHz one first; never the setup, an access point, nor an unproven one."""
        # GIVEN
        nmcli = FakeNmcli(
            SETUP,
            HOME,
            HOME_5,
            Profile("m", "essai", False, "Livebox-1234", True, False),
            Profile("a", "hotspot", True, "Borne", False, True),
            Profile("u", "marmotte Voisins", False, "Voisins", False, False),
        )
        # WHEN
        saved = asyncio.run(control(nmcli, tmp_path).saved())
        # THEN
        assert saved == [
            SavedNetwork(network_id("iPhone"), "iPhone", ("h5", "h"), False),
            SavedNetwork(network_id("Livebox-1234"), "Livebox-1234", ("m",), True),
        ]
        assert asyncio.run(control(nmcli, tmp_path).unproven()) == ["u"]

    def test_a_profile_removed_meanwhile_is_not_an_error(self, tmp_path: Path) -> None:
        """Code 10 between the list and the reading: asked again."""
        # GIVEN
        nmcli = FakeNmcli(HOME)
        nmcli.answers["connection show"] = [
            CommandResult(0, "gone:802-11-wireless\n", ""),
            CommandResult(10, "", fixture("connection_show_unknown.txt")),
        ]
        # WHEN
        saved = asyncio.run(control(nmcli, tmp_path).saved())
        # THEN
        assert [network.ssid for network in saved] == ["iPhone"]

    def test_reads_only_the_wifi_ones_of_the_list(self, tmp_path: Path) -> None:
        """The recorded list: the cable and the loopback are not asked about."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["connection show"] = [CommandResult(0, fixture("connection_list.txt"), ""), OK]
        # WHEN
        asyncio.run(control(nmcli, tmp_path).saved())
        # THEN
        asked = nmcli.calls[-1].args
        assert [uuid[:8] for uuid in asked[asked.index("show") + 1 :]] == ["00000005", "00000001", "00000004"]

    def test_no_wifi_profile(self, tmp_path: Path) -> None:
        """``connection show`` without an identifier would list every profile: not asked."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN / THEN
        assert asyncio.run(control(nmcli, tmp_path).saved()) == []
        assert len(nmcli.calls) == 1


class TestScan:
    def test_reads_the_access_points(self, tmp_path: Path) -> None:
        """Escaped colons, hidden names, open networks."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN
        points = asyncio.run(control(nmcli, tmp_path).scan(rescan=True))
        # THEN
        first = points[0]
        assert (first.ssid, first.bssid, first.channel, first.freq_mhz) == ("iPhone", "02:00:00:00:00:03", 44, 5220)
        assert (first.rate, first.signal, first.security) == ("270 Mbit/s", 100, "WPA2 WPA3")
        assert len(points) == 18
        assert [point.ssid for point in points if point.bssid.endswith(":07")] == [""]
        assert nmcli.of("device wifi")[0][-2:] == ["--rescan", "yes"]

    def test_leaves_out_its_own_name_and_what_is_not_utf8(self, tmp_path: Path) -> None:
        """A name that is not UTF-8 becomes empty, never a surrogate."""
        # GIVEN
        nmcli = FakeNmcli()
        line = fixture("wifi_list_setup_open.txt").splitlines()[-1]
        nmcli.wifi_list = f"{line}\nFF41:02\\:00\\:00\\:00\\:00\\:30:1:2412 MHz:65 Mbit/s:40:WPA2\n"
        # WHEN
        points = asyncio.run(control(nmcli, tmp_path).scan(rescan=False))
        # THEN
        assert [point.ssid for point in points] == [""]
        assert nmcli.of("device wifi")[0][-2:] == ["--rescan", "no"]

    def test_searches_with_the_setup_wifi_open(self, tmp_path: Path) -> None:
        """A search does not need the setup Wi-Fi closed, and leaves it out of the list."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = fixture("device_show_cable_and_setup.txt")
        nmcli.wifi_list = fixture("wifi_list_setup_open.txt")
        # WHEN
        points = asyncio.run(control(nmcli, tmp_path).scan(rescan=True))
        # THEN
        assert points
        assert "Marmotte" not in [point.ssid for point in points]
        assert nmcli.of("device wifi")[0][-2:] == ["--rescan", "yes"]

    def test_nothing_with_the_wifi_off(self, tmp_path: Path) -> None:
        """As the contract says: the list is not even asked."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = fixture("device_show_wlan0_unmanaged.txt")
        # WHEN / THEN
        assert asyncio.run(control(nmcli, tmp_path).scan(rescan=True)) == []
        assert nmcli.of("device wifi") == []


class TestCreate:
    def create(self, nmcli: FakeNmcli, tmp_path: Path, password: str | None, *, proven: bool) -> tuple[str, ...]:
        return asyncio.run(control(nmcli, tmp_path).create("Maison", password, hidden=True, proven=proven))

    def test_adds_the_two_profiles(self, tmp_path: Path) -> None:
        """5 GHz first; autoconnect only once the password is in."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN
        profiles = self.create(nmcli, tmp_path, PASSWORD, proven=True)
        # THEN
        five, any_band = (" ".join(args) for args in nmcli.of("connection add"))
        assert "con-name marmotte Maison 5 GHz" in five
        assert "802-11-wireless.band a" in five
        assert "connection.autoconnect-priority 10" in five
        assert "autoconnect-retries" not in five
        assert "802-11-wireless.band" not in any_band
        assert "connection.autoconnect-priority 0 connection.autoconnect-retries 0" in any_band
        for added in (five, any_band):
            assert "connection.autoconnect no" in added
            assert "802-11-wireless.hidden yes" in added
            assert "802-11-wireless.powersave 2" in added
            assert "802-11-wireless-security.key-mgmt wpa-psk" in added
        verbs = [nmcli.verb(call.args) for call in nmcli.calls]
        assert verbs == ["connection add", "connection edit"] * 2 + ["connection modify"] * 2
        assert [args[-3:] for args in nmcli.of("connection modify")] == [
            [uuid, "connection.autoconnect", "yes"] for uuid in profiles
        ]

    def test_an_open_network_has_no_security(self, tmp_path: Path) -> None:
        """No password, no edit; unproven, no autoconnect."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN
        self.create(nmcli, tmp_path, None, proven=False)
        # THEN
        assert all("key-mgmt" not in " ".join(args) for args in nmcli.of("connection add"))
        assert nmcli.of("connection edit") == []
        assert nmcli.of("connection modify") == []

    def test_wpa3_alone_takes_sae(self, tmp_path: Path) -> None:
        """Announced by the last search."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.wifi_list = "4D6169736F6E:02\\:00\\:00\\:00\\:00\\:30:36:5180 MHz:270 Mbit/s:80:WPA3\n"
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            await made.scan(rescan=True)
            # WHEN
            await made.create("Maison", PASSWORD, hidden=False, proven=False)

        asyncio.run(scenario())
        # THEN
        assert all("key-mgmt sae" in " ".join(args) for args in nmcli.of("connection add"))

    @pytest.mark.parametrize(
        "password", [" deux espaces ", 'it\'s "quoted"', "a#b\\c$dxx", "x" * 63, "Error: not one\\"]
    )
    def test_password_is_given_untouched(self, tmp_path: Path, password: str) -> None:
        """Alone on its line of the standard input, and its echo is not taken for an error."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["connection edit"] = [CommandResult(0, echo(password), "")] * 2
        # WHEN
        self.create(nmcli, tmp_path, password, proven=False)
        # THEN
        stdins = [call.stdin for call in nmcli.calls if call.stdin is not None]
        assert stdins == [f"set 802-11-wireless-security.psk\n{password}\nsave persistent\nquit\n"] * 2

    @pytest.mark.parametrize(
        "failure",
        [
            # Seen on the Pi: the command ends with 0 although nothing was saved (the text is not the recorded one).
            {"connection edit": [CommandResult(0, f"{PASSWORD}\nError: Failed to save.\n", "")]},
            {"connection edit": [CommandResult(0, "", f"Error: failed to set 'psk': {PASSWORD}\n")]},
            {"connection edit": [OK, CommandResult(1, PASSWORD, PASSWORD)]},
            {"connection add": [CommandResult(2, "", "Error: invalid.")]},
            {"connection modify": [OK, CommandResult(1, "", "Error: no.")]},
        ],
    )
    def test_a_failure_leaves_nothing(
        self, tmp_path: Path, failure: dict[str, list[CommandResult]], caplog: pytest.LogCaptureFixture
    ) -> None:
        """No profile, no history folder, and no password in the error."""
        # GIVEN
        nmcli = FakeNmcli(HOME)
        nmcli.answers = failure
        # WHEN
        with pytest.raises(NetworkUnavailable) as raised:
            self.create(nmcli, tmp_path, PASSWORD, proven=True)
        # THEN
        assert list(nmcli.profiles) == ["h"]
        assert not list((tmp_path / "run").iterdir()) if (tmp_path / "run").exists() else True
        assert PASSWORD not in str(raised.value)
        assert PASSWORD not in caplog.text
        self.assert_never_an_argument(nmcli)

    @pytest.mark.parametrize("password", ["Error: Failed", "Error: ", PASSWORD])
    def test_the_password_never_hides_a_failed_save(self, tmp_path: Path, password: str) -> None:
        """Only its echo is set aside, not the same text in the error of ``nmcli``."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["connection edit"] = [CommandResult(0, f"{echo(password)}Error: Failed to save 'x'.\n", "")]
        # WHEN / THEN
        with pytest.raises(NetworkUnavailable):
            self.create(nmcli, tmp_path, password, proven=False)
        assert nmcli.profiles == {}

    def test_a_history_folder_that_cannot_be_made_is_unavailable(self, tmp_path: Path) -> None:
        """A file stands where the run folder should be."""
        # GIVEN
        (tmp_path / "run").write_text("")
        nmcli = FakeNmcli()
        # WHEN / THEN
        with pytest.raises(NetworkUnavailable, match="history folder"):
            self.create(nmcli, tmp_path, PASSWORD, proven=False)
        assert nmcli.profiles == {}
        assert nmcli.of("connection edit") == []

    def assert_never_an_argument(self, nmcli: FakeNmcli) -> None:
        for call in nmcli.calls:
            assert PASSWORD not in " ".join(call.args)
            assert PASSWORD not in " ".join(call.env.values())

    def test_password_is_never_an_argument(self, tmp_path: Path) -> None:
        """Nor a variable; every command speaks English and never shows the secrets."""
        # GIVEN
        nmcli = FakeNmcli()
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            # WHEN
            profiles = await made.create("Maison", PASSWORD, hidden=False, proven=True)
            await made.activate(profiles, 60.0)

        asyncio.run(scenario())
        # THEN
        self.assert_never_an_argument(nmcli)
        assert all(call.env["LC_ALL"] == "C.UTF-8" and "-s" not in call.args for call in nmcli.calls)

    def test_history_folder_is_private_and_removed(self, tmp_path: Path) -> None:
        """``nmcli`` writes the typed lines, password included, with loose rights."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN
        self.create(nmcli, tmp_path, PASSWORD, proven=False)
        # THEN
        assert nmcli.history_modes == [0o700, 0o700]
        assert list((tmp_path / "run").iterdir()) == []

    @pytest.mark.parametrize("verb", ["connection add", "connection edit"])
    def test_cancelled_it_stops_nmcli_and_leaves_nothing(self, tmp_path: Path, verb: str) -> None:
        """Also when cancelled while ``add`` had not yet given the identifier."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.hanging = {verb}
        if verb == "connection add":
            # NetworkManager made the profile, and nobody read the answer.
            nmcli.profiles["late"] = Profile("late", "marmotte Maison 5 GHz", False, "Maison", False, False)
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            task = asyncio.create_task(made.create("Maison", PASSWORD, hidden=False, proven=False))
            while not nmcli.of(verb):  # noqa: ASYNC110 (the fake has no event)
                await asyncio.sleep(0)
            # WHEN
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())
        # THEN
        assert nmcli.killed == [verb]
        assert nmcli.profiles == {}
        assert not (tmp_path / "run").exists() or list((tmp_path / "run").iterdir()) == []

    def test_a_history_left_by_a_crash_is_removed_at_the_start(self, tmp_path: Path) -> None:
        """A killed web service leaves no password behind it for long."""
        # GIVEN
        left = tmp_path / "run" / "nmcli-edit"
        left.mkdir(parents=True)
        (left / "nmcli-history").write_text(PASSWORD)
        # WHEN
        control(FakeNmcli(), tmp_path)
        # THEN
        assert not left.exists()


class TestActivate:
    def activate(
        self, nmcli: FakeNmcli, tmp_path: Path, timeout_s: float = 60.0, *, rescan: bool = True
    ) -> JoinReason | None:
        made = control(nmcli, tmp_path)

        async def scenario() -> JoinReason | None:
            if rescan:
                await made.scan(rescan=True)
            return await made.activate(("h5", "h"), timeout_s)

        return asyncio.run(scenario())

    def ups(self, nmcli: FakeNmcli) -> list[tuple[str, str]]:
        return [(args[-1], args[args.index("-w") + 1]) for args in nmcli.of("connection up")]

    def test_the_5_ghz_one_first_with_half_of_the_time(self, tmp_path: Path) -> None:
        """Then the other one has what is left."""
        # GIVEN
        nmcli = FakeNmcli(HOME_5, HOME)
        nmcli.answers["connection up"] = [CommandResult(4, "", fixture("activate_not_found.txt"))]
        # WHEN
        reason = self.activate(nmcli, tmp_path)
        # THEN
        assert reason is None
        assert self.ups(nmcli) == [("h5", "30"), ("h", "60")]

    def test_the_5_ghz_one_is_skipped_when_not_seen(self, tmp_path: Path) -> None:
        """No search yet: all the time goes to the other one."""
        # GIVEN
        nmcli = FakeNmcli(HOME_5, HOME)
        # WHEN
        self.activate(nmcli, tmp_path, 30.0, rescan=False)
        # THEN
        assert self.ups(nmcli) == [("h", "30")]

    @pytest.mark.parametrize(
        ("error", "reason", "tries"),
        [
            (fixture("activate_wrong_password.txt"), JoinReason.WRONG_PASSWORD, 1),
            (fixture("activate_not_found.txt"), JoinReason.NOT_FOUND, 2),
            # Not seen on the Pi: the text of nmcli for this reason.
            (
                "Error: Connection activation failed: IP configuration could not be reserved (x)",
                JoinReason.NO_ADDRESS,
                2,
            ),
            ("Error: Connection activation failed: (7) autre chose", JoinReason.FAILED, 2),
        ],
    )
    def test_reasons(self, tmp_path: Path, error: str, reason: JoinReason, tries: int) -> None:
        """A wrong password does not try the second profile."""
        # GIVEN
        nmcli = FakeNmcli(HOME_5, HOME)
        nmcli.answers["connection up"] = [CommandResult(4, "", error)] * 2
        # WHEN / THEN
        assert self.activate(nmcli, tmp_path) == reason
        assert len(self.ups(nmcli)) == tries
        assert nmcli.of("connection down") == []

    def test_unknown_profiles_fail(self, tmp_path: Path) -> None:
        """Nothing is tried."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN / THEN
        assert self.activate(nmcli, tmp_path) == JoinReason.FAILED
        assert self.ups(nmcli) == []

    def test_our_timeout_stops_the_attempt(self, tmp_path: Path) -> None:
        """``-w`` ran out (code 3, not seen on the Pi): NetworkManager would go on."""
        # GIVEN
        nmcli = FakeNmcli(HOME)
        nmcli.answers["connection up"] = [CommandResult(3, "", "Error: Timeout expired (60 seconds)")]
        # WHEN / THEN
        assert self.activate(nmcli, tmp_path) == JoinReason.FAILED
        assert [args[-1] for args in nmcli.of("connection down")] == ["h"]

    def test_cancelled_it_stops_the_attempt(self, tmp_path: Path) -> None:
        """Neither ``nmcli`` nor the activation goes on."""
        # GIVEN
        nmcli = FakeNmcli(HOME)
        nmcli.hanging = {"connection up"}
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            task = asyncio.create_task(made.activate(("h",), 60.0))
            while not nmcli.of("connection up"):  # noqa: ASYNC110 (the fake has no event)
                await asyncio.sleep(0)
            # WHEN
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        asyncio.run(scenario())
        # THEN
        assert nmcli.killed == ["connection up"]
        assert [args[-1] for args in nmcli.of("connection down")] == ["h"]


class TestOperations:
    def test_delete_and_prove_skip_what_is_gone(self, tmp_path: Path) -> None:
        """Code 10: the profile no longer exists."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["connection delete"] = [CommandResult(10, "", fixture("connection_show_unknown.txt"))]
        nmcli.answers["connection modify"] = [CommandResult(10, "", fixture("connection_show_unknown.txt"))]
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            # WHEN / THEN
            await made.delete(["gone"])
            await made.prove(["gone"])

        asyncio.run(scenario())

    def test_setup_wifi(self, tmp_path: Path) -> None:
        """Opened and closed by its profile name; closing a closed one is nothing (code 10, not seen on the Pi)."""
        # GIVEN
        nmcli = FakeNmcli(SETUP)
        nmcli.answers["connection down"] = [CommandResult(10, "", "Error: not an active connection.")]
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            # WHEN
            await made.open_setup()
            await made.close_setup()

        asyncio.run(scenario())
        # THEN
        assert nmcli.of("connection up")[0][-2:] == ["id", "marmotte-setup"]
        assert nmcli.of("connection down")[0][-2:] == ["id", "marmotte-setup"]

    @pytest.mark.parametrize(("join_known", "autoconnect"), [(True, "yes"), (False, "no")])
    def test_wifi_on_waits_for_the_interface(self, tmp_path: Path, join_known: bool, autoconnect: str) -> None:
        """Asked again while it is unmanaged or unavailable."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.answers["device show"] = [CommandResult(0, devices(("wlan0", state, "")), "") for state in (10, 20, 30)]
        # WHEN
        asyncio.run(control(nmcli, tmp_path).set_wifi(True, join_known=join_known))
        # THEN
        assert [args[1:] for args in nmcli.of("device set")] == [
            ["device", "set", "wlan0", "managed", "yes"],
            ["device", "set", "wlan0", "autoconnect", autoconnect],
        ]
        assert len(nmcli.of("device show")) == 3

    def test_wifi_on_gives_up_after_10_s(self, tmp_path: Path) -> None:
        """An interface that never gets ready does not block."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = devices(("wlan0", 20, ""))
        waits: list[float] = []

        async def sleep(seconds: float) -> None:
            waits.append(seconds)

        # WHEN
        asyncio.run(NmcliControl(nmcli, tmp_path, sleep=sleep).set_wifi(True))
        # THEN
        assert sum(waits) == 10.0

    def test_wifi_off_is_unmanaged(self, tmp_path: Path) -> None:
        """Never ``nmcli radio``."""
        # GIVEN
        nmcli = FakeNmcli()
        # WHEN
        asyncio.run(control(nmcli, tmp_path).set_wifi(False))
        # THEN
        assert [call.args[1:] for call in nmcli.calls] == [["device", "set", "wlan0", "managed", "no"]]

    def test_prefer_wifi_moves_the_route_of_the_cable(self, tmp_path: Path) -> None:
        """A higher metric on the cable, then back."""
        # GIVEN
        nmcli = FakeNmcli()
        made = control(nmcli, tmp_path)

        async def scenario() -> None:
            # WHEN
            await made.prefer_wifi(True)
            await made.prefer_wifi(False)

        asyncio.run(scenario())
        # THEN
        assert [" ".join(call.args[1:]) for call in nmcli.calls] == [
            "device modify eth0 ipv4.route-metric 700 ipv6.route-metric 700",
            "device reapply eth0",
        ]

    @pytest.mark.parametrize(
        ("output", "phones"), [("device_show_cable_and_setup.txt", 1), ("device_show_wifi.txt", 0)]
    )
    def test_phones_on_the_setup_wifi_only(self, tmp_path: Path, output: str, phones: int) -> None:
        """Joined as a client, the station listed is the box, not a phone."""
        # GIVEN
        nmcli = FakeNmcli()
        nmcli.devices = fixture(output)
        nmcli.iw_link = fixture("station_dump_one.txt")
        # WHEN / THEN
        assert asyncio.run(control(nmcli, tmp_path).phones()) == phones
        assert all(re.fullmatch(r"nmcli|/usr/sbin/iw", call.args[0]) for call in nmcli.calls)

    def test_a_command_that_does_not_answer(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Killed at its longest time."""
        # GIVEN
        monkeypatch.setattr("marmotte.network.utils.nmcli.COMMAND_TIMEOUT_S", 0.01)
        nmcli = FakeNmcli()
        nmcli.hanging = {"device show"}
        # WHEN / THEN
        with pytest.raises(NetworkUnavailable):
            asyncio.run(control(nmcli, tmp_path).read())
        assert nmcli.killed == ["device show"]
