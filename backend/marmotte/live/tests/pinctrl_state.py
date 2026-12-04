"""Reader of the line ``pinctrl get <pin>`` prints, for the tests of the Pi."""

from dataclasses import dataclass

PULLS = frozenset({"pu", "pd", "pn"})
"""The pulls ``pinctrl`` names: up, down, none."""


@dataclass(frozen=True)
class PinState:
    """What ``pinctrl get`` says of one pin."""

    pin: int
    """The number of the GPIO pin."""

    function: str
    """The function of the pin: ``ip`` (input), ``op`` (output), or an alternate function such as ``a0``."""

    pull: str | None
    """The pull of the pin (``pu``, ``pd`` or ``pn``), or ``None`` when the line does not say one."""

    level: str
    """The level read on the pin: ``hi`` or ``lo``."""


def parse_pinctrl_line(line: str) -> PinState:
    """Read a line such as ``17: op -- pn | lo // GPIO17 = output`` or ``17: ip    pn | hi // GPIO17 = input``.

    The words before ``|`` are the function, then for an output a drive column (it reads ``--`` after ``pinctrl set 17
    op dl``, not ``dl``), then the pull; the level comes after ``|``; ``//`` starts a comment. Raise ``ValueError`` for
    a line that does not have that shape.
    """
    columns, bar, level = line.split("//")[0].partition("|")
    pin, colon, words = columns.partition(":")
    functions = words.split()
    if not bar or not colon or not pin.strip().isdigit() or not functions or len(level.split()) != 1:
        raise ValueError(f"not a line of pinctrl get: {line!r}")
    pull = next((word for word in functions[1:] if word in PULLS), None)
    return PinState(pin=int(pin), function=functions[0], pull=pull, level=level.strip())
