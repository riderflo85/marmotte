from collections.abc import Mapping
from collections.abc import Sequence
from datetime import UTC
from datetime import datetime

from marmotte.common.enums import Mode
from marmotte.common.enums import Sensitivity
from marmotte.common.enums import Service
from marmotte.common.enums import SoundClass
from marmotte.detection.level import rms_dbfs
from marmotte.detection.mode_reader import DetectionInputs
from marmotte.detection.mode_reader import ModeReader
from marmotte.detection.mode_reader import follow_preferences
from marmotte.detection.pipeline import DetectionConfig
from marmotte.detection.pipeline import DetectionPipeline
from marmotte.detection.tests.fakes import loud_is_cry
from marmotte.detection.tests.fakes import silent
from marmotte.detection.tests.test_pipeline import noise
from marmotte.detection.types import HOP
from marmotte.detection.types import AlertEvent
from marmotte.detection.types import Audio
from marmotte.modes.utils.machine import ModeSnapshot

START = datetime(2026, 1, 1, tzinfo=UTC)
"""The time of the day given to the pipelines of these tests, as their clock: a fixed instant, the date of an alert."""
LOUD_DB = -35
"""Level of the cry in these tests: well above the floor (-55 dBFS) and above the fake classifiers' threshold."""


class _ScriptedClassifier:
    """A classifier that gives each loud slice the cry score of its turn, and nothing to a quiet one."""

    def __init__(self, cry_scores: Sequence[float]) -> None:
        self._cry_scores = cry_scores
        self.loud_slices = 0

    def scores(self, window: Audio) -> Mapping[SoundClass, float]:
        if rms_dbfs(window) <= -45.0:
            return {}
        score = self._cry_scores[self.loud_slices]
        self.loud_slices += 1
        return {SoundClass.CRY: score}


class _RecordingPipeline(DetectionPipeline):
    """A pipeline that notes each call of ``reconfigure`` instead of applying it."""

    def __init__(self) -> None:
        super().__init__(silent(), DetectionConfig(), lambda: Mode.SIESTE, lambda: START)
        self.reconfigured: list[tuple[Sensitivity, float]] = []

    def reconfigure(self, sensitivity: Sensitivity, pause_s: float) -> None:
        self.reconfigured.append((sensitivity, pause_s))


def _quiet_start(pipeline: DetectionPipeline, hops: int = 21) -> None:
    """Feed whole hops of quiet background, so that the noise floor is set and no sound is left pending."""
    pipeline.feed(noise(11, -55)[: hops * HOP])


def _feed_hops(pipeline: DetectionPipeline, loud: Audio, first_hop: int, last_hop: int) -> list[AlertEvent]:
    """Feed the hops ``first_hop`` to ``last_hop`` (excluded) of ``loud`` one by one and return the alerts decided."""
    return [alert for hop in range(first_hop, last_hop) for alert in pipeline.feed(loud[hop * HOP : (hop + 1) * HOP])]


