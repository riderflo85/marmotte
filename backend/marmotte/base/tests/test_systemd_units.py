import re
from pathlib import Path

import pytest

from marmotte.network.constants import SETUP_ADDRESS

SYSTEM_DIR = Path(__file__).parents[4] / "system"
"""The ``system`` folder of the repository, sent to the Pi by ``just prepare-pi``."""

COMMANDS = {
    "marmotte-web": "uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3",
    "marmotte-detection": "python -m marmotte.detection --alsa micro",
    "marmotte-notifications": "python -m marmotte.notifications",
}
"""The command of each unit, run from the virtual environment of the back."""
WATCHDOGS = {"marmotte-web": 30, "marmotte-detection": 15, "marmotte-notifications": 15}
"""Seconds without a sign of life after which systemd restarts each program."""


@pytest.mark.parametrize("name", list(COMMANDS))
class TestUnits:
    def test_starts_without_network_nor_uv(self, name: str) -> None:
        """A unit never waits for the network nor starts through uv, which could want internet."""
        # GIVEN
        text = (SYSTEM_DIR / "marmotte" / f"{name}.service").read_text()
        # WHEN
        lines = [line for line in text.splitlines() if not line.startswith("#")]
        # THEN
        assert "network-online.target" not in "\n".join(lines)
        assert "uv run" not in "\n".join(lines)
        assert "After=NetworkManager.service" in lines
        assert f"ExecStart=@HOME@/marmotte/backend/.venv/bin/{COMMANDS[name]}" in lines

    def test_is_restarted_for_ever_once_the_back_is_deployed(self, name: str) -> None:
        """A unit is skipped until the back is deployed, then restarted without any limit."""
        # GIVEN
        text = (SYSTEM_DIR / "marmotte" / f"{name}.service").read_text()
        # WHEN
        unit, service = text.split("[Service]")
        service, install = service.split("[Install]")
        # THEN
        assert "StartLimitIntervalSec=0" in unit.splitlines()
        assert "ConditionPathExists=@HOME@/marmotte/backend/.venv/bin/python" in unit.splitlines()
        assert {"User=@USER@", "WorkingDirectory=@HOME@/marmotte/backend", "Restart=always", "RestartSec=5"} <= set(
            service.splitlines()
        )
        assert "WantedBy=multi-user.target" in install.splitlines()

    def test_has_only_the_known_fields(self, name: str) -> None:
        """Every field of a unit is one that prepare-pi.sh fills."""
        # GIVEN
        text = (SYSTEM_DIR / "marmotte" / f"{name}.service").read_text()
        # WHEN
        fields = set(re.findall(r"@[A-Z_]+@", text))
        # THEN
        assert fields <= {"@USER@", "@GROUP@", "@HOME@"}


class TestStopOfTheWeb:
    def test_only_uvicorn_is_told_to_stop(self) -> None:
        """A ``systemctl reboot`` run by the web is not killed by the stop that it asks for."""
        # GIVEN
        text = (SYSTEM_DIR / "marmotte" / "marmotte-web.service").read_text()
        # WHEN
        service = text.split("[Service]")[1].split("[Install]")[0].splitlines()
        # THEN
        assert "KillMode=mixed" in service


def quoted_actions(rule: str) -> list[str]:
    """The actions listed in ``var actions`` of a polkit rule, sorted."""
    listed = re.search(r"var actions = \[([^\]]*)\]", rule)
    assert listed is not None
    return sorted(re.findall(r'"([^"]+)"', listed[1]))


@pytest.mark.parametrize(("name", "watchdog_s"), WATCHDOGS.items())
class TestWatchdog:
    def test_is_restarted_when_it_gives_no_sign_of_life(self, name: str, watchdog_s: int) -> None:
        """systemd waits for ``READY=1``, then for a sign of life; a program killed says where it was stuck."""
        # GIVEN
        text = (SYSTEM_DIR / "marmotte" / f"{name}.service").read_text()
        # WHEN
        service = text.split("[Service]")[1].split("[Install]")[0].splitlines()
        # THEN
        assert {
            "Type=notify",
            f"WatchdogSec={watchdog_s}",
            "TimeoutStartSec=300",
            "Environment=PYTHONFAULTHANDLER=1",
        } <= set(service)


