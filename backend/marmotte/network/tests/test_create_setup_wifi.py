"""The ``create_setup_wifi`` command on a fake ``nmcli``: no command is started."""

import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from django.core.management import CommandError
from django.core.management import call_command
from pytest_django import Settings

from marmotte.nest.utils.codes import CODE_ALPHABET
from marmotte.network.management.commands import create_setup_wifi
from marmotte.network.tests.test_nmcli import OK
from marmotte.network.tests.test_nmcli import FakeNmcli
from marmotte.network.utils.command import CommandResult
from marmotte.network.utils.nmcli_output import Profile

OLD = Profile("old", "marmotte-setup", False, "Marmotte", False, True)
REFUSED = CommandResult(1, "", "Error: no.")


@pytest.fixture
def nmcli(monkeypatch: pytest.MonkeyPatch) -> FakeNmcli:
    """Put a fake ``nmcli`` in place of the real one, for a command that has no other way in."""
    fake = FakeNmcli()
    monkeypatch.setattr(create_setup_wifi, "run_command", fake)
    return fake


def run(capsys: pytest.CaptureFixture[str], *options: str) -> dict[str, str]:
    call_command("create_setup_wifi", "--json", *options)
    return json.loads(capsys.readouterr().out)


def typed_password(nmcli: FakeNmcli) -> str:
    return next(call.stdin for call in nmcli.calls if call.stdin is not None).split("\n")[1]


def names(profiles: Sequence[Profile]) -> list[tuple[str, str]]:
    return [(profile.uuid, profile.name) for profile in profiles]


