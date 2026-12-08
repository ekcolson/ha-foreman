"""Agent count sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ForemanConfigEntry
from .entity import ForemanEntity
from .model import AgentSummary

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ForemanSensorDescription(SensorEntityDescription):
    """Describes a count sensor."""

    value_fn: Callable[[AgentSummary], int]


def _count(state: str) -> ForemanSensorDescription:
    return ForemanSensorDescription(
        key=state,
        translation_key=state,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda summary: summary.counts[state],
    )


SENSORS: tuple[ForemanSensorDescription, ...] = (
    ForemanSensorDescription(
        key="agents",
        translation_key="agents",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda summary: summary.total,
    ),
    *(_count(state) for state in ("working", "waiting", "idle", "done")),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ForemanConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up count sensors for one target."""
    async_add_entities(ForemanSensor(entry.runtime_data, description) for description in SENSORS)


class ForemanSensor(ForemanEntity, SensorEntity):
    """One agent count."""

    entity_description: ForemanSensorDescription

    @property
    def native_value(self) -> int:
        """Return the count."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return per-tool counts on the total sensor."""
        if self.entity_description.key != "agents":
            return None
        return {"by_tool": dict(self.coordinator.data.by_tool)}