class TestPolkitRule:
    def test_polkit_rule_names_the_three_units_only(self) -> None:
        """The polkit rule lets the Marmotte user start, stop and restart the three units, and no other."""
        # GIVEN
        text = (SYSTEM_DIR / "polkit" / "50-marmotte.rules").read_text()
        # WHEN
        units = re.findall(r'"([\w@.-]+\.service)"', text.split("polkit.addRule(")[1])
        verbs = re.search(r"var verbs = \[([^\]]*)\]", text)
        # THEN
        assert sorted(units) == sorted(f"{name}.service" for name in COMMANDS)
        assert verbs is not None
        assert re.findall(r'"([^"]+)"', verbs[1]) == ["start", "stop", "restart"]
        rule = " ".join(text.split("polkit.addRule(")[1].split("});")[0].split())
        assert (
            'if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "@USER@" && '
            'units.indexOf(action.lookup("unit")) >= 0 && verbs.indexOf(action.lookup("verb")) >= 0) {'
        ) in rule
        assert rule.count("polkit.Result.YES") == 1

    def test_polkit_rule_lets_go2rtc_be_restarted_and_nothing_else(self) -> None:
        """The web service restarts a stuck go2rtc: that verb on that unit, neither stop nor start."""
        # GIVEN
        text = (SYSTEM_DIR / "polkit" / "50-marmotte.rules").read_text()
        # WHEN
        rules = [rule for rule in text.split("polkit.addRule(")[1:] if "go2rtc.service" in rule]
        # THEN
        assert len(rules) == 1
        rule = " ".join(rules[0].split("});")[0].split())
        assert (
            'if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "@USER@" && '
            'action.lookup("unit") == "go2rtc.service" && action.lookup("verb") == "restart") {'
        ) in rule
        assert rule.count("polkit.Result.YES") == 1
        assert text.count("go2rtc.service") == 1

    def test_polkit_rule_gives_the_four_network_rights_only(self) -> None:
        """The web service gets four rights of NetworkManager, never the one that cuts the radio."""
        # GIVEN
        text = (SYSTEM_DIR / "polkit" / "50-marmotte.rules").read_text()
        # WHEN
        rules = [rule for rule in text.split("polkit.addRule(")[1:] if "org.freedesktop.NetworkManager" in rule]
        # THEN
        assert len(rules) == 1
        assert quoted_actions(rules[0]) == [
            f"org.freedesktop.NetworkManager.{right}"
            for right in ("network-control", "settings.modify.system", "wifi.scan", "wifi.share.protected")
        ]
        assert "enable-disable-wifi" not in text
        assert text.count("polkit.addRule(") == 4
        assert 'if (subject.user == "@USER@" && actions.indexOf(action.id) >= 0) {' in rules[0]
        assert rules[0].count("polkit.Result.YES") == 1

    def test_polkit_rule_lets_the_pi_be_rebooted_and_nothing_else_of_logind(self) -> None:
        """The web service may reboot the Pi, even with an SSH session open: never power it off, nor pass a lock."""
        # GIVEN
        text = (SYSTEM_DIR / "polkit" / "50-marmotte.rules").read_text()
        # WHEN
        rules = [rule for rule in text.split("polkit.addRule(")[1:] if "org.freedesktop.login1" in rule]
        # THEN
        assert len(rules) == 1
        assert quoted_actions(rules[0]) == [
            "org.freedesktop.login1.reboot",
            "org.freedesktop.login1.reboot-multiple-sessions",
        ]
        assert text.count("org.freedesktop.login1.") == 2
        rule = " ".join(rules[0].split("});")[0].split())
        assert 'if (subject.user == "@USER@" && actions.indexOf(action.id) >= 0) {' in rule
        assert rule.count("polkit.Result.YES") == 1


class TestSetupWifiDns:
    def test_every_name_leads_to_the_babyphone_and_nothing_is_asked_elsewhere(self) -> None:
        """The three lines seen to be needed on the Pi."""
        # GIVEN
        text = (SYSTEM_DIR / "networkmanager" / "marmotte-dnsmasq.conf").read_text()
        # WHEN
        lines = [line for line in text.splitlines() if line and not line.startswith("#")]
        # THEN
        assert lines == [f"address=/#/{SETUP_ADDRESS}", "local=/#/", "no-resolv"]
