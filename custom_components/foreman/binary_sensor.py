"""Needs-attention and reachability binary sensors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ForemanConfigEntry
from .entity import ForemanEntity

PARALLEL_UPDATES = 0

NEEDS_ATTENTION = BinarySensorEntityDescription(
    key="needs_attention", translation_key="needs_attention"
)
REACHABLE = BinarySensorEntityDescription(
    key="reachable",
    translation_key="reachable",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ForemanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors for one target."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            NeedsAttentionSensor(coordinator, NEEDS_ATTENTION),
            ReachableSensor(coordinator, REACHABLE),
        ]
    )


class NeedsAttentionSensor(ForemanEntity, BinarySensorEntity):
    """On while any agent is waiting on the user."""

    @property
    def is_on(self) -> bool:
        """Return whether any agent is waiting."""
        return self.coordinator.data.counts["waiting"] > 0


class ReachableSensor(ForemanEntity, BinarySensorEntity):
    """Whether the last poll succeeded. Always available."""

    @property
    def available(self) -> bool:
        """Stay available so outages show as off."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether the last poll succeeded."""
        return self.coordinator.last_update_success
