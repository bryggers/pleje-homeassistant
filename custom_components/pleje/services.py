"""Actions (services) for the Pleje integration."""

from collections.abc import Callable, Coroutine, Sequence
from datetime import date
from typing import Any

import probatio as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import (
    ATTR_BATTERY_ID,
    ATTR_COMPLETION_ID,
    ATTR_COST,
    ATTR_DATE,
    ATTR_DEDUCT_MATERIAL,
    ATTR_DEVICE,
    ATTR_ENTRY_ID,
    ATTR_MATERIAL_ID,
    ATTR_NAME,
    ATTR_NOTE,
    ATTR_ORDER_ID,
    ATTR_QUANTITY,
    ATTR_STATUS,
    ATTR_STOCK,
    ATTR_TASK_ID,
    ATTR_TITLE,
    ATTR_UNTIL,
    DOMAIN,
    SERVICE_BATTERY_REPLACED,
    SERVICE_COMPLETE_TASK,
    SERVICE_GET_BATTERIES,
    SERVICE_GET_MATERIAL,
    SERVICE_GET_TASKS,
    SERVICE_ORDER_ARRIVED,
    SERVICE_ORDER_MATERIAL,
    SERVICE_SET_MATERIAL_STOCK,
    SERVICE_SKIP_TASK,
    SERVICE_SNOOZE_TASK,
    SERVICE_UNDO_COMPLETION,
    TASK_STATUSES,
)
from .coordinator import PlejeConfigEntry, PlejeCoordinator, PlejePart
from .errors import translated_errors
from .helpers import task_label
from .matching import by_name, by_title
from .models import PlejeMaterial


def _iso_date(value: Any) -> str:
    """Coerce a date object or YYYY-MM-DD string into an ISO date string."""
    parsed: date = cv.date(value)
    return parsed.isoformat()


_ENTRY = {vol.Optional(ATTR_ENTRY_ID): cv.string}
_TASK = {
    **_ENTRY,
    vol.Exclusive(ATTR_TASK_ID, "task"): cv.positive_int,
    vol.Exclusive(ATTR_TITLE, "task"): cv.string,
    vol.Optional(ATTR_DEVICE): cv.string,
}
_MATERIAL = {
    **_ENTRY,
    vol.Exclusive(ATTR_MATERIAL_ID, "material"): cv.positive_int,
    vol.Exclusive(ATTR_NAME, "material"): cv.string,
}

SCHEMA_COMPLETE_TASK = vol.Schema(
    {
        **_TASK,
        vol.Optional(ATTR_DATE): _iso_date,
        vol.Optional(ATTR_NOTE): cv.string,
        vol.Optional(ATTR_COST): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Optional(ATTR_DEDUCT_MATERIAL): cv.boolean,
    }
)
SCHEMA_UNDO_COMPLETION = vol.Schema(
    {
        **_ENTRY,
        vol.Required(ATTR_COMPLETION_ID): cv.positive_int,
    }
)
SCHEMA_SNOOZE_TASK = vol.Schema({**_TASK, vol.Optional(ATTR_UNTIL): _iso_date})
SCHEMA_SKIP_TASK = vol.Schema(_TASK)
SCHEMA_BATTERY_REPLACED = vol.Schema(
    {
        **_ENTRY,
        vol.Exclusive(ATTR_BATTERY_ID, "battery"): cv.string,
        vol.Exclusive(ATTR_NAME, "battery"): cv.string,
        vol.Optional(ATTR_DATE): _iso_date,
    }
)
SCHEMA_SET_MATERIAL_STOCK = vol.Schema({**_MATERIAL, vol.Required(ATTR_STOCK): cv.positive_int})
SCHEMA_ORDER_MATERIAL = vol.Schema(
    {
        **_MATERIAL,
        vol.Optional(ATTR_QUANTITY, default=1): vol.All(vol.Coerce(int), vol.Range(min=1)),
    }
)
SCHEMA_ORDER_ARRIVED = vol.Schema(
    {
        **_ENTRY,
        vol.Exclusive(ATTR_ORDER_ID, "order"): cv.positive_int,
        vol.Exclusive(ATTR_MATERIAL_ID, "order"): cv.positive_int,
        vol.Exclusive(ATTR_NAME, "order"): cv.string,
    }
)
SCHEMA_GET_TASKS = vol.Schema(
    {
        **_ENTRY,
        vol.Optional(ATTR_STATUS): vol.All(cv.ensure_list, [vol.In(TASK_STATUSES)]),
    }
)
SCHEMA_GET = vol.Schema(_ENTRY)


