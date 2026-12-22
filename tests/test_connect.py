"""Tests for connecting Pleje with Home Assistant and Styr."""

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.pleje.const import (
    CONF_CONNECT_HOME_ASSISTANT,
    CONF_CONNECT_STYR,
    CONF_HA_USER_ID,
    CONF_HOME_ASSISTANT_URL,
    CONF_STYR_ENTRY,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .conftest import (
    API_KEY,
    BASE_URL,
    STYR_KEY,
    STYR_URL,
    connections,
    features,
    make_entry,
    mock_standard_endpoints,
    requests,
    setup_entry,
)

HA_URL = "http://ha.example.net:8123"
VERBUND_URL = f"{BASE_URL}/api/v1/verbund"
CONNECTED = {"app": "pleje", "instanz_id": "x", "version": "0.2.0", "gegenseitig": True}


@pytest.fixture(autouse=True)
async def internal_url(hass: HomeAssistant) -> None:
    """Give Home Assistant an address it can suggest."""
    await hass.config.async_update(internal_url=HA_URL)


@pytest.fixture
def mock_setup_entry() -> Generator[None]:
    """Do not set up entries the flow creates."""
    with patch("custom_components.pleje.async_setup_entry", return_value=True):
        yield


def add_styr(hass: HomeAssistant, title: str = "Styr", **changes: Any) -> MockConfigEntry:
    """Add a loaded entry of the Styr integration."""
    entry = MockConfigEntry(
        **{
            "domain": "styr",
            "title": title,
            "data": {CONF_URL: STYR_URL, CONF_API_KEY: STYR_KEY},
            "state": ConfigEntryState.LOADED,
            **changes,
        }
    )
    entry.add_to_hass(hass)
    return entry


async def pleje_users(hass: HomeAssistant) -> list[User]:
    """Return the users that exist for Pleje."""
    return [user for user in await hass.auth.async_get_users() if user.name == "Pleje"]


async def open_connect(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    info: dict[str, Any],
    **states: str,
) -> dict[str, Any]:
    """Go through the first form and return what follows."""
    aioclient_mock.get(f"{BASE_URL}/api/v1/info", json=info)
    aioclient_mock.get(VERBUND_URL, json=connections(info, **states))
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={CONF_URL: BASE_URL, CONF_API_KEY: API_KEY},
    )
    return dict(result)


def suggested(result: dict[str, Any]) -> dict[str, Any]:
    """Return the fields of a form with what they are filled in with."""
    fields = {}
    for key in result["data_schema"].schema:
        description = key.description or {}
        default = key.default() if callable(key.default) else None
        fields[str(key)] = description.get("suggested_value", default)
    return fields


@pytest.mark.usefixtures("mock_setup_entry")
async def test_only_offers_what_is_missing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the form depends on the server, and on Styr being set up here."""
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False))
    assert result["step_id"] == "connect"
    assert suggested(result) == {
        CONF_CONNECT_HOME_ASSISTANT: True,
        CONF_HOME_ASSISTANT_URL: HA_URL,
    }
    hass.config_entries.flow.async_abort(result["flow_id"])

    # Styr that is not loaded, or whose entry is of no use, is not offered
    add_styr(hass, state=ConfigEntryState.SETUP_RETRY)
    add_styr(hass, data={})
    aioclient_mock.clear_requests()
    result = await open_connect(hass, aioclient_mock, features(styr=False))
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry")
async def test_a_broken_connection_can_be_replaced(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a connection that is set up but down is offered, and makes room for the new one."""
    add_styr(hass)
    result = await open_connect(
        hass, aioclient_mock, features(), home_assistant="fehler", styr="fehler"
    )
    assert result["step_id"] == "connect"
    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_CONNECT_HOME_ASSISTANT: True,
            CONF_HOME_ASSISTANT_URL: HA_URL,
            CONF_CONNECT_STYR: True,
        },
    )
    assert [
        (body["app"], body["ersetzen"]) for body in requests(aioclient_mock, "POST", "/verbund")
    ] == [("styr", True), ("home_assistant", True)]


