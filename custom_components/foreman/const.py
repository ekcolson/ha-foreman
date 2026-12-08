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

# Push targets: status arrives by webhook instead of an SSH poll. SSH entries carry
# no type key, so entries made before push targets existed need no migration.
CONF_TYPE: Final = "type"
TYPE_SSH: Final = "ssh"
TYPE_PUSH: Final = "push"
CONF_WEBHOOK_ID: Final = "webhook_id"
CONF_STALE_AFTER: Final = "stale_after"
DEFAULT_STALE_AFTER: Final = 180
MIN_STALE_AFTER: Final = 60
MAX_STALE_AFTER: Final = 900
STALE_CHECK_INTERVAL: Final = 30
