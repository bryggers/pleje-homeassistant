"""Tests for the Pleje config, discovery, reauth, reconfigure, and options flows."""

import asyncio
from collections.abc import Generator
import re
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.pleje.const import (
    CONF_CALENDAR_DAYS,
    CONF_POLLING_INTERVAL,
    CONF_SLUG,
    CONF_TODO_HORIZON,
    DOMAIN,
    TODO_HORIZON_DUE_AND_SOON,
)
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .conftest import (
    API_KEY,
    BASE_URL,
    INFO_PAYLOAD,
    INSTANCE_ID,
    connections,
    make_entry,
    mock_standard_endpoints,
    setup_entry,
)

INFO_URL = f"{BASE_URL}/api/v1/info"
VERBUND_URL = f"{BASE_URL}/api/v1/verbund"
APP_URL = "http://local-pleje:3000"
OTHER_INSTANCE = {**INFO_PAYLOAD, "instanz_id": "99999999-0000-4000-8000-000000000000"}


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Do not set up entries the flow creates."""
    with patch("custom_components.pleje.async_setup_entry", return_value=True) as mock:
        yield mock


def discovery(app: str = "local_pleje", **config: Any) -> HassioServiceInfo:
    """Return what the Supervisor passes on from the Pleje app."""
    return HassioServiceInfo(config=config, name="Pleje", slug=app, uuid="abc123")


async def start_user_flow(hass: HomeAssistant, user_input: dict[str, Any]) -> dict[str, Any]:
    """Open the form and submit it."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], user_input))


async def start_discovery(hass: HomeAssistant, info: HassioServiceInfo) -> dict[str, Any]:
    """Pass a discovery to the flow."""
    return dict(
        await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=info
        )
    )


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize(
    ("household", "title"), [("Musterhaus", "Pleje (Musterhaus)"), (None, "Pleje")]
)
async def test_user_flow(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    household: str | None,
    title: str,
) -> None:
    """Test manual setup, with nothing left to connect."""
    aioclient_mock.get(INFO_URL, json={**INFO_PAYLOAD, "haushalt_name": household})
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))
    result = await start_user_flow(hass, {CONF_URL: f" {BASE_URL}/ ", CONF_API_KEY: f" {API_KEY} "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["data"] == {CONF_URL: BASE_URL, CONF_API_KEY: API_KEY}
    assert result["result"].unique_id == INSTANCE_ID


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("path", ["/einstellungen", "/anmelden?weiter=%2F", "/#x", "/api/v1/"])
async def test_setup_with_the_address_of_a_page(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, path: str
) -> None:
    """Test whoever copies the address from the browser ends up at Pleje itself."""
    aioclient_mock.get(INFO_URL, json=INFO_PAYLOAD)
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))
    result = await start_user_flow(hass, {CONF_URL: f"{BASE_URL}{path}", CONF_API_KEY: API_KEY})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == BASE_URL


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize(
    ("url", "answer", "errors"),
    [
        ("ftp://pleje.example.net", {"json": INFO_PAYLOAD}, {CONF_URL: "invalid_url"}),
        ("pleje.example.net", {"json": INFO_PAYLOAD}, {CONF_URL: "invalid_url"}),
        ("http://[kaputt", {"json": INFO_PAYLOAD}, {CONF_URL: "invalid_url"}),
        (BASE_URL, {"status": 301}, {"base": "redirected"}),
        (BASE_URL, {"status": 401, "json": {"fehler": "x"}}, {"base": "invalid_auth"}),
        (BASE_URL, {"status": 403, "json": {"fehler": "x"}}, {"base": "insufficient_scope"}),
        (BASE_URL, {"status": 404, "text": "Not found"}, {"base": "not_pleje"}),
        (BASE_URL, {"json": {"version": "0.1.0", "instanz_id": "x"}}, {"base": "not_pleje"}),
        (BASE_URL, {"json": {**INFO_PAYLOAD, "app": "styr"}}, {"base": "not_pleje"}),
        (BASE_URL, {"exc": aiohttp.ClientError("down")}, {"base": "cannot_connect"}),
        (BASE_URL, {"exc": RuntimeError("boom")}, {"base": "unknown"}),
    ],
)
async def test_user_flow_errors_and_recovery(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    url: str,
    answer: dict[str, Any],
    errors: dict[str, str],
) -> None:
    """Test every error is shown and the form can be sent again."""
    aioclient_mock.get(INFO_URL, **answer)
    result = await start_user_flow(hass, {CONF_URL: url, CONF_API_KEY: API_KEY})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    aioclient_mock.clear_requests()
    aioclient_mock.get(INFO_URL, json=INFO_PAYLOAD)
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))
    retried = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: BASE_URL, CONF_API_KEY: API_KEY}
    )
    assert retried["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the same server cannot be added twice."""
    mock_config_entry.add_to_hass(hass)
    aioclient_mock.get(INFO_URL, json=INFO_PAYLOAD)
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))
    result = await start_user_flow(hass, {CONF_URL: BASE_URL, CONF_API_KEY: API_KEY})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("slug", ["other_pleje", None])
