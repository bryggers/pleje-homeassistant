"""Optional sensors for individual Pleje tasks and their devices."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_DEVICE_SENSORS,
    CONF_TASK_SENSORS,
    DUE_STATUSES,
    MAX_LISTED_NAMES,
    STATUS_LATER,
    STATUS_OVERDUE,
    STATUS_SOON,
    STATUS_WEEK,
)
from .coordinator import PlejeConfigEntry, PlejeCoordinator
from .entity import PlejeEntity
from .helpers import task_label
from .models import PlejeTask

_TASK_DESCRIPTION = SensorEntityDescription(
    key="task",
    translation_key="task_detail",
    device_class=SensorDeviceClass.ENUM,
    options=["overdue", "due", "upcoming", "later", "schedule_unknown"],
)
_DEVICE_DESCRIPTION = SensorEntityDescription(
    key="device",
    translation_key="device_detail",
    device_class=SensorDeviceClass.ENUM,
    options=["overdue", "due", "ok", "schedule_unknown"],
)
_UPCOMING_STATES = {STATUS_WEEK: "upcoming", STATUS_SOON: "upcoming", STATUS_LATER: "later"}


def needs_maintenance(task: PlejeTask, today: str) -> bool:
    """Use the due date when known, or Pleje's status for undated tasks."""
    return task.due_date <= today if task.due_date else task.stand in DUE_STATUSES


def device_tasks(tasks: Iterable[PlejeTask]) -> dict[int, list[PlejeTask]]:
    """Group tasks by the ID of the associated device."""
    groups: dict[int, list[PlejeTask]] = {}
    for task in tasks:
        if task.geraet is not None:
            groups.setdefault(task.geraet.id, []).append(task)
    return groups


def _status(task: PlejeTask, today: str) -> str:
    """Return the state of a task with or without a due date."""
    if task.due_date is not None:
        if task.due_date < today:
            return "overdue"
        if task.due_date == today:
            return "due"
        return _UPCOMING_STATES.get(task.stand, "upcoming")
    if task.stand == STATUS_OVERDUE:
        return "overdue"
    if task.stand == STATUS_WEEK:
        return "due"
    return _UPCOMING_STATES.get(task.stand, "schedule_unknown")


@dataclass(frozen=True, slots=True)
class _Detail:
    """The safe subset of the snapshot exposed in Home Assistant."""

    description: SensorEntityDescription
    name: str
    state: str
    attributes: dict[str, Any]


def _task_detail(task: PlejeTask, today: str) -> _Detail:
    return _Detail(
        _TASK_DESCRIPTION,
        task_label(task.titel, task.geraet_name),
        _status(task, today),
        {
            "task_id": task.id,
            "title": task.titel,
            "device_id": task.geraet.id if task.geraet else None,
            "device": task.geraet_name,
            "due_date": task.due_date,
            "days_left": task.tage if task.due_date else None,
            "last_completed": task.letzte,
            "important": task.wichtig,
        },
    )


def _device_detail(device_id: int, name: str, tasks: list[PlejeTask], today: str) -> _Detail:
    statuses = [_status(task, today) for task in tasks]
    due = [task.titel for task in tasks if needs_maintenance(task, today)]
    if "overdue" in statuses:
        state = "overdue"
    elif due:
        state = "due"
    elif statuses and all(status == "schedule_unknown" for status in statuses):
        state = "schedule_unknown"
    else:
        state = "ok"
    next_due = min(
        (task.due_date for task in tasks if task.due_date is not None and task.due_date >= today),
        default=None,
    )
    return _Detail(
        _DEVICE_DESCRIPTION,
        name,
        state,
        {
            "device_id": device_id,
            "device": name,
            "due_tasks": len(due),
            "tasks": due[:MAX_LISTED_NAMES],
            "next_due_date": next_due,
        },
    )


@callback
def async_setup_detail_sensors(
    entry: PlejeConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Follow added and removed tasks and devices for the enabled options."""
    add_tasks = entry.options.get(CONF_TASK_SENSORS, False)
    add_devices = entry.options.get(CONF_DEVICE_SENSORS, False)
    if not (add_tasks or add_devices):
        return

    coordinator = entry.runtime_data
    current: dict[str, _Detail] = {}
    added: set[str] = set()

    @callback
    def _sync_entities() -> None:
        data = coordinator.data
        tasks = data.tasks.aufgaben
        today = data.today.heute
        current.clear()
        if add_tasks:
            current.update((f"task_{task.id}", _task_detail(task, today)) for task in tasks)
        if add_devices:
            groups = device_tasks(tasks)
            names = data.devices.copy()
            names.update(
                (device.id, device.name) for item in data.material if (device := item.geraet)
            )
            names.update(
                (device_id, group[0].geraet_name or str(device_id))
                for device_id, group in groups.items()
            )
            current.update(
                (
                    f"device_{device_id}",
                    _device_detail(device_id, name, groups.get(device_id, []), today),
                )
                for device_id, name in names.items()
            )
        new = [PlejeDetailSensor(coordinator, current, key) for key in current if key not in added]
        if new:
            added.update(current)
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(_sync_entities))
    _sync_entities()


class PlejeDetailSensor(PlejeEntity, SensorEntity):
    """Keep the identity of a task or device when its data disappears."""

    _unrecorded_attributes = frozenset({"tasks"})

    def __init__(
        self, coordinator: PlejeCoordinator, current: Mapping[str, _Detail], key: str
    ) -> None:
        detail = current[key]
        super().__init__(coordinator, detail.description)
        self._attr_unique_id = f"{coordinator.data.info.instanz_id}_{key}"
        self._current = current
        self._key = key
        self._attr_name = detail.name

    @property
    def available(self) -> bool:
        """Mark missing tasks or devices unavailable without losing their registry entry."""
        return super().available and self._key in self._current

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh the displayed name while preserving the entity ID."""
        if detail := self._current.get(self._key):
            self._attr_name = detail.name
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> str | None:
        """Return the maintenance status."""
        detail = self._current.get(self._key)
        return detail.state if detail else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return only the task or device details needed for maintenance."""
        detail = self._current.get(self._key)
        return detail.attributes if detail else {}