class TestCreateSetupWifi:
    def test_creates_the_profile_tried_on_the_pi(self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str]) -> None:
        """An access point on channel 6, never joined by itself, under its own name once complete."""
        # WHEN
        run(capsys)
        # THEN
        [args] = nmcli.of("connection add")
        assert dict(zip(args[5::2], args[6::2], strict=True)) == {
            "ifname": "wlan0",
            "con-name": "marmotte-setup-new",
            "802-11-wireless.ssid": "Marmotte",
            "connection.autoconnect": "no",
            "802-11-wireless.mode": "ap",
            "802-11-wireless.band": "bg",
            "802-11-wireless.channel": "6",
            "802-11-wireless.powersave": "2",
            "802-11-wireless-security.key-mgmt": "wpa-psk",
            "802-11-wireless-security.proto": "rsn",
            "802-11-wireless-security.pairwise": "ccmp",
            "802-11-wireless-security.group": "ccmp",
            "ipv4.method": "shared",
            "ipv4.addresses": "10.42.0.1/24",
            "ipv6.method": "disabled",
        }
        assert [profile.name for profile in nmcli.profiles.values()] == ["marmotte-setup"]

    def test_password_is_shown_once_and_is_never_an_argument(
        self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
    ) -> None:
        """12 signs of the drawn codes, on the standard input of ``nmcli`` and on the output only."""
        # WHEN
        call_command("create_setup_wifi")
        # THEN
        out, err = capsys.readouterr()
        password = typed_password(nmcli)
        assert len(password) == 12
        assert set(password) <= set(CODE_ALPHABET)
        assert out.count(password) == 1
        assert "Marmotte" in out
        assert "http://10.42.0.1" in out
        assert password not in err + caplog.text
        for call in nmcli.calls:
            assert password not in " ".join([*call.args, *call.env.values()])

    def test_json_alone_on_the_output(self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str]) -> None:
        """What ``just setup-wifi`` pipes to the QR code."""
        # WHEN
        shown = run(capsys)
        # THEN
        assert shown == {"ssid": "Marmotte", "password": typed_password(nmcli)}

    def test_leaves_the_history_of_the_web_service_alone(
        self, nmcli: FakeNmcli, settings: Settings, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The web service runs meanwhile: the command has a folder of its own, removed afterwards."""
        # GIVEN
        web: Path = settings.RUN_DIR / "nmcli-edit"
        web.mkdir(parents=True)
        (web / "nmcli-history").write_text("in use")
        # WHEN
        run(capsys)
        # THEN
        [used] = [Path(call.env["XDG_CACHE_HOME"]) for call in nmcli.calls if "XDG_CACHE_HOME" in call.env]
        assert used != web
        assert (web / "nmcli-history").read_text() == "in use"
        assert list(settings.RUN_DIR.iterdir()) == [web]

    def test_an_existing_profile_is_kept(self, nmcli: FakeNmcli) -> None:
        """Without ``--replace``, nothing is changed."""
        # GIVEN
        nmcli.profiles = {"old": OLD}
        # WHEN / THEN
        with pytest.raises(CommandError, match="--replace"):
            call_command("create_setup_wifi")
        assert names(list(nmcli.profiles.values())) == [("old", "marmotte-setup")]
        assert {nmcli.verb(call.args) for call in nmcli.calls} == {"connection show"}

    def test_replace_removes_the_old_one_last(self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str]) -> None:
        """The new profile is complete before the old one goes, and one setup Wi-Fi is left."""
        # GIVEN
        nmcli.profiles = {"old": OLD}
        # WHEN
        run(capsys, "--replace")
        # THEN
        [(uuid, name)] = names(list(nmcli.profiles.values()))
        assert (uuid != "old", name) == (True, "marmotte-setup")
        verbs = [nmcli.verb(call.args) for call in nmcli.calls if nmcli.verb(call.args) != "connection show"]
        assert verbs == ["connection add", "connection edit", "connection modify", "connection delete"]

    @pytest.mark.parametrize(
        "failure",
        [
            {"connection add": [REFUSED]},
            {"connection edit": [CommandResult(0, "Error: Failed to save.\n", "")]},
            {"connection modify": [REFUSED]},
            {"connection delete": [REFUSED]},
        ],
    )
    def test_a_failed_replace_keeps_the_old_one(
        self,
        nmcli: FakeNmcli,
        capsys: pytest.CaptureFixture[str],
        failure: dict[str, list[CommandResult]],
    ) -> None:
        """The new one is deleted, and no password is printed."""
        # GIVEN
        nmcli.profiles = {"old": OLD}
        nmcli.answers = failure
        # WHEN / THEN
        with pytest.raises(CommandError, match="NetworkManager"):
            call_command("create_setup_wifi", "--replace")
        assert names(list(nmcli.profiles.values())) == [("old", "marmotte-setup")]
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize("listed", [True, False])
    def test_the_new_one_stays_when_the_old_one_went_without_a_word(
        self, monkeypatch: pytest.MonkeyPatch, listed: bool
    ) -> None:
        """``delete`` failed although the profile is gone: deleting the new one too would leave no setup Wi-Fi."""

        # GIVEN
        class Silent(FakeNmcli):
            def answer(self, verb: str, args: list[str]) -> CommandResult:
                result = super().answer(verb, args)
                gone = "old" not in self.profiles
                return REFUSED if verb == "connection delete" or (gone and not listed) else result

        silent = Silent(OLD)
        monkeypatch.setattr(create_setup_wifi, "run_command", silent)
        # WHEN
        with pytest.raises(CommandError):
            call_command("create_setup_wifi", "--replace")
        # THEN
        assert [profile.name for profile in silent.profiles.values()] == ["marmotte-setup"]

    def test_a_draft_left_by_a_killed_run_is_removed(
        self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """It holds nothing of use."""
        # GIVEN
        nmcli.profiles = {"draft": Profile("draft", "marmotte-setup-new", False, "Marmotte", False, True)}
        # WHEN
        run(capsys)
        # THEN
        assert "draft" not in nmcli.profiles
        assert [profile.name for profile in nmcli.profiles.values()] == ["marmotte-setup"]

    @pytest.mark.parametrize("answer", [OK, REFUSED, None], ids=["no identifier", "refused", "timeout"])
    def test_an_add_that_failed_after_the_fact_leaves_no_draft(
        self, monkeypatch: pytest.MonkeyPatch, answer: CommandResult | None
    ) -> None:
        """NetworkManager made the profile, the identifier was never read: it goes, and the old one stays."""

        # GIVEN
        class Late(FakeNmcli):
            def answer(self, verb: str, args: list[str]) -> CommandResult:
                result = super().answer(verb, args)
                if verb != "connection add":
                    return result
                if answer is None:
                    raise TimeoutError
                return answer

        late = Late(OLD)
        monkeypatch.setattr(create_setup_wifi, "run_command", late)
        # WHEN
        with pytest.raises(CommandError):
            call_command("create_setup_wifi", "--replace")
        # THEN
        assert names(list(late.profiles.values())) == [("old", "marmotte-setup")]

    def test_replace_removes_every_old_one(self, nmcli: FakeNmcli, capsys: pytest.CaptureFixture[str]) -> None:
        """Two profiles of the same name leave only the new one."""
        # GIVEN
        nmcli.profiles = {"old": OLD, "older": replace(OLD, uuid="older")}
        # WHEN
        run(capsys, "--replace")
        # THEN
        [(uuid, name)] = names(list(nmcli.profiles.values()))
        assert (uuid not in ("old", "older"), name) == (True, "marmotte-setup")
