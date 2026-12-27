import pytest
from pydantic import ValidationError

from marmotte.network.schemas.network import ChooseNetworkIn


class TestPassword:
    """NetworkManager counts the bytes of a password, not its characters."""

    @pytest.mark.parametrize("password", ["é" * 4, "é" * 31 + "a", "a" * 63, "0" * 64])
    def test_takes_8_to_63_bytes(self, password: str) -> None:
        """Accented letters count twice."""
        # GIVEN / WHEN
        chosen = ChooseNetworkIn(ssid="Maison", password=password)
        # THEN
        assert chosen.password == password

    @pytest.mark.parametrize("password", ["é" * 63, "é" * 32, "a" * 7])
    def test_refuses_the_others(self, password: str) -> None:
        """63 accented letters are 126 bytes."""
        # GIVEN / WHEN / THEN
        with pytest.raises(ValidationError, match="8 to 63"):
            ChooseNetworkIn(ssid="Maison", password=password)
