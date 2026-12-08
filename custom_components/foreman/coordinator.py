"""Polling coordinator: one per target."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_COMMAND,
    CONF_HOST_KEY,
    CONF_PRIVATE_KEY,
    CONF_PRIVATE_KEY_FILE,
    CONF_SCAN_INTERVAL,
    DEFAULT_COMMAND,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .model import AgentSummary, ParseError, parse_output
from .ssh import (
    CommandFailed,
    ConnectFailed,
    HostKeyMismatch,
    InvalidKey,
    KeyFileUnreadable,
    read_key_file,
    run_command,
)

_LOGGER = logging.getLogger(__name__)

type ForemanConfigEntry = ConfigEntry[ForemanCoordinator]


def host_key_issue_id(entry_id: str) -> str:
    """Return the repair issue id for a target's host-key mismatch."""
    return f"host_key_mismatch_{entry_id}"


class ForemanCoordinator(DataUpdateCoordinator[AgentSummary]):
    """Fetch agent counts from one target."""

    config_entry: ForemanConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ForemanConfigEntry) -> None:
        """Set up the coordinator for one config entry."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )

    @property
    def _issue_id(self) -> str:
        return host_key_issue_id(self.config_entry.entry_id)

    async def _async_update_data(self) -> AgentSummary:
        data = self.config_entry.data
        try:
            if CONF_PRIVATE_KEY_FILE in data:
                # Read on every poll so replacing the file rotates the key.
                private_key = await self.hass.async_add_executor_job(
                    read_key_file, data[CONF_PRIVATE_KEY_FILE]
                )
            else:
                private_key = data[CONF_PRIVATE_KEY]
            stdout = await run_command(
                host=data[CONF_HOST],
                port=data[CONF_PORT],
                username=data[CONF_USERNAME],
                private_key=private_key,
                host_key=data[CONF_HOST_KEY],
                command=data.get(CONF_COMMAND, DEFAULT_COMMAND),
            )
            summary = parse_output(stdout)
        except HostKeyMismatch as err:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="host_key_mismatch",
                translation_placeholders={"name": self.config_entry.title},
            )
            raise UpdateFailed(f"host key changed: {err}") from None
        except (ConnectFailed, CommandFailed, InvalidKey, KeyFileUnreadable, ParseError) as err:
            raise UpdateFailed(str(err)) from None

        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        return summary
