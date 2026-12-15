"""Skip, outside Linux, the tests of the real boot clock."""

import sys

import pytest

needs_linux = pytest.mark.skipif(sys.platform != "linux", reason="the system boot clock needs /proc and CLOCK_BOOTTIME")
"""For a test that reads ``SystemBootClock``, directly or through a service started without the simulation."""
