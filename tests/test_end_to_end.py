"""Test everything together over real HTTP.

A small server plays Pleje as its API contract describes it. When it is told
about Home Assistant, it calls the REST and WebSocket APIs back with the token it was given,
just like Pleje does. This proves the rights of that token.
"""

import asyncio
from collections.abc import AsyncGenerator
import json
from typing import Any

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.pleje.const import (
    CONF_CONNECT_HOME_ASSISTANT,
    CONF_HOME_ASSISTANT_URL,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.components.weather import (
    DOMAIN as WEATHER_DOMAIN,
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_URL, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from .conftest import (
    API_KEY,
    BATTERIES_PAYLOAD,
    CALENDAR_PAYLOAD,
    COMPLETE_RESULT,
    COMPLETIONS_PAYLOAD,
    MATERIAL_PAYLOAD,
    TASKS_PAYLOAD,
    TODAY_PAYLOAD,
    connections,
    features,
)


class FakePleje:
    """The part of Pleje this integration talks to."""

    def __init__(self) -> None:
        """Start with one overdue task and no connections."""
        self.connected: dict[str, Any] | None = None
        self.answers: dict[str, tuple[int, Any]] = {}
        self.completed = False
        self._streams: set[asyncio.Queue[tuple[str, dict[str, Any]] | None]] = set()

    def app(self) -> web.Application:
        """Return the routes under /api/v1."""

        @web.middleware
        async def _check_key(request: web.Request, handler: Any) -> web.StreamResponse:
            if request.headers.get("Authorization") != f"Bearer {API_KEY}":
                return web.json_response({"fehler": "Ungültiger Schlüssel"}, status=401)
            response: web.StreamResponse = await handler(request)
            return response

        app = web.Application(middlewares=[_check_key])
        for path, get_payload in {
            "info": lambda: features(home_assistant=self.connected is not None),
            "verbund": lambda: connections(features(home_assistant=self.connected is not None)),
            "heute": self._today,
            "aufgaben": self._tasks,
            "erledigt": lambda: COMPLETIONS_PAYLOAD,
            "kalender": lambda: CALENDAR_PAYLOAD,
            "batterien": lambda: BATTERIES_PAYLOAD,
            "material": lambda: MATERIAL_PAYLOAD,
        }.items():

            async def _get(_: web.Request, get_payload: Any = get_payload) -> web.Response:
                return web.json_response(get_payload())

            app.router.add_get(f"/api/v1/{path}", _get)
        app.router.add_get("/api/v1/ereignisse", self._stream)
        app.router.add_post("/api/v1/aufgaben/9/erledigen", self._complete)
        app.router.add_post("/api/v1/verbund", self._connect)
        app.router.add_delete("/api/v1/verbund/home_assistant", self._disconnect)
        app.on_shutdown.append(self._close_streams)
        return app

    async def _close_streams(self, _: web.Application) -> None:
        """End open streams, the server would wait a minute for them otherwise."""
        for queue in self._streams:
            queue.put_nowait(None)

    def _today(self) -> dict[str, Any]:
        overdue = 0 if self.completed else 1
        return {
            **TODAY_PAYLOAD,
            "zahlen": {**TODAY_PAYLOAD["zahlen"], "ueberfaellig": overdue, "jetzt": 2 + overdue},
        }

    def _tasks(self) -> dict[str, Any]:
        return {**TASKS_PAYLOAD, "aufgaben": TASKS_PAYLOAD["aufgaben"][int(self.completed) :]}

    async def _stream(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        await response.write(b": herzschlag\n\n")
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
        self._streams.add(queue)
        try:
            while (event := await queue.get()) is not None:
                name, data = event
                await response.write(f"event: {name}\ndata: {json.dumps(data)}\n\n".encode())
        finally:
            self._streams.discard(queue)
        return response

    async def _complete(self, request: web.Request) -> web.Response:
        assert await request.json() == {}
        self.completed = True
        for queue in self._streams:
            queue.put_nowait(("pflege", {}))
            queue.put_nowait(
                (
                    "aufgabe_erledigt",
                    {"aufgabe_id": 9, "titel": "Filter tauschen", "quelle": "hand"},
                )
            )
        return web.json_response(COMPLETE_RESULT)

    async def _connect(self, request: web.Request) -> web.Response:
        body = await request.json()
        async with ClientSession(
            headers={"Authorization": f"Bearer {body['schluessel']}"}
        ) as session:
            for name, method, path, payload in (
                ("config", "GET", "/api/config", None),
                ("states", "GET", "/api/states", None),
                (
                    "forecast",
                    "POST",
                    "/api/services/weather/get_forecasts?return_response",
                    {"entity_id": "weather.zuhause", "type": "daily"},
                ),
                # What Pleje never does, to prove that it could not
                ("stream", "GET", "/api/stream", None),
                ("set_state", "POST", "/api/states/weather.zuhause", {"state": "sunny"}),
                ("fire_event", "POST", "/api/events/pleje_event", {}),
                ("template", "POST", "/api/template", {"template": "{{ 1 }}"}),
            ):
                async with session.request(method, f"{body['url']}{path}", json=payload) as answer:
                    is_json = answer.content_type == "application/json"
                    content = await (answer.json() if is_json else answer.text())
                    self.answers[name] = (answer.status, content)
        if self.answers["config"][0] != 200:
            return web.json_response({"fehler": "Kein Home Assistant"}, status=422)
        self.connected = body
        # Pleje confirms the connection once /api/config has answered successfully.
        return web.json_response({**features(), "gegenseitig": True})

    async def _disconnect(self, _: web.Request) -> web.Response:
        self.connected = None
        return web.json_response({})


class FakeWeather(WeatherEntity):
    """Weather entity with a forecast."""

    _attr_name = "Zuhause"
    _attr_condition = "rainy"
    _attr_native_temperature = 4
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_supported_features = WeatherEntityFeature.FORECAST_DAILY

    async def async_forecast_daily(self) -> list[Forecast]:
        """Return tomorrow."""
        return [{"datetime": "2026-12-23T00:00:00+01:00", "native_temperature": 2}]


@pytest.fixture
async def pleje() -> FakePleje:
    """Return the fake Pleje."""
    return FakePleje()


@pytest.fixture
async def pleje_url(pleje: FakePleje) -> AsyncGenerator[str]:
    """Run the fake Pleje and return its address."""
    async with TestServer(pleje.app()) as server:
        yield str(server.make_url("")).rstrip("/")


async def wait_until(hass: HomeAssistant, condition: Any) -> None:
    """Wait for something that happens on the other side of the connection."""
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    await hass.async_block_till_done()


async def test_from_setup_to_removal(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    pleje: FakePleje,
    pleje_url: str,
) -> None:
    """Test setting up, reading, completing a task, live updates, and cleaning up."""
    for component in ("homeassistant", "api", "websocket_api", "weather"):
        assert await async_setup_component(hass, component, {})
    await hass.data[WEATHER_DOMAIN].async_add_entities([FakeWeather()])
    home_assistant = await hass_client_no_auth()
    ha_url = str(home_assistant.make_url("")).rstrip("/")

    # Set up with the connection to Home Assistant
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={CONF_URL: pleje_url, CONF_API_KEY: API_KEY},
    )
    assert result["step_id"] == "connect"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CONNECT_HOME_ASSISTANT: True, CONF_HOME_ASSISTANT_URL: ha_url}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED

    # The token allows exactly what Pleje needs
    assert {name: status for name, (status, _) in pleje.answers.items()} == {
        "config": 200,
        "states": 200,
        "forecast": 401,
        "stream": 401,
        "set_state": 401,
        "fire_event": 401,
        "template": 401,
    }
    assert pleje.answers["config"][1]["version"]
    assert "weather.zuhause" in {state["entity_id"] for state in pleje.answers["states"][1]}
    # Read-only accounts subscribe to forecasts without calling a service.
    assert pleje.connected is not None
    async with asyncio.timeout(5), home_assistant.ws_connect("/api/websocket") as ws:
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": pleje.connected["schluessel"]})
        assert (await ws.receive_json())["type"] == "auth_ok"
        await ws.send_json(
            {
                "id": 1,
                "type": "weather/subscribe_forecast",
                "entity_id": "weather.zuhause",
                "forecast_type": "daily",
            }
        )
        assert (await ws.receive_json())["success"]
        forecast = (await ws.receive_json())["event"]["forecast"]
    assert forecast == [{"datetime": "2026-12-23T00:00:00+01:00", "temperature": 2.0}]

    # Complete a task, Pleje reports the change through its event stream
    coordinator = entry.runtime_data
    await wait_until(hass, lambda: coordinator.sse_connected)
    todo = hass.states.get("todo.pleje_musterhaus_tasks")
    assert todo is not None
    assert todo.state == "3"
    await hass.services.async_call(
        "todo",
        "update_item",
        {"item": "Filter tauschen", "status": "completed"},
        target={"entity_id": "todo.pleje_musterhaus_tasks"},
        blocking=True,
    )
    todo = hass.states.get("todo.pleje_musterhaus_tasks")
    assert todo is not None
    assert todo.state == "2"

    def _event() -> Any:
        state = hass.states.get("event.pleje_musterhaus_task_completed")
        assert state is not None
        return state.attributes["event_type"]

    await wait_until(hass, _event)
    assert _event() == "manual"
    overdue = hass.states.get("binary_sensor.pleje_musterhaus_task_overdue")
    assert overdue is not None
    assert overdue.state == "off"

    # Remove everything again, the token stops working
    assert pleje.connected is not None
    headers = {"Authorization": f"Bearer {pleje.connected['schluessel']}"}
    assert (await home_assistant.get("/api/config", headers=headers)).status == 200
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert pleje.connected is None
    assert (await home_assistant.get("/api/config", headers=headers)).status == 401


async def test_pleje_does_not_reach_home_assistant(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    pleje_url: str,
) -> None:
    """Test an address with something else behind it is reported in the form."""
    assert await async_setup_component(hass, "api", {})
    users = await hass.auth.async_get_users()
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={CONF_URL: pleje_url, CONF_API_KEY: API_KEY},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_CONNECT_HOME_ASSISTANT: True,
            # Something answers there, but it is Pleje itself
            CONF_HOME_ASSISTANT_URL: pleje_url,
        },
    )
    assert result["errors"] == {CONF_HOME_ASSISTANT_URL: "home_assistant_not_found"}
    assert await hass.auth.async_get_users() == users