@pytest.mark.usefixtures("mock_setup_entry")
async def test_nothing_to_connect_with_a_key_that_may_only_read(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the form is skipped, because Pleje would refuse all of it."""
    info = {**features(home_assistant=False), "bereich": "lesen"}
    result = await open_connect(hass, aioclient_mock, info)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry")
async def test_setup_works_if_pleje_does_not_name_its_connections(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test connecting is optional and never in the way."""
    aioclient_mock.get(VERBUND_URL, status=500, json={"fehler": "gestört"})
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False))
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry")
async def test_connect_both(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test Pleje gets a user of its own without administrator rights, and Styr."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))
    assert list(suggested(result)) == [
        CONF_CONNECT_HOME_ASSISTANT,
        CONF_HOME_ASSISTANT_URL,
        CONF_CONNECT_STYR,
    ]

    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CONNECT_HOME_ASSISTANT: True,
                CONF_HOME_ASSISTANT_URL: f"{HA_URL}/",
                CONF_CONNECT_STYR: True,
            },
        )
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    [user] = await pleje_users(hass)
    assert user.system_generated
    assert not user.is_admin
    assert [group.id for group in user.groups] == [GROUP_ID_USER]
    assert result["data"] == {
        CONF_URL: BASE_URL,
        CONF_API_KEY: API_KEY,
        CONF_HA_USER_ID: user.id,
    }

    styr, home_assistant = requests(aioclient_mock, "POST", "/verbund")
    assert styr == {
        "app": "styr",
        "url": STYR_URL,
        "schluessel": STYR_KEY,
        "leihweise": True,
        "ersetzen": False,
        "deine_url": BASE_URL,
    }
    token = home_assistant.pop("schluessel")
    assert home_assistant == {
        "app": "home_assistant",
        "url": HA_URL,
        "leihweise": False,
        "ersetzen": False,
    }
    refresh_token = hass.auth.async_validate_access_token(token)
    assert refresh_token is not None
    assert refresh_token.user.id == user.id


@pytest.mark.usefixtures("mock_setup_entry")
async def test_skip(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Test nothing is connected if both boxes are unticked."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CONNECT_HOME_ASSISTANT: False, CONF_CONNECT_STYR: False},
        )
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_HA_USER_ID not in result["data"]
    assert not requests(aioclient_mock, "POST", "/verbund")
    assert not await pleje_users(hass)


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 422, "json": {"fehler": "x"}}, "home_assistant_not_found"),
        ({"status": 409, "json": {"fehler": "x"}}, "home_assistant_conflict"),
        ({"status": 403, "json": {"fehler": "x"}}, "connect_not_allowed"),
        ({"status": 401, "json": {"fehler": "x"}}, "invalid_auth"),
        ({"status": 500, "json": {"fehler": "x"}}, "home_assistant_failed"),
        ({"exc": aiohttp.ClientError("down")}, "cannot_connect"),
    ],
)
async def test_home_assistant_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    answer: dict[str, Any],
    error: str,
) -> None:
    """Test a refused connection leaves no user behind and can be skipped."""
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False))
    aioclient_mock.post(VERBUND_URL, **answer)
    other_url = "http://192.0.2.10:8123"
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CONNECT_HOME_ASSISTANT: True, CONF_HOME_ASSISTANT_URL: other_url},
        )
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOME_ASSISTANT_URL: error}
    # The form keeps what was typed in
    assert suggested(result)[CONF_HOME_ASSISTANT_URL] == other_url
    assert not await pleje_users(hass)

    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONNECT_HOME_ASSISTANT: False}
        )
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry")
async def test_unexpected_error_leaves_no_user(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the user is removed even if something fails nobody thought of."""
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False))
    aioclient_mock.post(VERBUND_URL, exc=RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CONNECT_HOME_ASSISTANT: True, CONF_HOME_ASSISTANT_URL: HA_URL},
        )
    assert not await pleje_users(hass)


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("url", ["", "ha.example.net"])
async def test_home_assistant_needs_an_address(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, url: str
) -> None:
    """Test nothing is connected while the address is incomplete."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CONNECT_HOME_ASSISTANT: True,
                CONF_HOME_ASSISTANT_URL: url,
                CONF_CONNECT_STYR: True,
            },
        )
    )
    assert result["errors"] == {CONF_HOME_ASSISTANT_URL: "invalid_url"}
    assert not requests(aioclient_mock, "POST", "/verbund")


