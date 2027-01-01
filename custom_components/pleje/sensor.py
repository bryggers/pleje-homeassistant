"""Sensor platform for the Pleje integration."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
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
    KIND_COMPLETED,
    MAX_LISTED_NAMES,
    SOURCE_SKIPPED,
    STATUS_OVERDUE,
    STATUS_SOON,
)
from .coordinator import PlejeConfigEntry, PlejeData
from .detail_sensor import async_setup_detail_sensors, device_tasks, needs_maintenance
from .entity import PlejeEntity
from .helpers import task_label
from .models import PlejeBattery, PlejeCompletion, PlejeMaterial, PlejeTask

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlejeSensorEntityDescription(SensorEntityDescription):
    """Describe a Pleje sensor entity."""

    value_fn: Callable[[PlejeData], StateType | date]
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
        "due_date": task.due_date,
        "days_left": task.tage,
    }


def _due_today(data: PlejeData) -> list[PlejeTask]:
    """Return current tasks whose due date is exactly Pleje's day."""
    return [task for task in data.tasks.aufgaben if task.due_date == data.today.heute]


def _completed_today(data: PlejeData) -> list[PlejeCompletion]:
    """Return completed maintenance, excluding skips and battery changes."""
    return [
        item
        for item in data.completions
        if item.am == data.today.heute
        and item.art == KIND_COMPLETED
        and item.quelle != SOURCE_SKIPPED
    ]


def _next_due_date(data: PlejeData) -> date | None:
    """Return the earliest known maintenance date from today onward."""
    tasks = data.tasks.aufgaben
    dates = [task.due_date for task in tasks if task.due_date is not None]
    overview_task = data.today.naechste
    if (
        overview_task is not None
        and overview_task.due_date is not None
        and all(task.id != overview_task.id for task in tasks)
    ):
        dates.append(overview_task.due_date)
    next_due = min((day for day in dates if day >= data.today.heute), default=None)
    return date.fromisoformat(next_due) if next_due is not None else None


def _awaiting_material(item: PlejeMaterial) -> bool:
    """Return whether an outstanding order covers any of the shortage."""
    return (
        bool(item.unterwegs)
        and item.fehlt_insgesamt is not None
        and item.fehlt_insgesamt > item.fehlt
    )


def _missing_material(data: PlejeData) -> int | None:
    """Never infer that a delivery to replenish stock means a present shortage."""
    total = 0
    for item in data.material:
        if item.fehlt_insgesamt is None and item.unterwegs and not item.fehlt:
            return None
        if (item.fehlt_insgesamt if item.fehlt_insgesamt is not None else item.fehlt) > 0:
            total += 1
    return total


def _maintenance_devices(data: PlejeData) -> dict[int, list[PlejeTask]]:
    """Group the due tasks by device ID."""
    return device_tasks(
        task for task in data.tasks.aufgaben if needs_maintenance(task, data.today.heute)
    )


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
    PlejeSensorEntityDescription(
        key="tasks_due_today",
        translation_key="tasks_due_today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: len(_due_today(data)),
        attrs_fn=lambda data: {
            "tasks": _names(task_label(task.titel, task.geraet_name) for task in _due_today(data)),
        },
    ),
    PlejeSensorEntityDescription(
        key="tasks_completed_today",
        translation_key="tasks_completed_today",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: len(_completed_today(data)),
        attrs_fn=lambda data: {
            "tasks": _names(task_label(item.titel, item.geraet) for item in _completed_today(data)),
        },
    ),
    PlejeSensorEntityDescription(
        key="next_due_date",
        translation_key="next_due_date",
        device_class=SensorDeviceClass.DATE,
        value_fn=_next_due_date,
        attrs_fn=lambda data: {},
    ),
    PlejeSensorEntityDescription(
        key="missing_material",
        translation_key="missing_material",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_missing_material,
        attrs_fn=lambda data: {
            "to_order": _names(item.name for item in data.material if item.fehlt > 0),
            "awaiting_delivery": _names(
                item.name for item in data.material if _awaiting_material(item)
            ),
        },
    ),
    PlejeSensorEntityDescription(
        key="pending_deliveries",
        translation_key="pending_deliveries",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: sum(len(item.unterwegs) for item in data.material),
        attrs_fn=lambda data: {
            "material": _names(item.name for item in data.material if item.unterwegs),
        },
    ),
    PlejeSensorEntityDescription(
        key="devices_needing_maintenance",
        translation_key="devices_needing_maintenance",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: len(_maintenance_devices(data)),
        attrs_fn=lambda data: {
            "devices": _names(
                tasks[0].geraet_name or str(device_id)
                for device_id, tasks in _maintenance_devices(data).items()
            ),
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
    async_setup_detail_sensors(entry, async_add_entities)


class PlejeSensorEntity(PlejeEntity, SensorEntity):
    """Sensor entity representing a Pleje counter or the next task."""

    entity_description: PlejeSensorEntityDescription

    # Lists of names are for dashboards and notifications, not for the history
    _unrecorded_attributes = frozenset(
        {"tasks", "batteries", "material", "to_order", "awaiting_delivery", "devices"}
    )

    @property
    def native_value(self) -> StateType | date:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional structured attributes."""
        return self.entity_description.attrs_fn(self.coordinator.data)
