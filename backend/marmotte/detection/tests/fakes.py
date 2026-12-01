"""Fakes for the tests: classifiers (the decision chain is tested without the model), a boot clock, inputs read."""

from collections.abc import Callable
from collections.abc import Mapping

from marmotte.common.boot import BootReading
from marmotte.common.enums import Sensitivity
from marmotte.common.enums import Service
from marmotte.common.enums import SoundClass
from marmotte.detection.level import rms_dbfs
from marmotte.detection.mode_reader import DetectionInputs
from marmotte.detection.types import Audio
from marmotte.modes.utils.machine import ModeSnapshot

CURRENT_BOOT = "b2"
"""Identifier of the boot the tests are running in."""


class FakeClassifier:
    """A classifier that applies a rule to each slice it gets."""

    def __init__(self, rule: Callable[[Audio], Mapping[SoundClass, float]]) -> None:
        self._rule = rule
        self.calls = 0

    def scores(self, window: Audio) -> Mapping[SoundClass, float]:
        self.calls += 1
        return self._rule(window)


def loud_is_cry(threshold_db: float) -> FakeClassifier:
    """A slice louder than `threshold_db` is a cry (score 0.9); anything else is nothing."""
    return FakeClassifier(lambda window: {SoundClass.CRY: 0.9} if rms_dbfs(window) > threshold_db else {})


def silent() -> FakeClassifier:
    """A classifier that never recognizes anything."""
    return FakeClassifier(lambda window: {})


class FixedBootClock:
    """A boot clock that says the current boot started ``uptime_s`` seconds ago, and that a test moves by hand."""

    def __init__(self, uptime_s: float) -> None:
        self.uptime_s = uptime_s

    def read(self) -> BootReading:
        return BootReading(boot_id=CURRENT_BOOT, uptime_s=self.uptime_s)


def detection_inputs(
    service: Service = Service.SIESTE,
    countdown_ends_at_s: float | None = None,
    sensitivity: Sensitivity = Sensitivity.MEDIUM,
    pause_s: float = 60.0,
) -> DetectionInputs:
    """Inputs of the detection for the current boot, whose start the web service has done."""
    mode = ModeSnapshot(
        service=service,
        boot_id=CURRENT_BOOT,
        countdown_ends_at_s=countdown_ends_at_s,
        countdown_s=30,
        maintenance=False,
    )
    return DetectionInputs(mode=mode, sensitivity=sensitivity, pause_s=pause_s)
