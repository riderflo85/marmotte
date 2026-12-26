"""Values of the autonomous network, in seconds (to be tuned on the Pi)."""

SETUP_OPEN_AFTER_S = 45.0
"""Time after the boot without a connection before the setup Wi-Fi opens."""
CONNECTING_GRACE_S = 45.0
"""Longest extra wait for a connection that is being made before the setup Wi-Fi opens."""
SETUP_OPEN_S = 300.0
"""Time the setup Wi-Fi stays open without a phone before the Pi searches again."""
SEARCH_S = 60.0
"""Length of a search between two openings of the setup Wi-Fi."""
UNTOUCHED_S = 600.0
"""In service, time without a gesture of a parent before the setup Wi-Fi closes to search."""
CABLE_ONLINE_S = 60.0
"""Time the cable has internet without a break before the Wi-Fi is turned off."""
CABLE_LOST_S = 300.0
"""Time after the cable is lost, with nothing to replace it, before the Pi acts."""
RETRY_KNOWN_S = 120.0
"""Once connected, time between two searches for a known Wi-Fi while it is missing."""
ETHERNET_INTERFACE = "eth0"
"""Name of the cable interface of the Pi."""
