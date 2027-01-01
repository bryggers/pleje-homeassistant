"""To-do platform: the tasks that are due, and what was done lately."""

from datetime import date

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, KIND_COMPLETED, SCOPE_READ, SOURCE_SKIPPED
from .coordinator import PlejeConfigEntry, PlejePart
from .entity import PlejeEntity
from .errors import translated_errors
from .models import PlejeCompletion, PlejeTask

PARALLEL_UPDATES = 1

# Completed items have IDs of their own, the task itself may be on the list again
COMPLETED_UID_PREFIX = "done-"

TASKS_DESCRIPTION = EntityDescription(key="tasks", translation_key="tasks")


def _describe(*parts: str | None) -> str | None:
    """Join what is known about a task into an item description."""
    return " · ".join(part for part in parts if part) or None


def _open_item(task: PlejeTask) -> TodoItem:
    """Convert a task into an open to-do item."""
    return TodoItem(
        uid=str(task.id),
        summary=task.titel,
        status=TodoItemStatus.NEEDS_ACTION,
        due=date.fromisoformat(task.faellig_am) if task.faellig_am else None,
        description=_describe(task.geraet_name, task.raum, task.rhythmus, task.text, task.notiz),
    )


def _completed_item(completion: PlejeCompletion) -> TodoItem:
    """Convert a completed task into a checked to-do item."""
    return TodoItem(
        uid=f"{COMPLETED_UID_PREFIX}{completion.id}",
        summary=completion.titel,
        status=TodoItemStatus.COMPLETED,
        description=_describe(completion.geraet, completion.notiz),
        completed=dt_util.start_of_local_day(date.fromisoformat(completion.am)),
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Pleje to-do list."""
    async_add_entities([PlejeTodoListEntity(entry.runtime_data, TASKS_DESCRIPTION)])


class PlejeTodoListEntity(PlejeEntity, TodoListEntity):
    """To-do list to check off and postpone maintenance tasks.

    Pleje has no one-off tasks, so items cannot be added or deleted. Descriptions
    are only declared as editable because the item dialog of Home Assistant sends
    them along with every change, and would otherwise fail to move a due date.
    """

    _write_features = (
        TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.SET_DUE_DATE_ON_ITEM
        | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    @property
    def supported_features(self) -> TodoListEntityFeature:
        """Show only read actions when the user has not enabled changes in Pleje."""
        if self.coordinator.data.info.bereich == SCOPE_READ:
            return TodoListEntityFeature(0)
        return self._write_features

    @property
    def todo_items(self) -> list[TodoItem]:
        """Return the tasks within the horizon and the ones completed lately."""
        data = self.coordinator.data
        statuses = self.coordinator.todo_statuses
        return [
            *(_open_item(task) for task in data.tasks.aufgaben if task.stand in statuses),
            *(
                _completed_item(completion)
                for completion in data.completions
                if completion.art == KIND_COMPLETED and completion.quelle != SOURCE_SKIPPED
            ),
        ]

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Complete or postpone a task, or take back its completion."""
        current = next((entry for entry in self.todo_items if entry.uid == item.uid), None)
        if current is None or current.uid is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="item_not_found"
            )

        completed = current.status is TodoItemStatus.COMPLETED
        if (
            item.summary != current.summary
            or (item.description or None) != current.description
            or (completed and item.due != current.due)
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="item_not_editable"
            )

        client = self.coordinator.client
        with translated_errors():
            if completed:
                if item.status == TodoItemStatus.COMPLETED:
                    return
                await client.async_undo_completion(
                    int(current.uid.removeprefix(COMPLETED_UID_PREFIX))
                )
            elif item.status == TodoItemStatus.COMPLETED:
                await client.async_complete_task(int(current.uid))
            elif item.due != current.due:
                await client.async_snooze_task(
                    int(current.uid), item.due.isoformat() if item.due else None
                )
            else:
                return
        await self.coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
