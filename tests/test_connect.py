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
from homeassistant.auth.const import GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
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
        CONF_CONNECT_HOME_ASSISTANT: False,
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
    assert [group.id for group in user.groups] == [GROUP_ID_READ_ONLY]
    assert user.permissions.check_entity("sensor.water", POLICY_READ)
    assert not user.permissions.check_entity("lock.front_door", POLICY_CONTROL)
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
        ({"json": {**CONNECTED, "gegenseitig": False}}, "home_assistant_failed"),
        ({"json": {"app": "pleje"}}, "home_assistant_failed"),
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
) -> None:
    """Test Styr disappears from the form once it is connected."""
    add_styr(hass)
    result = await open_connect(hass, aioclient_mock, features(home_assistant=False, styr=False))

    async def _answer(method: str, url: Any, data: dict[str, Any]) -> AiohttpClientMockResponse:
        if data["app"] == "styr":
            return AiohttpClientMockResponse(method, url, json=CONNECTED)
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


@pytest.mark.usefixtures("mock_setup_entry")
async def test_one_way_styr_can_be_retried_or_skipped(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A Docker peer may not reach the Supervisor hostname for the return trip."""
    add_styr(hass)
    info = features(styr=True)
    state = connections(info)
    state["styr"]["gegenseitig"] = False
    aioclient_mock.get(f"{BASE_URL}/api/v1/info", json=info)
    aioclient_mock.get(VERBUND_URL, json=state)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_USER},
        data={CONF_URL: BASE_URL, CONF_API_KEY: API_KEY},
    )
    assert result["step_id"] == "connect"
    aioclient_mock.post(VERBUND_URL, json={**CONNECTED, "gegenseitig": False})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CONNECT_STYR: True}
    )
    assert result["errors"] == {CONF_CONNECT_STYR: "styr_one_way_no_reason"}
    assert requests(aioclient_mock, "POST", "/verbund")[0]["ersetzen"] is False
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CONNECT_STYR: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(requests(aioclient_mock, "POST", "/verbund")) == 1


@pytest.mark.usefixtures("disable_sse")
@pytest.mark.parametrize("through_options", [False, True])
async def test_one_way_styr_says_why(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, through_options: bool
) -> None:
    """Test both forms pass on why Styr does not know Pleje."""
    add_styr(hass)
    if through_options:
        entry = make_entry()
        await setup_entry(hass, aioclient_mock, entry, info=features(styr=False))
        manager: Any = hass.config_entries.options
        menu = await manager.async_init(entry.entry_id)
        form = await manager.async_configure(menu["flow_id"], {"next_step_id": "connect"})
    else:
        manager = hass.config_entries.flow
        form = await open_connect(hass, aioclient_mock, features(styr=False))
    assert form["step_id"] == "connect"

    reason = "Styr ist schon mit einem anderen Pleje verbunden."
    answer = {**CONNECTED, "gegenseitig": False, "grund": reason}
    aioclient_mock.post(VERBUND_URL, json=answer)
    result = await manager.async_configure(form["flow_id"], {CONF_CONNECT_STYR: True})
    assert result["errors"] == {CONF_CONNECT_STYR: "styr_one_way"}
    assert result["description_placeholders"] == {"reason": reason}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_choose_between_two_styr_households(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the user decides which Styr belongs to this Pleje."""
    old = add_styr(hass, "Styr (Zuhause)")
    new = add_styr(
        hass,
        "Styr (Ferienhaus)",
        data={CONF_URL: "http://styr2.example.net", CONF_API_KEY: "styr_2"},
    )
    result = await open_connect(hass, aioclient_mock, features(styr=False))
    assert suggested(result) == {CONF_CONNECT_STYR: False, CONF_STYR_ENTRY: new.entry_id}

    aioclient_mock.post(VERBUND_URL, json=CONNECTED)
    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_CONNECT_STYR: True, CONF_STYR_ENTRY: old.entry_id}
        )
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [body] = requests(aioclient_mock, "POST", "/verbund")
    assert body["url"] == old.data[CONF_URL]
    assert body["schluessel"] == old.data[CONF_API_KEY]