@pytest.mark.usefixtures("mock_setup_entry")
async def test_styr_error_comes_first(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test no user is created while Styr still fails."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))
    aioclient_mock.post(VERBUND_URL, status=422, json={"fehler": "Kein Styr"})
    both = {
        CONF_CONNECT_HOME_ASSISTANT: True,
        CONF_HOME_ASSISTANT_URL: HA_URL,
        CONF_CONNECT_STYR: True,
    }
    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], both))
    assert result["errors"] == {CONF_CONNECT_STYR: "styr_not_found"}
    assert [body["app"] for body in requests(aioclient_mock, "POST", "/verbund")] == ["styr"]
    assert not await pleje_users(hass)


@pytest.mark.usefixtures("mock_setup_entry")
async def test_styr_is_not_connected_twice(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test Styr disappears from the form once it is connected."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))

    async def _answer(method: str, url: Any, data: dict[str, Any]) -> AiohttpClientMockResponse:
        if data["app"] == "styr":
            return AiohttpClientMockResponse(method, url, json={**CONNECTED, "gegenseitig": False})
        return AiohttpClientMockResponse(method, url, status=422, json={"fehler": "Kein HA"})

    aioclient_mock.post(VERBUND_URL, side_effect=_answer)
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CONNECT_HOME_ASSISTANT: True,
                CONF_HOME_ASSISTANT_URL: HA_URL,
                CONF_CONNECT_STYR: True,
            },
        )
    )
    assert result["errors"] == {CONF_HOME_ASSISTANT_URL: "home_assistant_not_found"}
    assert CONF_CONNECT_STYR not in suggested(result)
    assert "Styr does not know Pleje" in caplog.text


@pytest.mark.usefixtures("mock_setup_entry")
async def test_choose_between_two_styr_households(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the user decides which Styr belongs to this Pleje."""
    first = add_styr(hass, "Styr (Zuhause)")
    second = add_styr(
        hass,
        "Styr (Ferienhaus)",
        data={CONF_URL: "http://styr2.example.net", CONF_API_KEY: "styr_2"},
    )
    result = await open_connect(hass, aioclient_mock, features(styr=False))
    assert suggested(result) == {CONF_CONNECT_STYR: True, CONF_STYR_ENTRY: first.entry_id}

    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONNECT_STYR: True, CONF_STYR_ENTRY: second.entry_id}
        )
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [body] = requests(aioclient_mock, "POST", "/verbund")
    assert body["url"] == "http://styr2.example.net"
    assert body["schluessel"] == "styr_2"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_app_uses_the_supervisor_network(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the Pleje app is offered an address that works between containers."""
    info = features(home_assistant=False)
    aioclient_mock.get("http://local-pleje:3000/api/v1/info", json=info)
    aioclient_mock.get("http://local-pleje:3000/api/v1/verbund", json=connections(info))
    config = {"host": "local-pleje", "port": 3000, "api_key": API_KEY, "slug": "local_pleje"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_HASSIO},
        data=HassioServiceInfo(config=config, name="Pleje", slug="local_pleje", uuid="1"),
    )
    with patch(
        "custom_components.pleje.connect.get_supervisor_network_url",
        return_value="http://homeassistant:8123",
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "connect"
    assert suggested(dict(result))[CONF_HOME_ASSISTANT_URL] == "http://homeassistant:8123"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_no_address_to_suggest(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the field stays empty if Home Assistant does not know its address."""
    with patch("custom_components.pleje.connect.get_url", side_effect=NoURLAvailableError):
        result = await open_connect(hass, aioclient_mock, features(home_assistant=False))
    assert suggested(result)[CONF_HOME_ASSISTANT_URL] is None


@pytest.mark.usefixtures("disable_sse")
async def test_connect_later_through_the_options(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the options offer the same step and replace a user from before."""
    old_user = await hass.auth.async_create_system_user("Pleje", group_ids=[GROUP_ID_USER])
    entry = make_entry(data={CONF_HA_USER_ID: old_user.id}, options={"calendar_days": 30})
    await setup_entry(hass, aioclient_mock, entry, info=features(home_assistant=False))

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["settings", "connect"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connect"}
    )
    assert result["step_id"] == "connect"

    aioclient_mock.post(VERBUND_URL, status=409, json={"fehler": "Schon verbunden"})
    user_input = {CONF_CONNECT_HOME_ASSISTANT: True, CONF_HOME_ASSISTANT_URL: HA_URL}
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)
    assert result["errors"] == {CONF_HOME_ASSISTANT_URL: "home_assistant_conflict"}
    assert await pleje_users(hass) == [old_user]

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock)
    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    result = await hass.config_entries.options.async_configure(result["flow_id"], user_input)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY

    [user] = await pleje_users(hass)
    assert user.id != old_user.id
    assert entry.data[CONF_HA_USER_ID] == user.id
    assert entry.options == {"calendar_days": 30}
    # The entities know about the new connection without waiting for a poll
    assert entry.runtime_data.data.info.funktionen.home_assistant is True


