import numpy as np
import pytest

from marmotte.detection.audio import ArraySource
from marmotte.detection.audio import PacedSource
from marmotte.detection.types import HOP
from marmotte.detection.types import SAMPLE_RATE


class _FakeTime:
    """A clock and a sleep that go together: sleeping moves the clock, and the test never waits."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept_s = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept_s += seconds
        self.now += seconds


class TestPacedSource:
    def test_sleeps_to_match_real_time(self) -> None:
        """The first chunk comes at once; the second waits until the time of the first one has passed."""
        # GIVEN
        fake_time = _FakeTime()
        source = PacedSource(
            ArraySource(np.zeros(3 * HOP, dtype=np.float32)), monotonic=fake_time.monotonic, sleep=fake_time.sleep
        )
        # WHEN
        first = source.read(HOP)
        slept_after_first_s = fake_time.slept_s
        second = source.read(HOP)
        # THEN
        assert first is not None
        assert second is not None
        assert len(first) == len(second) == HOP
        assert slept_after_first_s == 0.0
        assert fake_time.slept_s == pytest.approx(HOP / SAMPLE_RATE)

    def test_does_not_sleep_when_late(self) -> None:
        """When the processing took longer than the sound, the next chunk is not delayed more."""
        # GIVEN
        fake_time = _FakeTime()
        source = PacedSource(
            ArraySource(np.zeros(3 * HOP, dtype=np.float32)), monotonic=fake_time.monotonic, sleep=fake_time.sleep
        )
        source.read(HOP)
        # WHEN: the loop was busy for a whole second.
        fake_time.now += 1.0
        source.read(HOP)
        # THEN
        assert fake_time.slept_s == 0.0

    def test_end_of_source_is_none(self) -> None:
        """At the end of the sound, the source gives None and does not sleep."""
        # GIVEN
        fake_time = _FakeTime()
        source = PacedSource(
            ArraySource(np.zeros(HOP, dtype=np.float32)), monotonic=fake_time.monotonic, sleep=fake_time.sleep
        )
        source.read(HOP)
        # WHEN
        end = source.read(HOP)
        # THEN
        assert end is None
        assert fake_time.slept_s == 0.0

    def test_close_closes_the_source(self) -> None:
        """Closing the paced source closes the source behind it."""

        # GIVEN
        class Spy(ArraySource):
            closed = False

            def close(self) -> None:
                self.closed = True

        inner = Spy(np.zeros(HOP, dtype=np.float32))
        # WHEN
        PacedSource(inner).close()
        # THEN
        assert inner.closed