async def test_discovery(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, slug: str | None
) -> None:
    """Test the Pleje app is set up with one confirmation."""
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    aioclient_mock.get(f"{APP_URL}/api/v1/verbund", json=connections(INFO_PAYLOAD))
    # Without a slug in the message, the one the Supervisor knows is used
    slug_data = {CONF_SLUG: slug} if slug else {}
    result = await start_discovery(
        hass, discovery(host="local-pleje", port=3000, api_key=API_KEY, **slug_data)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "hassio_confirm"
    assert result["description_placeholders"] == {"name": "Pleje (Musterhaus)", "url": APP_URL}

    created = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert created["type"] is FlowResultType.CREATE_ENTRY
    assert created["data"] == {
        CONF_URL: APP_URL,
        CONF_API_KEY: API_KEY,
        CONF_SLUG: slug or "local_pleje",
    }


@pytest.mark.usefixtures("mock_setup_entry")
async def test_waiting_discovery_does_not_block_the_user(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test Pleje can be added by hand while its discovery is still waiting."""
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    aioclient_mock.get(f"{APP_URL}/api/v1/verbund", json=connections(INFO_PAYLOAD))
    aioclient_mock.get(INFO_URL, json=INFO_PAYLOAD)
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))
    config: dict[str, Any] = {"host": "local-pleje", "port": 3000, "api_key": API_KEY}
    await start_discovery(hass, discovery(**config))
    # The same Pleje does not get a second card, even if another app names it
    second = await start_discovery(hass, discovery("other_pleje", **config))
    assert second["type"] is FlowResultType.ABORT
    assert second["reason"] == "already_in_progress"

    result = await start_user_flow(hass, {CONF_URL: BASE_URL, CONF_API_KEY: API_KEY})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not hass.config_entries.flow.async_progress()


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("info", [OTHER_INSTANCE, INFO_PAYLOAD])
async def test_new_discovery_replaces_the_card_of_the_app(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, info: dict[str, Any]
) -> None:
    """Test the old key goes with its card, after a reinstallation and with a new key."""
    second_app = {**INFO_PAYLOAD, "instanz_id": "77777777-0000-4000-8000-000000000000"}
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    aioclient_mock.get("http://other-pleje:3000/api/v1/info", json=second_app)
    await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key=API_KEY))
    other = await start_discovery(
        hass, discovery("other_pleje", host="other-pleje", port=3000, api_key=API_KEY)
    )

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=info)
    aioclient_mock.get(f"{APP_URL}/api/v1/verbund", json=connections(INFO_PAYLOAD))
    new = await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key="pleje_new"))
    assert new["step_id"] == "hassio_confirm"
    waiting = {flow["flow_id"] for flow in hass.config_entries.flow.async_progress()}
    assert waiting == {other["flow_id"], new["flow_id"]}
    created = await hass.config_entries.flow.async_configure(new["flow_id"], {})
    assert created["type"] is FlowResultType.CREATE_ENTRY
    assert created["result"].unique_id == info["instanz_id"]
    assert created["data"][CONF_API_KEY] == "pleje_new"


async def test_useless_discovery_keeps_the_card(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a card that works does not go for one that does not."""
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    card = await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key=API_KEY))
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{APP_URL}/api/v1/info", status=401, json={"fehler": "x"})
    result = await start_discovery(
        hass, discovery(host="local-pleje", port=3000, api_key="pleje_bad")
    )
    assert result["reason"] == "invalid_auth"
    [waiting] = hass.config_entries.flow.async_progress()
    assert waiting["flow_id"] == card["flow_id"]


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({"status": 401, "json": {"fehler": "x"}}, "invalid_auth"),
        ({"json": {"app": "styr"}}, "not_pleje"),
        ({"json": OTHER_INSTANCE}, "instance_changed"),
    ],
)
async def test_card_is_checked_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any], reason: str
) -> None:
    """Test a card that no longer fits the app sets up nothing."""
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    card = await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key=API_KEY))
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{APP_URL}/api/v1/info", **answer)
    result = await hass.config_entries.flow.async_configure(card["flow_id"], {})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.usefixtures("disable_sse")