def _get_coordinator(hass: HomeAssistant, entry_id: str | None) -> PlejeCoordinator:
    """Resolve the target Pleje coordinator from an optional config entry ID."""
    if entry_id is not None:
        entry: PlejeConfigEntry | None = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise _invalid("entry_not_found")
        if entry.state is not ConfigEntryState.LOADED:
            raise _invalid("entry_not_loaded")
        return entry.runtime_data

    loaded: list[PlejeConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if not loaded:
        raise _invalid("entry_not_loaded")
    if len(loaded) > 1:
        raise _invalid("entry_id_required")
    return loaded[0].runtime_data


def _invalid(key: str, **placeholders: str) -> ServiceValidationError:
    """Return a translated error for a call that makes no sense."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _only[T](matches: Sequence[T], name: str, describe: Callable[[T], str]) -> T:
    """Return the only match, or explain why there is no such thing."""
    if not matches:
        raise _invalid("name_not_found", name=name)
    if len(matches) > 1:
        raise _invalid(
            "name_ambiguous", name=name, matches=", ".join(describe(match) for match in matches)
        )
    return matches[0]


async def _async_task_id(coordinator: PlejeCoordinator, call: ServiceCall) -> int:
    """Return the task a call is about, looking up its title if necessary."""
    if (task_id := call.data.get(ATTR_TASK_ID)) is not None:
        return int(task_id)
    if (title := call.data.get(ATTR_TITLE)) is None:
        raise _invalid("task_missing")
    tasks = (await coordinator.client.async_get_tasks()).aufgaben
    return _only(
        by_title(tasks, title, call.data.get(ATTR_DEVICE)),
        title,
        lambda task: f"{task_label(task.titel, task.geraet_name)} [{task.id}]",
    ).id


async def _async_material(coordinator: PlejeCoordinator, call: ServiceCall) -> PlejeMaterial:
    """Return the material a call is about, looking up its name if necessary."""
    material_id: int | None = call.data.get(ATTR_MATERIAL_ID)
    name: str | None = call.data.get(ATTR_NAME)
    if material_id is None and name is None:
        raise _invalid("material_missing")
    material = await coordinator.client.async_get_material()
    if name is not None:
        matches = by_name(material, name, lambda item: item.name)
    else:
        matches = [item for item in material if item.id == material_id]
    return _only(matches, name or str(material_id), lambda item: f"{item.name} [{item.id}]")


async def _async_complete_task(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    result = await coordinator.client.async_complete_task(
        await _async_task_id(coordinator, call),
        completed_on=call.data.get(ATTR_DATE),
        note=call.data.get(ATTR_NOTE),
        cost=call.data.get(ATTR_COST),
        deduct_material=call.data.get(ATTR_DEDUCT_MATERIAL),
    )
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
    return result.to_dict()


async def _async_undo_completion(
    coordinator: PlejeCoordinator, call: ServiceCall
) -> dict[str, Any]:
    result = await coordinator.client.async_undo_completion(call.data[ATTR_COMPLETION_ID])
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
    return result


async def _async_snooze_task(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    task = await coordinator.client.async_snooze_task(
        await _async_task_id(coordinator, call), call.data.get(ATTR_UNTIL)
    )
    await coordinator.async_refresh_parts(PlejePart.TASKS)
    return {"aufgabe": task.to_dict()}


async def _async_skip_task(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    result = await coordinator.client.async_skip_task(await _async_task_id(coordinator, call))
    await coordinator.async_refresh_parts(PlejePart.TASKS)
    return result.to_dict()


async def _async_battery_replaced(
    coordinator: PlejeCoordinator, call: ServiceCall
) -> dict[str, Any]:
    battery_id = call.data.get(ATTR_BATTERY_ID)
    if battery_id is None:
        if (name := call.data.get(ATTR_NAME)) is None:
            raise _invalid("battery_missing")
        batteries = (await coordinator.client.async_get_batteries()).batterien
        battery_id = _only(
            by_name(batteries, name, lambda battery: battery.name),
            name,
            lambda battery: f"{battery.name} [{battery.id}]",
        ).id
    result = await coordinator.client.async_battery_replaced(battery_id, call.data.get(ATTR_DATE))
    await coordinator.async_refresh_parts(PlejePart.BATTERIES)
    return result.to_dict()


async def _async_set_material_stock(
    coordinator: PlejeCoordinator, call: ServiceCall
) -> dict[str, Any]:
    material = await _async_material(coordinator, call)
    result = await coordinator.client.async_set_material_stock(material.id, call.data[ATTR_STOCK])
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
    return result.to_dict()


async def _async_order_material(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    material = await _async_material(coordinator, call)
    result = await coordinator.client.async_order_material(material.id, call.data[ATTR_QUANTITY])
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
    return result


async def _async_order_arrived(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    if (order_id := call.data.get(ATTR_ORDER_ID)) is None:
        material = await _async_material(coordinator, call)
        if not material.unterwegs:
            raise _invalid("nothing_ordered", name=material.name)
        order_id = _only(
            material.unterwegs,
            material.name,
            lambda order: f"{order.bestellt_am} [{order.id}]",
        ).id
    result = await coordinator.client.async_order_arrived(order_id)
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)
    return result


async def _async_get_tasks(coordinator: PlejeCoordinator, call: ServiceCall) -> dict[str, Any]:
    return (await coordinator.client.async_get_tasks(call.data.get(ATTR_STATUS))).to_dict()


async def _async_get_batteries(coordinator: PlejeCoordinator, _: ServiceCall) -> dict[str, Any]:
    return (await coordinator.client.async_get_batteries()).to_dict()


async def _async_get_material(coordinator: PlejeCoordinator, _: ServiceCall) -> dict[str, Any]:
    return {"material": [item.to_dict() for item in await coordinator.client.async_get_material()]}


type _Handler = Callable[[PlejeCoordinator, ServiceCall], Coroutine[Any, Any, dict[str, Any]]]

_ACTIONS: dict[str, tuple[_Handler, vol.Schema, SupportsResponse]] = {
    SERVICE_COMPLETE_TASK: (
        _async_complete_task,
        SCHEMA_COMPLETE_TASK,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_UNDO_COMPLETION: (
        _async_undo_completion,
        SCHEMA_UNDO_COMPLETION,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_SNOOZE_TASK: (_async_snooze_task, SCHEMA_SNOOZE_TASK, SupportsResponse.OPTIONAL),
    SERVICE_SKIP_TASK: (_async_skip_task, SCHEMA_SKIP_TASK, SupportsResponse.OPTIONAL),
    SERVICE_BATTERY_REPLACED: (
        _async_battery_replaced,
        SCHEMA_BATTERY_REPLACED,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_SET_MATERIAL_STOCK: (
        _async_set_material_stock,
        SCHEMA_SET_MATERIAL_STOCK,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_ORDER_MATERIAL: (
        _async_order_material,
        SCHEMA_ORDER_MATERIAL,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_ORDER_ARRIVED: (
        _async_order_arrived,
        SCHEMA_ORDER_ARRIVED,
        SupportsResponse.OPTIONAL,
    ),
    SERVICE_GET_TASKS: (_async_get_tasks, SCHEMA_GET_TASKS, SupportsResponse.ONLY),
    SERVICE_GET_BATTERIES: (_async_get_batteries, SCHEMA_GET, SupportsResponse.ONLY),
    SERVICE_GET_MATERIAL: (_async_get_material, SCHEMA_GET, SupportsResponse.ONLY),
}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register all Pleje domain actions."""

    def _register(
        name: str, handler: _Handler, schema: vol.Schema, supports_response: SupportsResponse
    ) -> None:
        async def _handle(call: ServiceCall) -> ServiceResponse:
            coordinator = _get_coordinator(hass, call.data.get(ATTR_ENTRY_ID))
            with translated_errors():
                return await handler(coordinator, call)

        hass.services.async_register(
            DOMAIN, name, _handle, schema=schema, supports_response=supports_response
        )

    for name, (handler, schema, supports_response) in _ACTIONS.items():
        _register(name, handler, schema, supports_response)
