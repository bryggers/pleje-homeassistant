"""Tests for the Pleje actions."""

from typing import Any

import aiohttp
import probatio as vol
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import (
    BASE_URL,
    BATTERIES_PAYLOAD,
    COMPLETE_RESULT,
    MATERIAL_PAYLOAD,
    TASK_OVERDUE,
    TASKS_PAYLOAD,
    make_entry,
    mock_standard_endpoints,
    requests,
    setup_entry,
)

API = f"{BASE_URL}/api/v1"

pytestmark = pytest.mark.usefixtures("disable_sse")


async def call(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    """Call an action and return its response."""
    response = await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=True
    )
    assert response is not None
    return dict(response)


@pytest.fixture
async def entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up Pleje and answer every write request."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.mock_calls.clear()
    for task_id in (9, 12, 21):
        path = f"{API}/aufgaben/{task_id}"
        aioclient_mock.post(f"{path}/erledigen", json=COMPLETE_RESULT)
        aioclient_mock.post(f"{path}/verschieben", json={"aufgabe": TASK_OVERDUE})
        aioclient_mock.post(f"{path}/auslassen", json={"erledigt_id": 8, "aufgabe": TASK_OVERDUE})
    aioclient_mock.delete(f"{API}/erledigt/7", json={"id": 7, "zurueckgenommen": True})
    aioclient_mock.post(
        f"{API}/batterien/gewechselt",
        json={"wechsel_id": 3, "name": "Fenster Bad", "hinweise": []},
    )
    aioclient_mock.patch(f"{API}/material/1", json={"id": 1, "name": "Filterset", "bestand": 3})
    aioclient_mock.post(f"{API}/material/1/bestellen", json={"bestellung_id": 4})
    for order_id in (4, 6):
        aioclient_mock.post(
            f"{API}/bestellungen/{order_id}/angekommen", json={"id": order_id, "angekommen": True}
        )
    return mock_config_entry


