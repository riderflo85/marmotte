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
"""In service or with a known network seen, time without a gesture before the setup Wi-Fi closes to search."""
CABLE_ONLINE_S = 60.0
"""Time the cable has internet without a break before the Wi-Fi is turned off."""
CABLE_LOST_S = 300.0
"""Time after the cable is lost, with nothing to replace it, before the Pi acts."""
RETRY_KNOWN_S = 120.0
"""Once connected, time between two searches for a known Wi-Fi while it is missing."""
SETUP_SEARCH_POLL_S = 60.0
"""Time between two searches made with the setup Wi-Fi open."""
ETHERNET_INTERFACE = "eth0"
"""Name of the cable interface of the Pi."""
WIFI_INTERFACE = "wlan0"
"""Name of the Wi-Fi interface of the Pi."""
SETUP_PROFILE = "marmotte-setup"
"""Name of the profile of the setup Wi-Fi, made by ``prepare-pi``."""
SETUP_SSID = "Marmotte"
"""Name of the setup Wi-Fi."""
SCAN_TIMEOUT_S = 20.0
"""Longest search for the networks around."""
INTERNET_TIMEOUT_S = 5.0
"""Longest internet test of an interface."""
SETUP_ADDRESS = "10.42.0.1"
"""Address of the Pi on its setup Wi-Fi, where the setup page is served."""
SETUP_PASSWORD_LENGTH = 12
"""Signs of the password of the setup Wi-Fi, drawn from the alphabet of the codes."""
NETWORK_POLL_S = 5.0
"""Time between two rounds of the network watcher."""
INTERNET_POLL_S = 30.0
"""Time between two internet tests of an interface."""
INTERNET_LOST_TESTS = 3
"""Failed tests in a row on the link used before the babyphone says it has no internet."""
JOIN_DELAY_S = 2.0
"""Time left to the answer to reach the phone before the setup Wi-Fi closes under it."""
JOIN_TIMEOUT_S = 60.0
"""Longest try of a network chosen by a parent."""
KNOWN_TRY_S = 30.0
"""Longest try of one known network during a search."""
KNOWN_TRIES_S = 120.0
"""Longest time a search spends trying the known networks."""
FAREWELL_S = 20.0
"""Longest wait of the reset button for the goodbyes to leave before the networks are wiped."""
FAREWELL_POLL_S = 1.0
"""Time between two looks at the goodbyes during that wait."""