async def test_card_waits_for_an_app_that_does_not_answer(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test confirming during a restart of the app keeps the card.

    The Supervisor announces the app only once, so the card would not come back.
    """
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    card = await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key=API_KEY))
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{APP_URL}/api/v1/info", exc=aiohttp.ClientError("starting"))
    result = await hass.config_entries.flow.async_configure(card["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "hassio_confirm"
    assert result["errors"] == {"base": "app_cannot_connect"}
    assert not hass.config_entries.async_entries(DOMAIN)

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock, base_url=APP_URL)
    result = await hass.config_entries.flow.async_configure(card["flow_id"], {})
    while result["type"] is FlowResultType.FORM:
        assert not result["errors"]
        result = await hass.config_entries.flow.async_configure(card["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == APP_URL


async def test_discovery_updates_existing_entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test discovery corrects address, key, and slug of a known instance."""
    mock_config_entry.add_to_hass(hass)
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    aioclient_mock.get(f"{APP_URL}/api/v1/verbund", json=connections(INFO_PAYLOAD))
    result = await start_discovery(
        hass, discovery(host="local-pleje", port=3000, api_key="pleje_new", slug="local_pleje")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config_entry.data == {
        CONF_URL: APP_URL,
        CONF_API_KEY: "pleje_new",
        CONF_SLUG: "local_pleje",
    }


@pytest.mark.usefixtures("disable_sse")
async def test_discovery_recovers_a_failed_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test a new key from the Supervisor also helps an entry that failed with the old one."""
    mock_config_entry.add_to_hass(hass)
    aioclient_mock.get(re.compile(f"{BASE_URL}/.*"), status=401, json={"fehler": "nein"})
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    mock_standard_endpoints(aioclient_mock, base_url=APP_URL)
    result = await start_discovery(
        hass, discovery(host="local-pleje", port=3000, api_key="pleje_new", slug="local_pleje")
    )
    await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    entry = hass.config_entries.async_get_known_entry(mock_config_entry.entry_id)
    assert entry.data[CONF_API_KEY] == "pleje_new"
    assert entry.state is ConfigEntryState.LOADED
    # Nobody has to enter a key anymore
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_discovery_while_the_entry_loads(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test a new key counts even if the entry is being set up with the old one."""
    mock_config_entry.add_to_hass(hass)
    aioclient_mock.get(f"{APP_URL}/api/v1/info", json=INFO_PAYLOAD)
    keys: list[str] = []
    asked, answered = asyncio.Event(), asyncio.Event()

    async def _setup(_hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        keys.append(entry.data[CONF_API_KEY])
        asked.set()
        if len(keys) == 1:
            await answered.wait()
        return True

    with (
        patch("custom_components.pleje.async_setup_entry", _setup),
        patch("custom_components.pleje.async_unload_entry", return_value=True),
    ):
        setup = hass.async_create_task(hass.config_entries.async_setup(mock_config_entry.entry_id))
        await asked.wait()
        result = await start_discovery(
            hass, discovery(host="local-pleje", port=3000, api_key="pleje_new", slug="local_pleje")
        )
        assert result["reason"] == "already_configured"
        answered.set()
        await setup
        await hass.async_block_till_done()
    assert keys == [API_KEY, "pleje_new"]
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("disable_sse")
async def test_discovery_while_the_old_key_is_rejected(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test nobody is asked for a key once the entry works with the new one."""
    mock_config_entry.add_to_hass(hass)
    asked, answered = asyncio.Event(), asyncio.Event()

    async def _reject(method: str, url: Any, _data: Any) -> AiohttpClientMockResponse:
        asked.set()
        await answered.wait()
        return AiohttpClientMockResponse(method, url, status=401, json={"fehler": "nein"})

    aioclient_mock.get(re.compile(f"{BASE_URL}/.*"), side_effect=_reject)
    mock_standard_endpoints(aioclient_mock, base_url=APP_URL)
    setup = hass.async_create_task(hass.config_entries.async_setup(mock_config_entry.entry_id))
    await asked.wait()
    await start_discovery(hass, discovery(host="local-pleje", port=3000, api_key="pleje_new"))
    answered.set()
    await setup
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert not hass.config_entries.flow.async_progress()
    assert not issue_registry.issues


@pytest.mark.parametrize(
    ("config", "answer", "reason"),
    [
        ({"api_key": API_KEY}, {}, "cannot_connect"),
        ({"host": "local-pleje", "port": 3000}, {}, "invalid_auth"),
        (
            {"host": "local-pleje", "port": 3000, "api_key": API_KEY},
            {"status": 401, "json": {"fehler": "x"}},
            "invalid_auth",
        ),
        (
            {"host": "local-pleje", "port": 3000, "api_key": API_KEY},
            {"json": {"app": "styr"}},
            "not_pleje",
        ),
        (
            {"host": "local-pleje", "port": 3000, "api_key": API_KEY},
            {"status": 302},
            "redirected",
        ),
    ],
)
async def test_discovery_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config: dict[str, Any],
    answer: dict[str, Any],
    reason: str,
) -> None:
    """Test discovery is dropped if it is of no use."""
    aioclient_mock.get(f"{APP_URL}/api/v1/info", **answer)
    result = await start_discovery(hass, discovery(**config))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


@pytest.mark.usefixtures("disable_sse")
async def test_reauth_flow(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test a rejected key can be replaced, but only by one for the same server."""
    entry = make_entry(data={CONF_SLUG: "local_pleje"})
    await setup_entry(hass, aioclient_mock, entry)

    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    placeholders = result["description_placeholders"]
    assert placeholders is not None
    assert placeholders["url"] == BASE_URL

    aioclient_mock.clear_requests()
    aioclient_mock.get(INFO_URL, status=401, json={"fehler": "abgelehnt"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "pleje_bad"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(INFO_URL, json=OTHER_INSTANCE)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "pleje_other"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_instance"
    assert entry.data[CONF_API_KEY] == API_KEY

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock)
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "pleje_new"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {
        CONF_URL: BASE_URL,
        CONF_API_KEY: "pleje_new",
        CONF_SLUG: "local_pleje",
    }


@pytest.mark.usefixtures("disable_sse")
async def test_reconfigure_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test address and key can be changed, and an app that moved loses its slug."""
    entry = make_entry(data={CONF_SLUG: "local_pleje"})
    await setup_entry(hass, aioclient_mock, entry)

    async def _reconfigure(user_input: dict[str, str]) -> dict[str, Any]:
        opened = await entry.start_reconfigure_flow(hass)
        assert opened["step_id"] == "reconfigure"
        result = await hass.config_entries.flow.async_configure(opened["flow_id"], user_input)
        await hass.async_block_till_done()
        return dict(result)

    result = await _reconfigure({CONF_URL: "kaputt", CONF_API_KEY: API_KEY})
    assert result["errors"] == {CONF_URL: "invalid_url"}
    hass.config_entries.flow.async_abort(result["flow_id"])

    result = await _reconfigure({CONF_URL: BASE_URL, CONF_API_KEY: "pleje_new"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {
        CONF_URL: BASE_URL,
        CONF_API_KEY: "pleje_new",
        CONF_SLUG: "local_pleje",
    }

    new_url = "https://pleje-new.example.net"
    mock_standard_endpoints(aioclient_mock, base_url=new_url)
    result = await _reconfigure({CONF_URL: f"{new_url}/", CONF_API_KEY: "pleje_new"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {CONF_URL: new_url, CONF_API_KEY: "pleje_new"}
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("disable_sse")
@pytest.mark.parametrize("answer", [{"json": INFO_PAYLOAD}, {"exc": aiohttp.ClientError("down")}])
async def test_options_flow(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    answer: dict[str, Any],
) -> None:
    """Test settings can be changed, even while Pleje does not answer."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(INFO_URL, **answer)
    aioclient_mock.get(VERBUND_URL, json=connections(INFO_PAYLOAD))

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "settings"

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock)
    options = {
        CONF_TODO_HORIZON: TODO_HORIZON_DUE_AND_SOON,
        CONF_CALENDAR_DAYS: 14,
        "task_sensors": True,
        "device_sensors": False,
        CONF_POLLING_INTERVAL: 120,
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**options, CONF_CALENDAR_DAYS: 14.0}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == options

    # The entry has been reloaded with the new settings
    coordinator = mock_config_entry.runtime_data
    assert coordinator.calendar_days == 14
    assert coordinator.update_interval.total_seconds() == 120
    assert "bald" in coordinator.todo_statuses
