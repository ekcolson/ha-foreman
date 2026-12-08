"""Foreman: AI agent status from herdr and other sources over SSH."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import CONF_TYPE, DOMAIN, TYPE_PUSH
from .coordinator import ForemanConfigEntry, ForemanCoordinator, host_key_issue_id
from .push import async_setup_push

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ForemanConfigEntry) -> bool:
    """Set up one target."""
    if entry.data.get(CONF_TYPE) == TYPE_PUSH:
        # Push targets start stale and wait for their first POST; nothing to poll.
        entry.runtime_data = await async_setup_push(hass, entry)
    else:
        coordinator = ForemanCoordinator(hass, entry)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ForemanConfigEntry) -> bool:
    """Unload one target."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ForemanConfigEntry) -> None:
    """Clear this target's repair issue when it is deleted."""
    ir.async_delete_issue(hass, DOMAIN, host_key_issue_id(entry.entry_id))


async def _async_reload(hass: HomeAssistant, entry: ForemanConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