async def test_two_styr_households_without_a_name(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test entries with the same title are told apart by their address."""
    add_styr(hass, "Styr")
    add_styr(hass, "Styr", data={CONF_URL: "http://styr2.example.net", CONF_API_KEY: "styr_2"})
    result = await open_connect(hass, aioclient_mock, features(styr=False))
    options = result["data_schema"].schema[CONF_STYR_ENTRY].config["options"]
    assert {option["label"] for option in options} == {
        f"Styr ({STYR_URL})",
        "Styr (http://styr2.example.net)",
    }


@pytest.mark.usefixtures("mock_setup_entry")
async def test_a_reinstalled_styr_is_the_one_to_connect(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test an entry whose key was rejected is not offered.

    After a reinstallation it stays loaded until Home Assistant restarts, right next
    to the entry that works, and both have the same name.
    """
    add_styr(hass, "Styr")
    gone = add_styr(hass, "Styr", data={CONF_URL: "http://styr", CONF_API_KEY: "styr_gone"})
    with patch.object(
        type(gone),
        "async_get_active_flows",
        lambda entry, _hass, sources: ["flow"] if entry is gone and "reauth" in sources else [],
    ):
        result = await open_connect(hass, aioclient_mock, features(styr=False))
    # One is left, so there is nothing to choose from
    assert suggested(result) == {CONF_CONNECT_STYR: False}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_docker_with_styr_app_is_opt_in(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A Docker peer cannot normally use the internal Styr app hostname."""
    add_styr(hass, source=config_entries.SOURCE_HASSIO)
    result = await open_connect(hass, aioclient_mock, features(styr=False))
    assert suggested(result) == {CONF_CONNECT_STYR: False}


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize(
    ("status", "managed"),
    [
        ({"fest": True, "url": "http://supervisor-api/core"}, True),
        ({"url": "http://supervisor/core"}, True),
        ({"url": "http://supervisor/core/"}, True),
        ({"url": "http://homeassistant:8123"}, False),
        ({"fest": False, "url": "http://supervisor/core"}, False),
    ],
)
async def test_supervisor_outage_does_not_require_a_second_ha_user(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: dict[str, Any],
    managed: bool,
) -> None:
    """Keep automatic HA access even if Core is still starting. Styr remains optional."""
    add_styr(hass, source=config_entries.SOURCE_HASSIO)
    info = features(styr=False)
    state = connections(info, home_assistant="fehler")
    state["home_assistant"].update(status)
    app_url = "http://local-pleje:3000"
    aioclient_mock.get(f"{app_url}/api/v1/info", json=info)
    aioclient_mock.get(f"{app_url}/api/v1/verbund", json=state)
    config = {"host": "local-pleje", "port": 3000, "api_key": API_KEY}
    start = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_HASSIO},
        data=HassioServiceInfo(config=config, name="Pleje", slug="local_pleje", uuid="1"),
    )
    result = await hass.config_entries.flow.async_configure(start["flow_id"], {})
    fields = suggested(dict(result))
    assert fields[CONF_CONNECT_STYR] is False
    assert (CONF_CONNECT_HOME_ASSISTANT in fields) is not managed
    assert (CONF_HOME_ASSISTANT_URL in fields) is not managed
    if managed:
        done = await hass.config_entries.flow.async_configure(
            start["flow_id"], {CONF_CONNECT_STYR: False}
        )
        assert done["type"] is FlowResultType.CREATE_ENTRY
        assert not await pleje_users(hass)
        assert not requests(aioclient_mock, "POST", "/verbund")


@pytest.mark.parametrize("styr_app", [False, True])
@pytest.mark.usefixtures("mock_setup_entry")
async def test_app_uses_the_supervisor_network(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, styr_app: bool
) -> None:
    """Test the Pleje app is offered an address that works between containers."""
    add_styr(hass, source=config_entries.SOURCE_HASSIO if styr_app else config_entries.SOURCE_USER)
    info = features(home_assistant=False, styr=False)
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
    assert suggested(dict(result))[CONF_CONNECT_STYR] is False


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


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("missing", ["home_assistant", "styr"])
async def test_partial_connection_status_does_not_block_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, missing: str
) -> None:
    """An incomplete response must not block adding Pleje or imply replacement."""
    state = connections(features())
    del state[missing]
    aioclient_mock.get(VERBUND_URL, json=state)
    result = await open_connect(hass, aioclient_mock, features())
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not requests(aioclient_mock, "POST", "/verbund")


@pytest.mark.usefixtures("mock_setup_entry")
@pytest.mark.parametrize("styr_app", [False, True])
@pytest.mark.parametrize("broken", [False, True])
async def test_retry_return_path_in_fresh_app_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, styr_app: bool, broken: bool
) -> None:
    """Retry the same App discovery without creating a second household or HA user."""
    styr_url = "http://local-styr:3000" if styr_app else STYR_URL
    add_styr(
        hass,
        source=config_entries.SOURCE_HASSIO if styr_app else config_entries.SOURCE_USER,
        data={CONF_URL: styr_url, CONF_API_KEY: STYR_KEY},
    )
    info = features(home_assistant=False, styr=False)
    app_url = "http://local-pleje:3000"
    aioclient_mock.get(f"{app_url}/api/v1/info", json=info)
    aioclient_mock.get(
        f"{app_url}/api/v1/verbund", json=connections(info, styr="fehler" if broken else "aus")
    )
    config = {"host": "local-pleje", "port": 3000, "api_key": API_KEY}
    discovery = HassioServiceInfo(config=config, name="Pleje", slug="local_pleje", uuid="1")
    flow = hass.config_entries.flow
    context: config_entries.ConfigFlowContext = {"source": config_entries.SOURCE_HASSIO}
    start = await flow.async_init(DOMAIN, context=context.copy(), data=discovery)
    flow_id = start["flow_id"]
    await flow.async_configure(flow_id, {})
    aioclient_mock.post(f"{app_url}/api/v1/verbund", json={**CONNECTED, "gegenseitig": False})
    selection = {
        CONF_CONNECT_STYR: True,
        CONF_CONNECT_HOME_ASSISTANT: True,
        CONF_HOME_ASSISTANT_URL: "http://homeassistant:8123",
    }
    failed = await flow.async_configure(flow_id, selection)
    assert failed["errors"] == {CONF_CONNECT_STYR: "styr_one_way_no_reason"}
    assert not await pleje_users(hass)
    assert not hass.config_entries.async_entries(DOMAIN)
    [first] = requests(aioclient_mock, "POST", "/verbund")
    assert first["ersetzen"] is broken
    assert first["url"] == styr_url
    assert first["deine_url"] == app_url

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{app_url}/api/v1/info", json=info)
    aioclient_mock.post(f"{app_url}/api/v1/verbund", json=CONNECTED)
    result = await flow.async_configure(flow_id, selection)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    retry, ha = requests(aioclient_mock, "POST", "/verbund")
    assert retry == {**first, "ersetzen": False}
    assert ha["app"] == "home_assistant"
    again = await flow.async_init(DOMAIN, context=context.copy(), data=discovery)
    assert again["reason"] == "already_configured"
    [entry] = hass.config_entries.async_entries(DOMAIN)
    [user] = await pleje_users(hass)
    assert entry.data[CONF_HA_USER_ID] == user.id


@pytest.mark.usefixtures("mock_setup_entry")
async def test_wrong_app_cannot_confirm_return_path(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Only Pleje can confirm that Styr knows it."""
    add_styr(hass)
    start = await open_connect(hass, aioclient_mock, features(styr=False))
    aioclient_mock.post(VERBUND_URL, json={**CONNECTED, "app": "vink"})
    result = await hass.config_entries.flow.async_configure(
        start["flow_id"], {CONF_CONNECT_STYR: True}
    )
    assert result["errors"] == {CONF_CONNECT_STYR: "styr_failed"}
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.usefixtures("mock_setup_entry")
async def test_retry_keeps_selected_household(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Retrying without repeating the selector must not contact the first household."""
    add_styr(hass, "Styr (Zuhause)")
    selected = add_styr(
        hass,
        "Styr (Ferienhaus)",
        data={CONF_URL: "http://styr2.example.net", CONF_API_KEY: "styr_2"},
    )
    start = await open_connect(hass, aioclient_mock, features(styr=False))
    aioclient_mock.post(VERBUND_URL, json={**CONNECTED, "gegenseitig": False})
    failed = await hass.config_entries.flow.async_configure(
        start["flow_id"], {CONF_CONNECT_STYR: True, CONF_STYR_ENTRY: selected.entry_id}
    )
    assert failed["errors"] == {CONF_CONNECT_STYR: "styr_one_way_no_reason"}
    await hass.config_entries.flow.async_configure(start["flow_id"], {CONF_CONNECT_STYR: True})
    first, retry = requests(aioclient_mock, "POST", "/verbund")
    assert retry == first


@pytest.mark.usefixtures("disable_sse")
async def test_existing_pleje_user_loses_control_but_keeps_connection(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Upgrade only the account that this entry created, preserving its token."""
    user = await hass.auth.async_create_system_user("Pleje", group_ids=[GROUP_ID_USER])
    other = await hass.auth.async_create_user("Pleje", group_ids=[GROUP_ID_USER])
    token = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(user))
    assert user.permissions.check_entity("lock.front_door", POLICY_CONTROL)
    await setup_entry(hass, aioclient_mock, make_entry(data={CONF_HA_USER_ID: user.id}))
    assert not user.permissions.check_entity("lock.front_door", POLICY_CONTROL)
    assert user.permissions.check_entity("sensor.water", POLICY_READ)
    assert hass.auth.async_validate_access_token(token) is not None
    assert other.permissions.check_entity("lock.front_door", POLICY_CONTROL)


@pytest.mark.usefixtures("disable_sse")
async def test_unprivileged_account_is_not_promoted(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An account stripped of all permissions stays restricted during setup."""
    user = await hass.auth.async_create_system_user("Pleje", group_ids=[])
    await setup_entry(hass, aioclient_mock, make_entry(data={CONF_HA_USER_ID: user.id}))
    assert not user.permissions.check_entity("sensor.water", POLICY_READ)
