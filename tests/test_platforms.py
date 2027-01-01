"""Tests for all Pleje entity platforms."""

from datetime import date, datetime, timedelta
from typing import Any

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.const import (
    CONF_DEVICE_SENSORS,
    CONF_TASK_SENSORS,
    CONF_TODO_HORIZON,
    DOMAIN,
    PLATFORMS,
    TODO_HORIZON_DUE_AND_SOON,
)
from custom_components.pleje.models import PlejeSseEvent
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.calendar import (
    DOMAIN as CALENDAR_DOMAIN,
    CalendarEvent,
)
from homeassistant.components.todo import (
    ATTR_DESCRIPTION,
    ATTR_DUE_DATE,
    ATTR_ITEM,
    ATTR_RENAME,
    ATTR_STATUS,
    DOMAIN as TODO_DOMAIN,
    TodoServices,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import (
    BASE_URL,
    BATTERIES_PAYLOAD,
    CALENDAR_PAYLOAD,
    COMPLETE_RESULT,
    COMPLETIONS_PAYLOAD,
    INSTANCE_ID,
    MATERIAL_PAYLOAD,
    TASK_OVERDUE,
    TASKS_PAYLOAD,
    TODAY,
    TODAY_PAYLOAD,
    features,
    make_entry,
    mock_standard_endpoints,
    requests,
    setup_entry,
    task,
)

API = f"{BASE_URL}/api/v1"
TODO = "todo.pleje_musterhaus_tasks"
CALENDAR = "calendar.pleje_musterhaus_maintenance"
BUTTON = "button.pleje_musterhaus_put_missing_batteries_on_the_shopping_list"

pytestmark = pytest.mark.usefixtures("disable_sse")


@pytest.fixture(autouse=True)
def frozen_today(freezer: FrozenDateTimeFactory) -> None:
    """Stay on the day of the payloads: still the 22nd here, not yet in UTC."""
    freezer.move_to("2026-12-21T23:30:00+00:00")


def get_state(hass: HomeAssistant, entity_id: str) -> State:
    """Return a state that has to exist."""
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def get_items(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Return the items of the to-do list."""
    response = await hass.services.async_call(
        TODO_DOMAIN,
        TodoServices.GET_ITEMS,
        target={ATTR_ENTITY_ID: TODO},
        blocking=True,
        return_response=True,
    )
    assert response is not None
    items: Any = response[TODO]
    return list(items["items"])


async def update_item(hass: HomeAssistant, item: str, **changes: Any) -> None:
    """Change an item of the to-do list."""
    await hass.services.async_call(
        TODO_DOMAIN,
        TodoServices.UPDATE_ITEM,
        {ATTR_ITEM: item, **changes},
        target={ATTR_ENTITY_ID: TODO},
        blocking=True,
    )


def test_sensors_come_first() -> None:
    """Test sensors know the new values when a binary sensor starts an automation."""
    assert PLATFORMS.index(Platform.SENSOR) < PLATFORMS.index(Platform.BINARY_SENSOR)


async def test_todo_items(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test due tasks are open, completed ones checked, all with their details."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    assert get_state(hass, TODO).state == "3"
    assert await get_items(hass) == [
        {
            "summary": "Filter tauschen",
            "uid": "9",
            "status": "needs_action",
            "due": "2026-12-16",
            "description": "Lüftung · Hauswirtschaft · halbjährlich · seit 6 Tagen · Klasse F7",
        },
        {
            "summary": "Entkalken",
            "uid": "12",
            "status": "needs_action",
            "description": "Kaffeemaschine · Küche · alle 200 Getränke · noch 34 Getränke",
        },
        {
            "summary": "Sieb reinigen",
            "uid": "14",
            "status": "needs_action",
            "due": "2026-12-27",
            "description": "Geschirrspüler · monatlich · in 5 Tagen",
        },
        # Neither the skipped task nor the battery with the same ID are listed
        {
            "summary": "Lager ölen",
            "uid": "done-7",
            "status": "completed",
            "description": "Lüftung · Zwei Tropfen",
            "completed": "2026-12-21T00:00:00+01:00",
        },
    ]


async def test_todo_horizon(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test the option adds the tasks of the next 30 days."""
    entry = make_entry(options={CONF_TODO_HORIZON: TODO_HORIZON_DUE_AND_SOON})
    await setup_entry(hass, aioclient_mock, entry)
    assert [item["uid"] for item in await get_items(hass)] == ["9", "12", "14", "21", "done-7"]


async def test_todo_complete_postpone_and_undo(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test what the check box and the due date of an item do in Pleje."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/9/erledigen", json=COMPLETE_RESULT)
    aioclient_mock.post(f"{API}/aufgaben/14/verschieben", json={"aufgabe": TASK_OVERDUE})
    aioclient_mock.delete(f"{API}/erledigt/7", json={"id": 7, "zurueckgenommen": True})

    # The card only sends the title along with the check box
    await update_item(hass, "9", **{ATTR_RENAME: "Filter tauschen", ATTR_STATUS: "completed"})
    assert requests(aioclient_mock, "POST", "/aufgaben/9/erledigen") == [{}]

    # The dialog sends all fields, changed or not
    [item] = [item for item in await get_items(hass) if item["uid"] == "14"]
    dialog = {
        ATTR_RENAME: item["summary"],
        ATTR_STATUS: item["status"],
        ATTR_DESCRIPTION: item["description"],
    }
    await update_item(hass, "14", **dialog, **{ATTR_DUE_DATE: "2026-12-30"})
    await update_item(hass, "14", **dialog, **{ATTR_DUE_DATE: None})
    assert requests(aioclient_mock, "POST", "/aufgaben/14/verschieben") == [
        {"bis": "2026-12-30"},
        {"bis": None},
    ]

    await update_item(hass, "done-7", **{ATTR_STATUS: "needs_action"})
    assert len(requests(aioclient_mock, "DELETE", "/erledigt/7")) == 1

    # Each of the four changes was followed by a refresh of the list
    assert len(requests(aioclient_mock, "GET", "/aufgaben")) == 1 + 4

    # Saving without a change asks nothing of Pleje
    calls = aioclient_mock.call_count
    await update_item(hass, "14", **dialog, **{ATTR_DUE_DATE: item["due"]})
    await update_item(hass, "done-7", **{ATTR_STATUS: "completed"})
    assert aioclient_mock.call_count == calls


@pytest.mark.parametrize(
    ("item", "changes"),
    [
        ("9", {ATTR_RENAME: "Filter reinigen"}),
        ("9", {ATTR_DESCRIPTION: "Neue Notiz"}),
        ("9", {ATTR_DESCRIPTION: None, ATTR_STATUS: "completed"}),
        ("done-7", {ATTR_DUE_DATE: "2026-12-30"}),
    ],
)
async def test_todo_refuses_other_changes(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    item: str,
    changes: dict[str, Any],
) -> None:
    """Test a change Pleje cannot take over is refused, not lost."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    calls = aioclient_mock.call_count
    with pytest.raises(ServiceValidationError) as err:
        await update_item(hass, item, **changes)
    assert err.value.translation_key == "item_not_editable"
    assert aioclient_mock.call_count == calls


async def test_todo_has_no_create_and_delete(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test Home Assistant does not offer what Pleje does not have."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    for service in (TodoServices.ADD_ITEM, TodoServices.REMOVE_ITEM):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                TODO_DOMAIN,
                service,
                {ATTR_ITEM: "Filter tauschen"},
                target={ATTR_ENTITY_ID: TODO},
                blocking=True,
            )


@pytest.mark.parametrize(
    ("answer", "expected", "key"),
    [
        ({"status": 403, "json": {"fehler": "x"}}, HomeAssistantError, "insufficient_scope"),
        ({"status": 401, "json": {"fehler": "x"}}, HomeAssistantError, "invalid_auth"),
        ({"status": 409, "json": {"fehler": "Geht nicht"}}, ServiceValidationError, "api_error"),
        ({"status": 500, "json": {"fehler": "Oje"}}, HomeAssistantError, "api_error"),
        ({"exc": aiohttp.ClientError("down")}, HomeAssistantError, "cannot_connect"),
    ],
)
async def test_todo_reports_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    answer: dict[str, Any],
    expected: type[HomeAssistantError],
    key: str,
) -> None:
    """Test errors are translated, a key that may only read gets its own."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/9/erledigen", **answer)
    with pytest.raises(expected) as err:
        await update_item(hass, "9", **{ATTR_STATUS: "completed"})
    assert type(err.value) is expected
    assert err.value.translation_key == key


async def test_todo_item_that_is_gone(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test an item someone else has completed in the meantime."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    entity = hass.data[TODO_DOMAIN].get_entity(TODO)
    assert entity is not None
    item = entity.todo_items[0]
    item.uid = "99"
    with pytest.raises(ServiceValidationError) as err:
        await entity.async_update_todo_item(item)
    assert err.value.translation_key == "item_not_found"


async def test_calendar(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test the entity shows what is due today, or else the next date."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    state = get_state(hass, CALENDAR)
    assert state.state == STATE_ON
    assert state.attributes["message"] == "Filter tauschen (Lüftung)"
    assert state.attributes["location"] == "Hauswirtschaft"
    assert state.attributes["description"] == "halbjährlich"
    assert state.attributes["all_day"] is True
    # Today is the local day, and the window follows the option
    [query] = [
        call[1].query for call in aioclient_mock.mock_calls if call[1].path.endswith("/kalender")
    ]
    assert query == {"von": "2026-12-22", "bis": "2027-03-22"}

    async def _state_with(entries: list[dict[str, Any]]) -> State:
        aioclient_mock.clear_requests()
        mock_standard_endpoints(aioclient_mock, kalender={**CALENDAR_PAYLOAD, "eintraege": entries})
        await mock_config_entry.runtime_data.async_refresh()
        return get_state(hass, CALENDAR)

    state = await _state_with(CALENDAR_PAYLOAD["eintraege"][:2])
    assert state.state == STATE_OFF
    assert state.attributes["message"] == "Filter tauschen (Dunstabzug)"
    assert state.attributes["start_time"] == "2027-01-10 00:00:00"

    state = await _state_with(CALENDAR_PAYLOAD["eintraege"][:1])
    assert state.state == STATE_OFF
    assert "message" not in state.attributes


async def test_calendar_events(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test long ranges are split, and completed tasks are marked."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    entity = hass.data[CALENDAR_DOMAIN].get_entity(CALENDAR)
    assert entity is not None
    zone = dt_util.get_default_time_zone()

    async def _get(start: datetime, end: datetime) -> tuple[list[CalendarEvent], list[Any]]:
        aioclient_mock.clear_requests()
        mock_standard_endpoints(aioclient_mock)
        events = await entity.async_get_events(hass, start, end)
        return events, [dict(call[1].query) for call in aioclient_mock.mock_calls]

    # A range up to midnight does not include the day that begins then
    events, queries = await _get(
        datetime(2026, 12, 1, tzinfo=zone), datetime(2027, 1, 11, tzinfo=zone)
    )
    assert queries == [{"von": "2026-12-01", "bis": "2027-01-10"}]
    assert [(event.start, event.end, event.summary) for event in events] == [
        (date(2026, 12, 21), date(2026, 12, 22), "✓ Lager ölen (Lüftung)"),
        (date(2027, 1, 10), date(2027, 1, 11), "Filter tauschen (Dunstabzug)"),
        (date(2026, 12, 22), date(2026, 12, 23), "Filter tauschen (Lüftung)"),
    ]

    _, queries = await _get(
        datetime(2026, 1, 1, tzinfo=zone), datetime(2028, 1, 1, 12, tzinfo=zone)
    )
    assert queries == [
        {"von": "2026-01-01", "bis": "2027-02-04"},
        {"von": "2027-02-05", "bis": "2028-01-01"},
    ]
    for query in queries:
        days = date.fromisoformat(query["bis"]) - date.fromisoformat(query["von"])
        assert days < timedelta(days=400)

    events, queries = await _get(
        datetime(2026, 12, 2, tzinfo=zone), datetime(2026, 12, 2, tzinfo=zone)
    )
    assert events == queries == []

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/kalender", exc=aiohttp.ClientError("down"))
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_get_events(
            hass, datetime(2026, 12, 1, tzinfo=zone), datetime(2026, 12, 2, tzinfo=zone)
        )
    assert err.value.translation_key == "cannot_connect"


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_sensors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test numbers, the next task, and the names behind them."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)

    def _check(key: str, value: str, **attributes: Any) -> None:
        state = get_state(hass, f"sensor.pleje_musterhaus_{key}")
        assert state.state == value, key
        for name, expected in attributes.items():
            assert state.attributes[name] == expected

    _check(
        "due_tasks",
        "3",
        tasks=[
            "Filter tauschen (Lüftung)",
            "Entkalken (Kaffeemaschine)",
            "Sieb reinigen (Geschirrspüler)",
        ],
    )
    _check("overdue_tasks", "1", tasks=["Filter tauschen (Lüftung)"])
    _check("upcoming_tasks", "1", tasks=["Filter tauschen (Dunstabzug)"])
    _check(
        "next_task",
        "Filter tauschen",
        task_id=9,
        device="Lüftung",
        room="Hauswirtschaft",
        due_date="2026-12-16",
        days_left=-6,
    )
    _check("empty_batteries", "1", batteries=["Fenster Bad"])
    _check("batteries_running_low", "2", batteries=["Fenster Küche", "Taster Flur"])
    _check("batteries_without_a_sign_of_life", "3", batteries=["Rauchmelder", "Rauchmelder"])
    _check("material_to_order", "1", material=["Filterset"], ordered=1)

    for key, state in (
        ("task_overdue", STATE_ON),
        ("important_task_overdue", STATE_ON),
        ("live_connection", STATE_OFF),
    ):
        assert get_state(hass, f"binary_sensor.pleje_musterhaus_{key}").state == state


async def test_today_and_device_counts(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Use Pleje's day, exclude skips, and count distinct device IDs."""
    today = "2026-12-23"
    due = task(40, "Prüfen", "woche", faellig_am=today, notiz="Private note")
    same_name = task(
        41, "Reinigen", "woche", faellig_am=today, geraet={"id": 71, "name": "Lüftung"}
    )
    undated = task(42, "Zähler prüfen", "ueberfaellig", geraet={"id": 72, "name": "Pumpe"})
    completed, skipped, battery = COMPLETIONS_PAYLOAD["eintraege"]
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        heute={**TODAY_PAYLOAD, "heute": today},
        aufgaben={
            **TASKS_PAYLOAD,
            "aufgaben": [*TASKS_PAYLOAD["aufgaben"], due, same_name, undated],
        },
        erledigt={
            "eintraege": [
                completed,
                *({**item, "am": today} for item in (completed, skipped, battery)),
            ],
        },
    )
    due_state = get_state(hass, "sensor.pleje_musterhaus_tasks_due_today")
    assert due_state.state == "2"
    assert due_state.attributes["tasks"] == ["Prüfen (Lüftung)", "Reinigen (Lüftung)"]
    done_state = get_state(hass, "sensor.pleje_musterhaus_tasks_completed_today")
    assert done_state.state == "1"
    assert done_state.attributes["tasks"] == ["Lager ölen (Lüftung)"]
    devices = get_state(hass, "sensor.pleje_musterhaus_devices_needing_maintenance")
    assert devices.state == "4"
    assert devices.attributes["devices"] == ["Lüftung", "Kaffeemaschine", "Lüftung", "Pumpe"]
    assert get_state(hass, "sensor.pleje_musterhaus_next_due_date").state == today


@pytest.mark.parametrize("dated_task", [True, False])
async def test_next_due_date_ignores_overdue_calendar_entries(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    dated_task: bool,
) -> None:
    """Use actual due dates, even when the calendar moves overdue tasks to today."""
    tasks = TASKS_PAYLOAD["aufgaben"] if dated_task else [TASK_OVERDUE]
    await setup_entry(
        hass, aioclient_mock, mock_config_entry, aufgaben={**TASKS_PAYLOAD, "aufgaben": tasks}
    )
    state = get_state(hass, "sensor.pleje_musterhaus_next_due_date")
    assert state.state == ("2026-12-27" if dated_task else STATE_UNKNOWN)
    assert state.attributes["device_class"] == "date"


@pytest.mark.parametrize("legacy", [False, True])
async def test_material_sensors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    legacy: bool,
) -> None:
    """Count orders separately from shortages, including partially covered ones."""
    filterset, descaler, oil = MATERIAL_PAYLOAD["material"]
    material = [filterset, descaler, oil]
    if not legacy:
        material = [
            {**filterset, "fehlt_insgesamt": 2},
            {**descaler, "fehlt_insgesamt": 1},
            {
                **oil,
                "fehlt_insgesamt": 0,
                "unterwegs": [
                    {"id": 7, "menge": 8, "bestellt_am": TODAY},
                ],
            },
        ]
    await setup_entry(hass, aioclient_mock, mock_config_entry, material={"material": material})
    missing = get_state(hass, "sensor.pleje_musterhaus_missing_material")
    assert missing.state == (STATE_UNKNOWN if legacy else "2")
    assert missing.attributes["to_order"] == ["Filterset"]
    assert missing.attributes["awaiting_delivery"] == ([] if legacy else ["Filterset", "Entkalker"])
    deliveries = get_state(hass, "sensor.pleje_musterhaus_pending_deliveries")
    assert deliveries.state == ("3" if legacy else "4")
    assert deliveries.attributes["material"] == (
        ["Filterset", "Entkalker"] if legacy else ["Filterset", "Entkalker", "Silikonöl"]
    )


@pytest.mark.parametrize(
    ("connected", "expected"), [(True, STATE_ON), (False, STATE_OFF), (None, STATE_UNKNOWN)]
)
async def test_pleje_ha_connection(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    connected: bool | None,
    expected: str,
) -> None:
    """Report Pleje's connection to Home Assistant independently of SSE."""
    today = dict(TODAY_PAYLOAD)
    if connected is not None:
        today["ha_verbunden"] = connected
    await setup_entry(hass, aioclient_mock, mock_config_entry, heute=today)
    entity_id = entity_registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{INSTANCE_ID}_pleje_ha_connected"
    )
    assert entity_id is not None
    assert get_state(hass, entity_id).state == expected


async def test_optional_sensors_follow_task_and_device_lifecycle(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entity_registry: er.EntityRegistry,
) -> None:
    """Keep registry IDs through disappearance, renames, and newly discovered items."""
    entry = make_entry(options={CONF_TASK_SENSORS: True, CONF_DEVICE_SENSORS: True})
    material_only = {**MATERIAL_PAYLOAD["material"][0], "geraet": {"id": 80, "name": "Motor"}}
    await setup_entry(
        hass,
        aioclient_mock,
        entry,
        material={"material": [material_only]},
        geraete={"geraete": [{"id": 92, "name": "Ohne Aufgabe"}]},
    )

    def entity_id(key: str) -> str:
        result = entity_registry.async_get_entity_id("sensor", DOMAIN, f"{INSTANCE_ID}_{key}")
        assert result is not None, key
        return result

    async def refresh(tasks: list[dict[str, Any]]) -> None:
        aioclient_mock.clear_requests()
        mock_standard_endpoints(aioclient_mock, aufgaben={**TASKS_PAYLOAD, "aufgaben": tasks})
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    task_id, device_id = entity_id("task_9"), entity_id("device_6")
    overdue = get_state(hass, task_id)
    assert overdue.state == "overdue"
    assert overdue.attributes["task_id"] == 9
    assert overdue.attributes["device_id"] == 6
    assert overdue.attributes["due_date"] == "2026-12-16"
    assert "notiz" not in overdue.attributes
    assert "anleitung" not in overdue.attributes
    assert get_state(hass, device_id).state == "overdue"
    assert get_state(hass, entity_id("task_14")).state == "upcoming"
    assert get_state(hass, entity_id("device_4")).state == "ok"
    assert get_state(hass, entity_id("task_12")).state == "due"
    assert get_state(hass, entity_id("device_80")).state == "ok"
    assert get_state(hass, entity_id("device_92")).state == "ok"

    await refresh([task(51, "Neue Pflege", "unbekannt", geraet={"id": 50, "name": "Tester"})])
    assert get_state(hass, task_id).state == STATE_UNAVAILABLE
    assert get_state(hass, device_id).state == STATE_UNAVAILABLE
    assert get_state(hass, entity_id("task_51")).state == "schedule_unknown"
    assert get_state(hass, entity_id("device_50")).state == "schedule_unknown"

    await refresh(
        [
            {
                **TASK_OVERDUE,
                "titel": "Jetzt prüfen",
                "geraet": {"id": 6, "name": "Ventilator"},
                "stand": "woche",
                "faellig_am": TODAY,
                "tage": 0,
            }
        ]
    )
    assert entity_id("task_9") == task_id
    assert entity_id("device_6") == device_id
    assert get_state(hass, task_id).state == "due"
    assert get_state(hass, task_id).attributes["title"] == "Jetzt prüfen"
    current_device = get_state(hass, device_id)
    assert current_device.state == "due"
    assert current_device.attributes["device"] == "Ventilator"
    assert current_device.attributes["friendly_name"] == "Pleje (Musterhaus) Ventilator"
    assert current_device.attributes["next_due_date"] == TODAY
    assert current_device.attributes["due_tasks"] == 1

    hass.config_entries.async_update_entry(entry, options={CONF_DEVICE_SENSORS: True})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert get_state(hass, device_id).state == "due"
    disabled_task = hass.states.get(task_id)
    assert disabled_task is None or disabled_task.state == STATE_UNAVAILABLE
    assert entity_id("task_9") == task_id


async def test_sensors_without_anything_to_do(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test an empty house, and batteries Pleje knows nothing about."""
    zero = {"alle": 0, "leer": 0, "bald": 0, "still": 0}
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        heute={
            **TODAY_PAYLOAD,
            "zahlen": dict.fromkeys(TODAY_PAYLOAD["zahlen"], 0),
            "wichtig_ueberfaellig": 0,
            "naechste": None,
            "batterien": {"bekannt": False, **zero},
        },
        aufgaben={**TASKS_PAYLOAD, "aufgaben": []},
        batterien={**BATTERIES_PAYLOAD, "bekannt": False, "zahlen": zero, "batterien": []},
    )
    assert get_state(hass, "sensor.pleje_musterhaus_due_tasks").state == "0"
    next_task = get_state(hass, "sensor.pleje_musterhaus_next_task")
    assert next_task.state == STATE_UNKNOWN
    assert "due_date" not in next_task.attributes
    # Zero would be wrong here, Pleje just has no data
    assert get_state(hass, "sensor.pleje_musterhaus_empty_batteries").state == STATE_UNKNOWN
    assert get_state(hass, "binary_sensor.pleje_musterhaus_task_overdue").state == STATE_OFF
    important = "binary_sensor.pleje_musterhaus_important_task_overdue"
    assert get_state(hass, important).state == STATE_OFF


async def test_sensor_states_stay_small(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test long titles and long lists do not end up in the state machine."""
    many = [task(number, f"Aufgabe {number}", "ueberfaellig") for number in range(1, 40)]
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        heute={**TODAY_PAYLOAD, "naechste": {**TASK_OVERDUE, "titel": "x" * 300}},
        aufgaben={**TASKS_PAYLOAD, "aufgaben": many},
    )
    assert len(get_state(hass, "sensor.pleje_musterhaus_next_task").state) == 255
    overdue = get_state(hass, "sensor.pleje_musterhaus_overdue_tasks")
    assert len(overdue.attributes["tasks"]) == 10


async def test_disabled_by_default(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test which entities have to be enabled first, and that all IDs are stable."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    entries = er.async_entries_for_config_entry(entity_registry, mock_config_entry.entry_id)
    disabled = {entry.unique_id for entry in entries if entry.disabled_by is not None}
    assert disabled == {f"{INSTANCE_ID}_batteries_silent", f"{INSTANCE_ID}_sse_connected"}
    assert {
        (entry.domain, entry.unique_id.removeprefix(f"{INSTANCE_ID}_")) for entry in entries
    } == {
        ("binary_sensor", "overdue"),
        ("binary_sensor", "important_overdue"),
        ("binary_sensor", "sse_connected"),
        ("binary_sensor", "pleje_ha_connected"),
        ("button", "batteries_to_shopping_list"),
        ("calendar", "maintenance"),
        ("event", "task_due"),
        ("event", "task_completed"),
        ("event", "battery_replaced"),
        ("sensor", "due_tasks"),
        ("sensor", "overdue_tasks"),
        ("sensor", "upcoming_tasks"),
        ("sensor", "next_task"),
        ("sensor", "batteries_empty"),
        ("sensor", "batteries_low"),
        ("sensor", "batteries_silent"),
        ("sensor", "material_to_order"),
        ("sensor", "tasks_due_today"),
        ("sensor", "tasks_completed_today"),
        ("sensor", "next_due_date"),
        ("sensor", "missing_material"),
        ("sensor", "pending_deliveries"),
        ("sensor", "devices_needing_maintenance"),
        ("todo", "tasks"),
    }


async def test_unavailable_without_pleje(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test entities say so when Pleje is gone, and come back."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    entity_ids = [TODO, CALENDAR, BUTTON, "sensor.pleje_musterhaus_due_tasks"]

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/heute", exc=aiohttp.ClientError("down"))
    mock_standard_endpoints(aioclient_mock)
    await mock_config_entry.runtime_data.async_refresh()
    assert {get_state(hass, entity_id).state for entity_id in entity_ids} == {STATE_UNAVAILABLE}

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock)
    await mock_config_entry.runtime_data.async_refresh()
    assert STATE_UNAVAILABLE not in {get_state(hass, entity_id).state for entity_id in entity_ids}


@pytest.mark.parametrize(
    ("event", "key", "event_type"),
    [
        (PlejeSseEvent("aufgabe_faellig", {"stand": "woche"}), "task_due", "due"),
        (PlejeSseEvent("aufgabe_faellig", {"stand": "ueberfaellig"}), "task_due", "overdue"),
        (PlejeSseEvent("aufgabe_erledigt", {"quelle": "hand"}), "task_completed", "manual"),
        (PlejeSseEvent("aufgabe_erledigt", {"quelle": "ha"}), "task_completed", "detected"),
        (
            PlejeSseEvent("aufgabe_erledigt", {"quelle": "uebersprungen"}),
            "task_completed",
            "skipped",
        ),
        (PlejeSseEvent("aufgabe_erledigt", {"quelle": "neu"}), "task_completed", "manual"),
        (PlejeSseEvent("batterie_gewechselt", {"quelle": "ha"}), "battery_replaced", "detected"),
        (PlejeSseEvent("batterie_gewechselt", {}), "battery_replaced", "manual"),
    ],
)
async def test_event_entities(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    event: PlejeSseEvent,
    key: str,
    event_type: str,
) -> None:
    """Test each event ends up on its entity with a type to trigger on."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    entity_ids = [
        f"event.pleje_musterhaus_{name}"
        for name in ("task_due", "task_completed", "battery_replaced")
    ]
    assert {get_state(hass, entity_id).state for entity_id in entity_ids} == {STATE_UNKNOWN}

    data = {**event.data, "titel": "Filter tauschen"}
    mock_config_entry.runtime_data._handle_sse_event(PlejeSseEvent(event.event_type, data))
    state = get_state(hass, f"event.pleje_musterhaus_{key}")
    assert state.attributes["event_type"] == event_type
    assert state.attributes["titel"] == "Filter tauschen"
    others = [get_state(hass, item).state for item in entity_ids if not item.endswith(key)]
    assert others == [STATE_UNKNOWN] * 2
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_button(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test missing batteries go to Styr, if there is one."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(
        f"{API}/batterien/auf-die-liste", json={"eingetragen": [{"typ": "CR2032", "menge": 2}]}
    )

    async def _press() -> None:
        await hass.services.async_call(
            BUTTON_DOMAIN, SERVICE_PRESS, target={ATTR_ENTITY_ID: BUTTON}, blocking=True
        )

    await _press()
    assert requests(aioclient_mock, "POST", "/batterien/auf-die-liste") == [{}]
    assert len(requests(aioclient_mock, "GET", "/batterien")) == 2

    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{API}/batterien/auf-die-liste", status=409, json={"fehler": "Kein Styr"})
    with pytest.raises(ServiceValidationError, match="Kein Styr"):
        await _press()

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock, info=features(styr=False))
    await mock_config_entry.runtime_data.async_refresh()
    assert get_state(hass, BUTTON).state == STATE_UNAVAILABLE


async def test_two_instances(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test two households do not get in each other's way."""
    other = {**features(), "instanz_id": "other", "haushalt_name": "Ferienhaus"}
    second = make_entry(unique_id="other", data={"url": "http://pleje2.example.net"})
    second.add_to_hass(hass)
    mock_standard_endpoints(aioclient_mock, base_url="http://pleje2.example.net", info=other)
    await setup_entry(hass, aioclient_mock, make_entry())
    assert get_state(hass, "sensor.pleje_musterhaus_due_tasks").state == "3"
    assert get_state(hass, "sensor.pleje_ferienhaus_due_tasks").state == "3"
    assert entity_registry.async_get_entity_id("sensor", DOMAIN, "other_due_tasks") is not None


async def test_read_only_grant_shows_the_tasks_without_edit_controls(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """The list remains readable with a read-only key, even when Styr is connected."""
    await setup_entry(
        hass, aioclient_mock, mock_config_entry, info={**features(styr=True), "bereich": "lesen"}
    )
    assert get_state(hass, TODO).attributes["supported_features"] == 0
    assert (await get_items(hass))[0]["summary"] == "Filter tauschen"
    assert get_state(hass, BUTTON).state == STATE_UNAVAILABLE


async def test_ordered_purchase_is_no_longer_due(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Pleje retains the original date while a purchase is covered by an order."""
    ordered = task(
        45,
        "Filter kaufen",
        "spaeter",
        art="vorlauf",
        faellig_am=TODAY,
        tage=0,
        material={**TASK_OVERDUE["material"], "unterwegs": 1, "fehlt": 0},
    )
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        aufgaben={**TASKS_PAYLOAD, "aufgaben": [ordered]},
        heute={**TODAY_PAYLOAD, "naechste": ordered},
    )
    assert get_state(hass, "sensor.pleje_musterhaus_tasks_due_today").state == "0"
    assert get_state(hass, "sensor.pleje_musterhaus_devices_needing_maintenance").state == "0"
    assert get_state(hass, "sensor.pleje_musterhaus_next_due_date").state == STATE_UNKNOWN
