"""Constants for the Foreman integration."""

from typing import Final

DOMAIN: Final = "foreman"

STATES: Final[tuple[str, ...]] = ("working", "waiting", "idle", "done", "unknown")

DEFAULT_COMMAND: Final = "herdr agent list"
DEFAULT_SCAN_INTERVAL: Final = 30
MIN_SCAN_INTERVAL: Final = 10
MAX_SCAN_INTERVAL: Final = 300
COMMAND_TIMEOUT: Final = 10

CONF_PRIVATE_KEY: Final = "private_key"
CONF_PRIVATE_KEY_FILE: Final = "private_key_file"
CONF_HOST_KEY: Final = "host_key"
CONF_COMMAND: Final = "command"
CONF_SCAN_INTERVAL: Final = "scan_interval"
