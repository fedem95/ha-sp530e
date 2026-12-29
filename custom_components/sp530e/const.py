"""Constants for the SP530E integration."""

from datetime import timedelta

DOMAIN = "sp530e"

CONF_RELAY = "relay"

SCAN_INTERVAL = timedelta(seconds=30)

# How long the controller may take to join the network after the relay closes.
BOOT_TIMEOUT = 30.0
BOOT_RETRY_DELAY = 1.0
# How long to wait for Home Assistant to see the relay closed.
RELAY_TIMEOUT = 5.0

# Nominal range: the strip only knows a cold/warm mix, not real kelvins.
MIN_KELVIN = 2700
MAX_KELVIN = 6500