@pytest.mark.parametrize("connect", [True, False])
async def test_connect_through_the_options_of_an_entry_that_is_not_loaded(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    connect: bool,
) -> None:
    """Test the step does not need the entry, and can be left without connecting."""
    mock_config_entry.add_to_hass(hass)
    info = features(home_assistant=False)
    aioclient_mock.get(f"{BASE_URL}/api/v1/info", json=info)
    aioclient_mock.get(VERBUND_URL, json=connections(info))
    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "connect"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_CONNECT_HOME_ASSISTANT: connect, CONF_HOME_ASSISTANT_URL: HA_URL},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [user.id for user in await pleje_users(hass)] == [
        *([mock_config_entry.data[CONF_HA_USER_ID]] if connect else [])
    ]
    assert (CONF_HA_USER_ID in mock_config_entry.data) is connect


@pytest.mark.usefixtures("disable_sse")
@pytest.mark.parametrize("answer", [{"json": {}}, {"exc": aiohttp.ClientError("down")}])
async def test_removing_the_entry_revokes_access(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any]
) -> None:
    """Test the user goes, whether or not Pleje can still be told about it."""
    user = await hass.auth.async_create_system_user("Pleje", group_ids=[GROUP_ID_USER])
    refresh_token = await hass.auth.async_create_refresh_token(user)
    token = hass.auth.async_create_access_token(refresh_token)
    entry = make_entry(data={CONF_HA_USER_ID: user.id})
    await setup_entry(hass, aioclient_mock, entry)
    aioclient_mock.delete(f"{VERBUND_URL}/home_assistant", **answer)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not await pleje_users(hass)
    assert hass.auth.async_validate_access_token(token) is None
    assert len(requests(aioclient_mock, "DELETE", "/verbund/home_assistant")) == 1


@pytest.mark.usefixtures("disable_sse")
async def test_removing_the_entry_keeps_what_it_did_not_create(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test a connection the user made in Pleje stays, and so do people."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    assert not requests(aioclient_mock, "DELETE", "/verbund/home_assistant")

    person = await hass.auth.async_create_user("Beispielperson", group_ids=[GROUP_ID_USER])
    entry = make_entry(data={CONF_HA_USER_ID: person.id})
    entry.add_to_hass(hass)
    aioclient_mock.delete(f"{VERBUND_URL}/home_assistant", json={})
    await hass.config_entries.async_remove(entry.entry_id)
    assert await hass.auth.async_get_user(person.id) is person