def _feed_until_first_alert(pipeline: DetectionPipeline, loud: Audio) -> tuple[AlertEvent, int]:
    """Feed ``loud`` hop by hop up to the first alert; return it with the number of the next hop."""
    for hop in range(len(loud) // HOP):
        alerts = _feed_hops(pipeline, loud, hop, hop + 1)
        if alerts:
            return alerts[0], hop + 1
    raise AssertionError("the cry never alerted")


def _inputs(sensitivity: Sensitivity, pause_s: float) -> DetectionInputs:
    """Inputs of the detection with the given settings and a mode that does not matter here."""
    mode = ModeSnapshot(
        service=Service.SIESTE, boot_id="b1", countdown_ends_at_s=None, countdown_s=30, maintenance=False
    )
    return DetectionInputs(mode=mode, sensitivity=sensitivity, pause_s=pause_s)


class TestReconfigure:
    def test_keeps_the_sliding_window(self) -> None:
        """New thresholds judge the next slice only: the two slices already in the window still count."""
        # GIVEN
        # Two slices positive in medium (0.6), then one (0.45) positive in high (0.4) but not in medium (0.5).
        classifier = _ScriptedClassifier([0.6, 0.6, 0.45])
        pipeline = DetectionPipeline(classifier, DetectionConfig(), lambda: Mode.SIESTE, lambda: START)
        _quiet_start(pipeline)
        loud = noise(3, LOUD_DB, seed=1)
        before = _feed_hops(pipeline, loud, 0, 2)
        # WHEN
        pipeline.reconfigure(Sensitivity.HIGH, 60.0)
        alerts = _feed_hops(pipeline, loud, 2, 3)
        # THEN
        assert classifier.loud_slices == 3
        assert before == []
        assert [alert.kind for alert in alerts] == [SoundClass.CRY]

    def test_new_thresholds_apply_to_the_next_slices(self) -> None:
        """Without the new sensitivity, the same three slices give no alert: the third is below the medium threshold."""
        # GIVEN
        pipeline = DetectionPipeline(
            _ScriptedClassifier([0.6, 0.6, 0.45]), DetectionConfig(), lambda: Mode.SIESTE, lambda: START
        )
        _quiet_start(pipeline)
        # WHEN
        alerts = _feed_hops(pipeline, noise(3, LOUD_DB, seed=1), 0, 3)
        # THEN
        assert alerts == []

    def test_new_pause_applies_to_the_next_alert(self) -> None:
        """Shortening the pause after an alert lets the next one through 30 s later, not 60 s."""
        # GIVEN
        pipeline = DetectionPipeline(
            loud_is_cry(-45), DetectionConfig(pause_s=60.0), lambda: Mode.SIESTE, lambda: START
        )
        _quiet_start(pipeline)
        loud = noise(45, LOUD_DB, seed=1)
        first, next_hop = _feed_until_first_alert(pipeline, loud)
        # WHEN
        pipeline.reconfigure(Sensitivity.MEDIUM, 30.0)
        later = _feed_hops(pipeline, loud, next_hop, len(loud) // HOP)
        # THEN
        assert [alert.kind for alert in later] == [SoundClass.CRY]
        assert 30.0 <= later[0].offset_s - first.offset_s < 31.0

    def test_keeps_the_pause_in_progress(self) -> None:
        """A longer pause does not forget the last alert: the pause that was running goes on from it."""
        # GIVEN
        pipeline = DetectionPipeline(
            loud_is_cry(-45), DetectionConfig(pause_s=30.0), lambda: Mode.SIESTE, lambda: START
        )
        _quiet_start(pipeline)
        loud = noise(45, LOUD_DB, seed=1)
        _, next_hop = _feed_until_first_alert(pipeline, loud)
        # WHEN
        pipeline.reconfigure(Sensitivity.MEDIUM, 60.0)
        later = _feed_hops(pipeline, loud, next_hop, len(loud) // HOP)
        # THEN
        # 30 s would have passed by the end of the sound; 60 s have not.
        assert later == []


class TestFollowPreferences:
    def test_reconfigures_only_on_change(self) -> None:
        """Three turns with one change of setting: the pipeline is reconfigured once, with the new values."""
        # GIVEN
        current = [_inputs(Sensitivity.MEDIUM, 60.0)]
        reader = ModeReader(lambda: current[0])
        reader.refresh()
        pipeline = _RecordingPipeline()
        follow = follow_preferences(pipeline, reader, DetectionConfig(sensitivity=Sensitivity.MEDIUM, pause_s=60.0))
        # WHEN
        follow()
        current[0] = _inputs(Sensitivity.HIGH, 60.0)
        reader.refresh()
        follow()
        follow()
        # THEN
        assert pipeline.reconfigured == [(Sensitivity.HIGH, 60.0)]

    def test_does_nothing_without_inputs(self) -> None:
        """While nothing has been read, the pipeline keeps the settings it started with."""
        # GIVEN
        reader = ModeReader(lambda: _inputs(Sensitivity.HIGH, 60.0))
        pipeline = _RecordingPipeline()
        follow = follow_preferences(pipeline, reader, DetectionConfig())
        # WHEN
        follow()
        # THEN
        assert pipeline.reconfigured == []

    def test_applies_the_first_read_that_comes_after_a_failed_start(self) -> None:
        """The first read failed (the pipeline runs on the command line settings): the first one that works applies."""
        # GIVEN
        reader = ModeReader(lambda: _inputs(Sensitivity.LOW, 120.0))
        pipeline = _RecordingPipeline()
        follow = follow_preferences(pipeline, reader, DetectionConfig(sensitivity=Sensitivity.MEDIUM))
        follow()
        # WHEN
        reader.refresh()
        follow()
        follow()
        # THEN
        assert pipeline.reconfigured == [(Sensitivity.LOW, 120.0)]

    def test_applies_a_read_that_landed_after_the_pipeline_was_built(self) -> None:
        """A read that landed after the pipeline was built, before the follower was made, still reaches the pipeline."""
        # GIVEN
        built_with = DetectionConfig(sensitivity=Sensitivity.MEDIUM, pause_s=60.0)
        reader = ModeReader(lambda: _inputs(Sensitivity.HIGH, 120.0))
        pipeline = _RecordingPipeline()
        reader.refresh()
        follow = follow_preferences(pipeline, reader, built_with)
        # WHEN
        follow()
        follow()
        # THEN
        assert pipeline.reconfigured == [(Sensitivity.HIGH, 120.0)]

    def test_does_not_reconfigure_when_the_read_matches_the_pipeline(self) -> None:
        """A read equal to what the pipeline was built with changes nothing."""
        # GIVEN
        reader = ModeReader(lambda: _inputs(Sensitivity.LOW, 90.0))
        reader.refresh()
        pipeline = _RecordingPipeline()
        follow = follow_preferences(pipeline, reader, DetectionConfig(sensitivity=Sensitivity.LOW, pause_s=90.0))
        # WHEN
        follow()
        # THEN
        assert pipeline.reconfigured == []
