"""Polling coordinator: one per target."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_COMMAND,
    CONF_HOST_KEY,
    CONF_PRIVATE_KEY,
    CONF_PRIVATE_KEY_FILE,
    CONF_SCAN_INTERVAL,
    CONF_STALE_AFTER,
    DEFAULT_COMMAND,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STALE_AFTER,
    DOMAIN,
    STATES,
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

type ForemanConfigEntry = ConfigEntry[ForemanCoordinator | ForemanPushCoordinator]


def empty_summary() -> AgentSummary:
    """Return a summary with no agents."""
    return AgentSummary(counts=dict.fromkeys(STATES, 0), by_tool={})


class ForemanPushCoordinator(DataUpdateCoordinator[AgentSummary]):
    """Hold the counts a target pushes; go stale when the pushes stop."""

    config_entry: ForemanConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ForemanConfigEntry) -> None:
        """Set up the coordinator for one push entry. It starts stale."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}")
        self.data = empty_summary()
        self.last_update_success = False
        self.last_push: datetime | None = None

    @property
    def stale_after(self) -> int:
        """Seconds without a push before the target counts as unreachable."""
        return int(self.config_entry.options.get(CONF_STALE_AFTER, DEFAULT_STALE_AFTER))

    @callback
    def push(self, summary: AgentSummary) -> None:
        """Take a freshly pushed summary."""
        self.last_push = dt_util.utcnow()
        self.async_set_updated_data(summary)

    @callback
    def check_stale(self, now: datetime) -> None:
        """Mark the target unreachable once pushes have stopped for stale_after seconds."""
        if not self.last_update_success:
            return
        if self.last_push is None or now - self.last_push > timedelta(seconds=self.stale_after):
            # Same effect as async_set_update_error, without its ERROR log line: a push
            # target going quiet (a laptop asleep or away) is normal, not a fault.
            self.last_exception = UpdateFailed(f"no push for {self.stale_after} s")
            self.last_update_success = False
            _LOGGER.info("%s went quiet: no push for %s s", self.name, self.stale_after)
            self.async_update_listeners()

    async def _async_update_data(self) -> AgentSummary:
        # Never polled: data only changes when the target pushes.
        return self.data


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
