"""Fake camera of the PC, run by go2rtc (`exec:`): `python -m marmotte.live.fake_camera --run-dir <folder>`.

Writes an animated test pattern (ffmpeg `testsrc2`, H.264 baseline, 25 frames per second, at the pace of real time) on
its standard output, which go2rtc reads, as `rpicam-vid` does on the Pi. It follows the simulation file of the run
folder, the one the services read (`manage.py simulate camera ok|failed`): with the camera `failed` it does not start,
or stops, as an unplugged camera would; go2rtc starts it again at its own pace. It stops on SIGINT (the `#killsignal=2`
of go2rtc) and on SIGTERM. It does not need Django.
"""

import argparse
import contextlib
import logging
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from collections.abc import Generator
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import FrameType

from marmotte.common.enums import ComponentStatus
from marmotte.common.simulation import SimulationState
from marmotte.common.simulation import read_simulation

ENCODER_COMMAND: tuple[str, ...] = (
    "ffmpeg",
    "-hide_banner",
    "-loglevel",
    "error",
    "-re",
    "-f",
    "lavfi",
    "-i",
    "testsrc2=size=1280x720:rate=25",
    "-c:v",
    "libx264",
    "-preset",
    "ultrafast",
    "-tune",
    "zerolatency",
    "-profile:v",
    "baseline",
    "-g",
    "50",
    "-bf",
    "0",
    "-f",
    "h264",
    "-",
)
"""The encoder: ffmpeg writes a test pattern as raw H.264 (a key frame every 2 s, no B-frame) on its standard output."""

POLL_S = 0.5
"""Seconds between two reads of the simulation file (and the longest wait before a signal is acted on)."""

STOP_TIMEOUT_S = 2.0
"""Seconds the encoder gets to stop after SIGTERM, before it is killed with SIGKILL."""

# Named after the module, not ``__name__``: run with -m, this module is "__main__".
logger = logging.getLogger("marmotte.live.fake_camera")


@dataclass
class _StopRequest:
    """Whether SIGINT or SIGTERM asked the camera to stop."""

    requested: bool = False
    """Set by the signal handler. A plain flag rather than a ``threading.Event``: the handler runs in the main thread
    between two bytecodes, whatever the loop is doing, and setting an ``Event`` takes a lock that is not reentrant, so a
    second signal arriving inside the first handler would block the process for good."""


@contextlib.contextmanager
def _stop_requested() -> Generator[_StopRequest]:
    """Yield a flag set by SIGINT or SIGTERM while the block runs, then put the old handlers back.

    The handler only sets the flag: the loop of the camera sees it at its next turn and stops the encoder itself.
    Must run in the main thread, the only one that may set a signal handler.
    """
    stop = _StopRequest()

    def request_stop(_signal_number: int, _frame: FrameType | None) -> None:
        stop.requested = True

    previous_int = signal.signal(signal.SIGINT, request_stop)
    previous_term = signal.signal(signal.SIGTERM, request_stop)
    try:
        yield stop
    finally:
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)


def _stop_encoder(encoder: subprocess.Popen[bytes]) -> None:
    """Stop the encoder if it still runs: SIGTERM, then SIGKILL after ``STOP_TIMEOUT_S``; wait for it either way."""
    if encoder.poll() is not None:
        return
    encoder.terminate()
    try:
        encoder.wait(timeout=STOP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        logger.warning("The encoder ignores SIGTERM, killing it")
        encoder.kill()
        encoder.wait()


def run_fake_camera(
    run_dir: Path,
    command: Sequence[str] = ENCODER_COMMAND,
    *,
    poll_s: float = POLL_S,
    read_state: Callable[[Path], SimulationState] = read_simulation,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run the encoder as long as the simulated camera of ``run_dir`` is not ``failed``, and return the exit code.

    The encoder inherits the standard output (go2rtc reads it). Returns 1 without launching it if the camera is
    ``failed`` at the start, or after having stopped it if the camera fails later; returns the code of the encoder if it
    stops by itself; returns 0 after having stopped it on SIGINT or SIGTERM (even if the encoder, which may have got
    the same signal, had already exited). The state is read every ``poll_s`` seconds, with ``read_state``; ``sleep``
    waits between two reads.
    """
    if read_state(run_dir).camera is ComponentStatus.FAILED:
        logger.info("Simulated camera failed: not starting")
        return 1
    with _stop_requested() as stop:
        logger.info("Starting the test pattern")
        # No standard input: ffmpeg would otherwise read the keys it finds there.
        encoder = subprocess.Popen(command, stdin=subprocess.DEVNULL)
        try:
            while True:
                # Before the encoder: a Ctrl+C on the process group also stops ffmpeg, which may exit (255) before the
                # camera looks at its flag, and that is still a stop that was asked for, not an encoder that failed.
                if stop.requested:
                    logger.info("Stop requested")
                    return 0
                exit_code = encoder.poll()
                if exit_code is not None:
                    logger.info("The encoder stopped with code %d", exit_code)
                    return exit_code
                if read_state(run_dir).camera is ComponentStatus.FAILED:
                    logger.info("Simulated camera failed: stopping")
                    return 1
                sleep(poll_s)
        finally:
            _stop_encoder(encoder)


def main(argv: Sequence[str] | None = None) -> int:
    """Command line of the fake camera: read ``--run-dir``, set the log up, run the camera and return its exit code."""
    parser = argparse.ArgumentParser(prog="python -m marmotte.live.fake_camera", description=__doc__)
    parser.add_argument(
        "--run-dir", type=Path, required=True, metavar="PATH", help="run folder that holds the simulation file"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(message)s")
    return run_fake_camera(args.run_dir)


if __name__ == "__main__":
    sys.exit(main())
