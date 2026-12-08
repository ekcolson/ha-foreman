"""Diagnostics for Foreman, with everything identifying redacted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .const import (
    CONF_COMMAND,
    CONF_HOST_KEY,
    CONF_PRIVATE_KEY,
    CONF_PRIVATE_KEY_FILE,
    CONF_WEBHOOK_ID,
)
from .coordinator import ForemanConfigEntry

TO_REDACT = {
    CONF_WEBHOOK_ID,
    CONF_PRIVATE_KEY,
    CONF_PRIVATE_KEY_FILE,
    CONF_HOST_KEY,
    CONF_HOST,
    CONF_USERNAME,
    CONF_COMMAND,
    CONF_NAME,
    "unique_id",
    "title",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ForemanConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for one target."""
    coordinator = entry.runtime_data
    summary = coordinator.data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "summary": (
            {"counts": dict(summary.counts), "by_tool": dict(summary.by_tool)}
            if summary is not None
            else None
        ),
    }
