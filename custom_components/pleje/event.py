"""Event platform for what happens in Pleje."""

from dataclasses import dataclass
from typing import Any

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    SOURCE_DETECTED,
    SOURCE_MANUAL,
    SOURCE_SKIPPED,
    SSE_EVENT_BATTERY_REPLACED,
    SSE_EVENT_TASK_COMPLETED,
    SSE_EVENT_TASK_DUE,
    STATUS_OVERDUE,
    STATUS_WEEK,
)
from .coordinator import PlejeConfigEntry
from .entity import PlejeEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlejeEventEntityDescription(EventEntityDescription):
    """Describe a Pleje event entity."""

    sse_event_type: str
    # Field of the payload that decides on the event type, and its values. The
    # first event type also stands for values this version does not know.
    type_field: str
    types: dict[str, str]


EVENT_DESCRIPTIONS: tuple[PlejeEventEntityDescription, ...] = (
    PlejeEventEntityDescription(
        key="task_due",
        translation_key="task_due",
        event_types=["due", "overdue"],
        sse_event_type=SSE_EVENT_TASK_DUE,
        type_field="stand",
        types={STATUS_WEEK: "due", STATUS_OVERDUE: "overdue"},
    ),
    PlejeEventEntityDescription(
        key="task_completed",
        translation_key="task_completed",
        event_types=["manual", "detected", "skipped"],
        sse_event_type=SSE_EVENT_TASK_COMPLETED,
        type_field="quelle",
        types={
            SOURCE_MANUAL: "manual",
            SOURCE_DETECTED: "detected",
            SOURCE_SKIPPED: "skipped",
        },
    ),
    PlejeEventEntityDescription(
        key="battery_replaced",
        translation_key="battery_replaced",
        event_types=["manual", "detected"],
        sse_event_type=SSE_EVENT_BATTERY_REPLACED,
        type_field="quelle",
        types={SOURCE_MANUAL: "manual", SOURCE_DETECTED: "detected"},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Pleje event entities."""
    async_add_entities(
        PlejeEventEntity(entry.runtime_data, description) for description in EVENT_DESCRIPTIONS
    )


class PlejeEventEntity(PlejeEntity, EventEntity):
    """Event entity triggered by Pleje SSE events."""

    entity_description: PlejeEventEntityDescription

    async def async_added_to_hass(self) -> None:
        """Subscribe to coordinator SSE event notifications."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_event_listener(
                self.entity_description.sse_event_type,
                self._async_handle_event,
            )
        )

    @callback
    def _async_handle_event(self, payload: dict[str, Any]) -> None:
        """Record an incoming SSE event on the entity."""
        description = self.entity_description
        value = str(payload.get(description.type_field))
        self._trigger_event(description.types.get(value, self.event_types[0]), payload)
        self.async_write_ha_state()
