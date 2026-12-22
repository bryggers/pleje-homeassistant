"""Sensor platform for the Pleje integration."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import MAX_LENGTH_STATE_STATE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import (
    DUE_STATUSES,
    MAX_LISTED_NAMES,
    STATUS_OVERDUE,
    STATUS_SOON,
)
from .coordinator import PlejeConfigEntry, PlejeData
from .entity import PlejeEntity
from .helpers import task_label
from .models import PlejeBattery

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlejeSensorEntityDescription(SensorEntityDescription):
    """Describe a Pleje sensor entity."""

    value_fn: Callable[[PlejeData], StateType]
    attrs_fn: Callable[[PlejeData], dict[str, Any]]


def _names(names: Iterable[str]) -> list[str]:
    """Return the first few names, to keep state attributes small."""
    return list(names)[:MAX_LISTED_NAMES]


def _tasks(data: PlejeData, statuses: Iterable[str]) -> dict[str, Any]:
    """Return the titles of tasks in the given states."""
    return {
        "tasks": _names(
            task_label(task.titel, task.geraet_name)
            for task in data.tasks.aufgaben
            if task.stand in statuses
        )
    }


def _batteries(data: PlejeData, needs_attention: Callable[[PlejeBattery], bool]) -> dict[str, Any]:
    """Return the names of batteries that need attention."""
    return {
        "batteries": _names(
            battery.name for battery in data.batteries.batterien if needs_attention(battery)
        )
    }


def _battery_count(data: PlejeData, count: int) -> int | None:
    """Return a battery count, unless Pleje has no data from Home Assistant."""
    return count if data.today.batterien_bekannt else None


def _next_task(data: PlejeData) -> str | None:
    """Return the title of the next task with a date."""
    task = data.today.naechste
    return task.titel[:MAX_LENGTH_STATE_STATE] if task is not None else None


def _next_task_details(data: PlejeData) -> dict[str, Any]:
    """Return date and device of the next task."""
    task = data.today.naechste
    if task is None:
        return {}
    return {
        "task_id": task.id,
        "device": task.geraet_name,
        "room": task.raum,
        "due_date": task.faellig_am,
        "days_left": task.tage,
    }


SENSOR_DESCRIPTIONS: tuple[PlejeSensorEntityDescription, ...] = (
    PlejeSensorEntityDescription(
        key="due_tasks",
        translation_key="due_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.today.zahlen.jetzt,
        attrs_fn=lambda data: _tasks(data, DUE_STATUSES),
    ),
    PlejeSensorEntityDescription(
        key="overdue_tasks",
        translation_key="overdue_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.today.zahlen.ueberfaellig,
        attrs_fn=lambda data: _tasks(data, {STATUS_OVERDUE}),
    ),
    PlejeSensorEntityDescription(
        key="upcoming_tasks",
        translation_key="upcoming_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.today.zahlen.bald,
        attrs_fn=lambda data: _tasks(data, {STATUS_SOON}),
    ),
    PlejeSensorEntityDescription(
        key="next_task",
        translation_key="next_task",
        value_fn=_next_task,
        attrs_fn=_next_task_details,
    ),
    PlejeSensorEntityDescription(
        key="batteries_empty",
        translation_key="batteries_empty",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _battery_count(data, data.today.batterien.leer),
        attrs_fn=lambda data: _batteries(data, lambda battery: battery.leer),
    ),
    PlejeSensorEntityDescription(
        key="batteries_low",
        translation_key="batteries_low",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: _battery_count(data, data.today.batterien.bald),
        attrs_fn=lambda data: _batteries(data, lambda battery: battery.bald),
    ),
    PlejeSensorEntityDescription(
        key="batteries_silent",
        translation_key="batteries_silent",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: _battery_count(data, data.today.batterien.still),
        attrs_fn=lambda data: _batteries(data, lambda battery: battery.still),
    ),
    PlejeSensorEntityDescription(
        key="material_to_order",
        translation_key="material_to_order",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.today.material_bestellen,
        attrs_fn=lambda data: {
            "material": _names(item.name for item in data.material if item.fehlt > 0),
            "ordered": data.today.material_unterwegs,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Pleje sensor entities."""
    async_add_entities(
        PlejeSensorEntity(entry.runtime_data, description) for description in SENSOR_DESCRIPTIONS
    )


class PlejeSensorEntity(PlejeEntity, SensorEntity):
    """Sensor entity representing a Pleje counter or the next task."""

    entity_description: PlejeSensorEntityDescription

    # Lists of names are for dashboards and notifications, not for the history
    _unrecorded_attributes = frozenset({"tasks", "batteries", "material"})

    @property
    def native_value(self) -> StateType:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional structured attributes."""
        return self.entity_description.attrs_fn(self.coordinator.data)
