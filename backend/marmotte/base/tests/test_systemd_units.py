import re
from pathlib import Path

import pytest

SYSTEM_DIR = Path(__file__).parents[4] / "system"
"""The ``system`` folder of the repository, sent to the Pi by ``just prepare-pi``."""

COMMANDS = {
    "marmotte-web": "uvicorn marmotte.asgi:application --timeout-graceful-shutdown 3",
    "marmotte-detection": "python -m marmotte.detection --alsa micro",
    "marmotte-notifications": "python -m marmotte.notifications",
}
"""The command of each unit, run from the virtual environment of the back."""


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


class TestPolkitRule:
    def test_polkit_rule_names_the_three_units_only(self) -> None:
        """The polkit rule lets the Marmotte user start, stop and restart the three units, and no other."""
        # GIVEN
        text = (SYSTEM_DIR / "polkit" / "50-marmotte.rules").read_text()
        # WHEN
        units = re.findall(r'"([\w@.-]+\.service)"', text)
        verbs = re.search(r"var verbs = \[([^\]]*)\]", text)
        # THEN
        assert sorted(units) == sorted(f"{name}.service" for name in COMMANDS)
        assert verbs is not None
        assert re.findall(r'"([^"]+)"', verbs[1]) == ["start", "stop", "restart"]
        assert 'subject.user == "@USER@"' in text
        assert 'action.id == "org.freedesktop.systemd1.manage-units"' in text
        assert 'units.indexOf(action.lookup("unit")) >= 0' in text
        assert 'verbs.indexOf(action.lookup("verb")) >= 0' in text
