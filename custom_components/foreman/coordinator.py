"""Polling coordinator: one per target."""

from __future__ import annotations

import logging
from dataclasses import dataclass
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
from .model import (
    SESSION_ENDED,
    AgentSummary,
    ParseError,
    SessionEvent,
    parse_output,
    summarise_states,
)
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


# Bound on the sessions one push target can make us track.
MAX_SESSIONS = 50


@dataclass
class _Session:
    tool: str
    state: str
    seq: int
    seen: datetime


class ForemanPushCoordinator(DataUpdateCoordinator[AgentSummary]):
    """Hold the counts a target pushes; go stale when the pushes stop.

    A target pushes either whole agent lists (snapshots) or one session's state at a
    time (session events). Session events are kept in a table, in memory only: after a
    restart the target's heartbeats rebuild it.
    """

    config_entry: ForemanConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ForemanConfigEntry) -> None:
        """Set up the coordinator for one push entry. It starts stale."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}")
        self.data = empty_summary()
        self.last_update_success = False
        self.last_push: datetime | None = None
        self._sessions: dict[str, _Session] = {}

    @property
    def stale_after(self) -> int:
        """Seconds without a push before the target counts as unreachable."""
        return int(self.config_entry.options.get(CONF_STALE_AFTER, DEFAULT_STALE_AFTER))

    @callback
    def push(self, summary: AgentSummary) -> None:
        """Take a freshly pushed summary. It replaces any session table."""
        self._sessions.clear()
        self.last_push = dt_util.utcnow()
        self.async_set_updated_data(summary)

    @callback
    def push_event(self, event: SessionEvent) -> bool:
        """Take one session's state. Return False if refused (too many sessions)."""
        now = dt_util.utcnow()
        session = self._sessions.get(event.session)
        if event.state == SESSION_ENDED:
            if session is not None and event.seq >= session.seq:
                del self._sessions[event.session]
        elif session is None:
            if len(self._sessions) >= MAX_SESSIONS:
                return False
            self._sessions[event.session] = _Session(event.tool, event.state, event.seq, now)
        else:
            session.seen = now
            if event.seq >= session.seq:
                session.tool, session.state, session.seq = event.tool, event.state, event.seq
        self.last_push = now
        self.async_set_updated_data(self._session_summary())
        return True

    def _session_summary(self) -> AgentSummary:
        return summarise_states([(s.tool, s.state) for s in self._sessions.values()])

    @callback
    def check_stale(self, now: datetime) -> None:
        """Drop quiet sessions; mark the target unreachable once pushes have stopped."""
        cutoff = now - timedelta(seconds=self.stale_after)
        quiet = [key for key, s in self._sessions.items() if s.seen < cutoff]
        for key in quiet:
            del self._sessions[key]
        if quiet and self.last_update_success:
            self.data = self._session_summary()
            self.async_update_listeners()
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
        # Never polled: data only changes when the target pushes. A manual refresh
        # (homeassistant.update_entity) must not make quiet, stale counts look fresh.
        now = dt_util.utcnow()
        self.check_stale(now)
        if self.last_push is None or now - self.last_push > timedelta(seconds=self.stale_after):
            raise UpdateFailed(f"no push for {self.stale_after} s")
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