@pytest.mark.usefixtures("entry")
async def test_complete_task(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test a task is found by ID or title, and all details arrive."""
    assert await call(hass, "complete_task", task_id=9) == COMPLETE_RESULT
    await call(
        hass,
        "complete_task",
        title="filter TAUSCHEN",
        device="lüftung",
        date="2026-12-20",
        note="Klasse F7",
        cost="38.9",
        deduct_material=False,
    )
    assert requests(aioclient_mock, "POST", "/aufgaben/9/erledigen") == [
        {},
        {"am": "2026-12-20", "notiz": "Klasse F7", "kosten": 38.9, "ausbuchen": False},
    ]
    await call(hass, "complete_task", title="Entkalken")
    assert len(requests(aioclient_mock, "POST", "/aufgaben/12/erledigen")) == 1
    # Twice to find the title, and once after every change
    assert len(requests(aioclient_mock, "GET", "/aufgaben")) == 5


@pytest.mark.usefixtures("entry")
async def test_snooze_skip_and_undo(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the other actions for tasks."""
    assert await call(hass, "snooze_task", task_id=9, until="2026-12-30") == {
        "aufgabe": TASK_OVERDUE
    }
    await call(hass, "snooze_task", title="Filter tauschen", device="Dunstabzug")
    assert requests(aioclient_mock, "POST", "/aufgaben/9/verschieben") == [{"bis": "2026-12-30"}]
    assert requests(aioclient_mock, "POST", "/aufgaben/21/verschieben") == [{"bis": None}]

    skipped = await call(hass, "skip_task", title="Entkalken")
    assert skipped == {"erledigt_id": 8, "aufgabe": TASK_OVERDUE}
    assert len(requests(aioclient_mock, "POST", "/aufgaben/12/auslassen")) == 1

    undone = await call(hass, "undo_completion", completion_id=7)
    assert undone == {"id": 7, "zurueckgenommen": True}


@pytest.mark.usefixtures("entry")
async def test_batteries_and_material(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test batteries and material are found by ID or name."""
    await call(hass, "battery_replaced", battery_id="fenster-bad")
    replaced = await call(hass, "battery_replaced", name="fenster bad", date="2026-12-20")
    assert replaced == {"wechsel_id": 3, "name": "Fenster Bad", "hinweise": []}
    assert requests(aioclient_mock, "POST", "/batterien/gewechselt") == [
        {"id": "fenster-bad"},
        {"id": "fenster-bad", "am": "2026-12-20"},
    ]

    stock = await call(hass, "set_material_stock", name="Filterset", stock=3)
    assert stock == {"id": 1, "name": "Filterset", "bestand": 3}
    assert requests(aioclient_mock, "PATCH", "/material/1") == [{"bestand": 3}]

    assert await call(hass, "order_material", material_id=1) == {"bestellung_id": 4}
    await call(hass, "order_material", name="Filterset", quantity=2)
    assert requests(aioclient_mock, "POST", "/material/1/bestellen") == [
        {"menge": 1},
        {"menge": 2},
    ]

    await call(hass, "order_arrived", order_id=6)
    arrived = await call(hass, "order_arrived", name="Filterset")
    assert arrived == {"id": 4, "angekommen": True}
    await call(hass, "order_arrived", material_id=1)
    assert len(requests(aioclient_mock, "POST", "/bestellungen/6/angekommen")) == 1
    assert len(requests(aioclient_mock, "POST", "/bestellungen/4/angekommen")) == 2


@pytest.mark.usefixtures("entry")
async def test_responses_contain_what_pleje_sent(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the actions that only read."""
    assert await call(hass, "get_tasks") == TASKS_PAYLOAD
    await call(hass, "get_tasks", status=["ueberfaellig", "bald"])
    await call(hass, "get_tasks", status="woche")
    queries = [dict(request[1].query) for request in aioclient_mock.mock_calls]
    assert queries == [{}, {"stand": "ueberfaellig,bald"}, {"stand": "woche"}]
    assert await call(hass, "get_batteries") == BATTERIES_PAYLOAD
    assert await call(hass, "get_material") == MATERIAL_PAYLOAD


@pytest.mark.usefixtures("entry")
@pytest.mark.parametrize(
    ("action", "data", "key", "words"),
    [
        ("complete_task", {}, "task_missing", ()),
        ("snooze_task", {"device": "Lüftung"}, "task_missing", ()),
        ("skip_task", {"title": "Rasen mähen"}, "name_not_found", ("Rasen mähen",)),
        (
            "complete_task",
            {"title": "Entkalken", "device": "Lüftung"},
            "name_not_found",
            ("Entkalken",),
        ),
        (
            "complete_task",
            {"title": "Filter tauschen"},
            "name_ambiguous",
            ("Filter tauschen (Lüftung) [9]", "Filter tauschen (Dunstabzug) [21]"),
        ),
        ("battery_replaced", {}, "battery_missing", ()),
        (
            "battery_replaced",
            {"name": "Rauchmelder"},
            "name_ambiguous",
            ("rauchmelder-1", "rauchmelder-2"),
        ),
        ("set_material_stock", {"stock": 1}, "material_missing", ()),
        ("order_material", {"material_id": 99}, "name_not_found", ("99",)),
        ("order_arrived", {}, "material_missing", ()),
        ("order_arrived", {"name": "Silikonöl"}, "nothing_ordered", ("Silikonöl",)),
        ("order_arrived", {"name": "Entkalker"}, "name_ambiguous", ("[5]", "[6]")),
        ("get_tasks", {"entry_id": "unknown"}, "entry_not_found", ()),
    ],
)
async def test_calls_that_make_no_sense(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    action: str,
    data: dict[str, Any],
    key: str,
    words: tuple[str, ...],
) -> None:
    """Test nothing is guessed: every doubt ends in an explanation."""
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, action, **data)
    assert err.value.translation_domain == DOMAIN
    assert err.value.translation_key == key
    for word in words:
        assert word in str(err.value)
    assert {request[0] for request in aioclient_mock.mock_calls} <= {"GET"}


@pytest.mark.usefixtures("entry")
@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("complete_task", {"task_id": 9, "title": "Filter tauschen"}),
        ("complete_task", {"task_id": 9, "date": "morgen"}),
        ("complete_task", {"task_id": 9, "cost": -1}),
        ("undo_completion", {}),
        ("order_material", {"name": "Filterset", "quantity": 0}),
        ("set_material_stock", {"name": "Filterset", "stock": -1}),
        ("order_arrived", {"order_id": 4, "name": "Filterset"}),
        ("get_tasks", {"status": ["irgendwann"]}),
    ],
)
async def test_invalid_data(hass: HomeAssistant, action: str, data: dict[str, Any]) -> None:
    """Test Home Assistant itself refuses invalid fields."""
    with pytest.raises(vol.Invalid):
        await call(hass, action, **data)


@pytest.mark.parametrize(
    ("answer", "expected", "key"),
    [
        ({"status": 403, "json": {"fehler": "x"}}, HomeAssistantError, "insufficient_scope"),
        ({"status": 404, "json": {"fehler": "Weg"}}, ServiceValidationError, "api_error"),
        ({"exc": aiohttp.ClientError("down")}, HomeAssistantError, "cannot_connect"),
    ],
)
async def test_errors_from_pleje(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    answer: dict[str, Any],
    expected: type[HomeAssistantError],
    key: str,
) -> None:
    """Test an action reports in its own words why Pleje refused it."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/9/erledigen", **answer)
    with pytest.raises(expected) as err:
        await call(hass, "complete_task", task_id=9)
    assert type(err.value) is expected
    assert err.value.translation_key == key


async def test_choosing_the_instance(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test entry_id is only necessary with more than one Pleje."""
    first = make_entry()
    second = make_entry(unique_id="other", data={"url": "http://pleje2.example.net"})
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    mock_standard_endpoints(aioclient_mock)
    mock_standard_endpoints(
        aioclient_mock,
        base_url="http://pleje2.example.net",
        aufgaben={**TASKS_PAYLOAD, "aufgaben": []},
    )
    assert await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "get_tasks")
    assert err.value.translation_key == "entry_id_required"
    assert (await call(hass, "get_tasks", entry_id=second.entry_id))["aufgaben"] == []

    assert await hass.config_entries.async_unload(second.entry_id)
    assert (await call(hass, "get_tasks"))["aufgaben"] != []
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "get_tasks", entry_id=second.entry_id)
    assert err.value.translation_key == "entry_not_loaded"

    assert await hass.config_entries.async_unload(first.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await call(hass, "get_tasks")
    assert err.value.translation_key == "entry_not_loaded"
