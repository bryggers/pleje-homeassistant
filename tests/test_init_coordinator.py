"""Tests for integration setup, unload, coordinator, SSE push, and repairs."""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_capture_events
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.api import (
    PlejeAuthError,
    PlejeConnectionError,
    PlejeScopeError,
)
from custom_components.pleje.const import (
    CONF_SLUG,
    DOMAIN,
    EVENT_PLEJE,
    POLLING_WHEN_SSE_CONNECTED,
)
from custom_components.pleje.coordinator import PlejePart
from custom_components.pleje.models import PlejeSseEvent
from custom_components.pleje.repairs import auth_issue_id, unreachable_issue_id
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, issue_registry as ir

from .conftest import (
    BASE_URL,
    INFO_PAYLOAD,
    INSTANCE_ID,
    TASKS_PAYLOAD,
    TODAY_PAYLOAD,
    make_entry,
    mock_standard_endpoints,
    requests,
    setup_entry,
)

STREAM = "custom_components.pleje.api.PlejeApiClient.async_stream_events"

type FakeStream = Callable[..., AsyncIterator[PlejeSseEvent]]


@pytest.fixture(autouse=True)
def fast_reconnect() -> Any:
    """Do not wait for real between two attempts."""
    with (
        patch("custom_components.pleje.coordinator.SSE_RECONNECT_BASE_DELAY", 0.01),
        patch("custom_components.pleje.coordinator.SSE_REFRESH_COOLDOWN", 0.01),
    ):
        yield


@pytest.mark.usefixtures("disable_sse")
async def test_setup_device_and_unload(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test one service device per instance, which follows updates of Pleje."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    [device] = dr.async_entries_for_config_entry(device_registry, mock_config_entry.entry_id)
    assert device.identifiers == {(DOMAIN, INSTANCE_ID)}
    assert device.name == "Pleje (Musterhaus)"
    assert device.sw_version == "0.2.0"
    assert device.entry_type is dr.DeviceEntryType.SERVICE

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock, info={**INFO_PAYLOAD, "version": "0.3.0"})
    await mock_config_entry.runtime_data.async_refresh()
    [device] = dr.async_entries_for_config_entry(device_registry, mock_config_entry.entry_id)
    assert device.sw_version == "0.3.0"

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert not hass.config_entries.async_loaded_entries(DOMAIN)


@pytest.mark.usefixtures("disable_sse")
@pytest.mark.parametrize(
    ("link", "slug", "expected"),
    [
        ("https://pleje.example.net/", "local_pleje", "https://pleje.example.net"),
        (None, "local_pleje", "homeassistant://app/local_pleje"),
        (None, None, BASE_URL),
        ("kaputt", None, BASE_URL),
        # Without its public address, Pleje names itself like this
        ("http://localhost:3100", None, BASE_URL),
        ("http://127.0.0.1:3100", None, BASE_URL),
        ("http://[::1]:3100", None, BASE_URL),
    ],
)
async def test_configuration_url(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    aioclient_mock: AiohttpClientMocker,
    link: str | None,
    slug: str | None,
    expected: str,
) -> None:
    """Test the device opens Pleje in the way that works best."""
    entry = make_entry(data={CONF_SLUG: slug} if slug else {})
    await setup_entry(hass, aioclient_mock, entry, info={**INFO_PAYLOAD, "link": link})
    [device] = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    assert device.configuration_url == expected


@pytest.mark.parametrize(("status", "key"), [(401, "auth_failed"), (403, "auth_failed_scope")])
async def test_rejected_key_creates_repair(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    status: int,
    key: str,
) -> None:
    """Test a rejected key asks for a new one, and removing the entry cleans up."""
    mock_config_entry.add_to_hass(hass)
    aioclient_mock.get(f"{BASE_URL}/api/v1/info", status=status, json={"fehler": "Nein"})
    for path in ("heute", "aufgaben", "erledigt", "kalender", "batterien", "material"):
        aioclient_mock.get(f"{BASE_URL}/api/v1/{path}", status=status, json={"fehler": "Nein"})

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    issue = issue_registry.async_get_issue(DOMAIN, auth_issue_id(mock_config_entry.entry_id))
    assert issue is not None
    assert issue.translation_key == key
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH

    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    assert not issue_registry.async_get_issue(DOMAIN, auth_issue_id(mock_config_entry.entry_id))


async def test_setup_is_retried(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test setup waits for a Pleje that is not up yet."""
    mock_config_entry.add_to_hass(hass)
    for path in ("info", "heute", "aufgaben", "erledigt", "kalender", "batterien", "material"):
        aioclient_mock.get(f"{BASE_URL}/api/v1/{path}", exc=aiohttp.ClientError("down"))
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert mock_config_entry.error_reason_translation_key == "cannot_connect"


@pytest.mark.usefixtures("disable_sse")
@pytest.mark.parametrize(
    "answer", [{"exc": aiohttp.ClientError("down")}, {"status": 500, "json": {"fehler": "Oje"}}]
)
async def test_unreachable_repair_threshold_and_recovery(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    answer: dict[str, Any],
) -> None:
    """Test three failures in a row create a repair, and success removes it."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    issue_id = unreachable_issue_id(mock_config_entry.entry_id)

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE_URL}/api/v1/heute", **answer)
    mock_standard_endpoints(aioclient_mock)
    for failures in range(1, 4):
        assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
        await coordinator.async_refresh()
        assert coordinator.consecutive_failures == failures
        assert coordinator.last_update_success is False
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is not None

    aioclient_mock.clear_requests()
    mock_standard_endpoints(aioclient_mock)
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.usefixtures("disable_sse")
async def test_partial_refresh(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test a part is refreshed on its own, and an error keeps the old data."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    coordinator = mock_config_entry.runtime_data

    aioclient_mock.clear_requests()
    mock_standard_endpoints(
        aioclient_mock,
        aufgaben={**TASKS_PAYLOAD, "aufgaben": TASKS_PAYLOAD["aufgaben"][:1]},
        batterien={"bekannt": False, "zahlen": {}, "batterien": []},
    )
    await coordinator.async_refresh_parts(PlejePart.TASKS)
    assert len(coordinator.data.tasks.aufgaben) == 1
    assert {call[1].path.rpartition("/")[2] for call in aioclient_mock.mock_calls} == {
        "heute",
        "aufgaben",
        "erledigt",
        "kalender",
    }

    before = coordinator.data
    await coordinator.async_refresh_parts(PlejePart.BATTERIES)
    assert coordinator.data is before
    assert coordinator.last_update_success is True


def stream_of(*events: PlejeSseEvent, sent: asyncio.Event) -> FakeStream:
    """Return a stream that sends some events and stays open."""

    async def _stream(_self: Any, *, on_connected: Any = None) -> AsyncIterator[PlejeSseEvent]:
        on_connected()
        for event in events:
            yield event
        sent.set()
        await asyncio.Event().wait()

    return _stream


async def test_sse_push_refreshes_and_fires_events(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test events update the data at once and reach the bus and the event entities."""
    received = async_capture_events(hass, EVENT_PLEJE)
    due = {
        "aufgabe_id": 14,
        "titel": "Sieb reinigen",
        "geraet": "Geschirrspüler",
        "raum": None,
        "stand": "woche",
        "wichtig": False,
        "faellig_am": "2026-12-27",
        "text": "in 5 Tagen",
    }
    sent = asyncio.Event()
    stream = stream_of(
        PlejeSseEvent("pflege", {}),
        PlejeSseEvent("batterien", {}),
        PlejeSseEvent("material", {}),
        PlejeSseEvent("aufgabe_faellig", due),
        PlejeSseEvent("aufgabe_erledigt", {"erledigt_id": 7, "quelle": "ha"}),
        PlejeSseEvent("batterie_gewechselt", {"wechsel_id": 3, "quelle": "hand"}),
        PlejeSseEvent("etwas_neues", {}),
        sent=sent,
    )
    with patch(STREAM, new=stream):
        await setup_entry(hass, aioclient_mock, mock_config_entry)
        coordinator = mock_config_entry.runtime_data
        assert sent.is_set()
        assert coordinator.sse_connected is True
        assert coordinator.update_interval == POLLING_WHEN_SSE_CONNECTED

        assert [event.data["event_type"] for event in received] == [
            "aufgabe_faellig",
            "aufgabe_erledigt",
            "batterie_gewechselt",
        ]
        assert received[0].data == {
            **due,
            "entry_id": mock_config_entry.entry_id,
            "instance_id": INSTANCE_ID,
            "event_type": "aufgabe_faellig",
        }
        event_state = hass.states.get("event.pleje_musterhaus_task_due")
        assert event_state is not None
        assert event_state.attributes["titel"] == "Sieb reinigen"

        # Everything is loaded at setup and after connecting. All the events
        # together lead to one more refresh, which does not ask for the info.
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()
        assert len(requests(aioclient_mock, "GET", "/info")) == 2
        for path in ("/heute", "/aufgaben", "/batterien", "/material"):
            assert len(requests(aioclient_mock, "GET", path)) == 3

        assert await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_sse_event_updates_entities(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test a state changes shortly after Pleje reported a change."""
    trigger = asyncio.Event()

    async def _stream(_self: Any, *, on_connected: Any = None) -> AsyncIterator[PlejeSseEvent]:
        on_connected()
        await trigger.wait()
        yield PlejeSseEvent("pflege", {})
        await asyncio.Event().wait()

    with patch(STREAM, new=_stream):
        await setup_entry(hass, aioclient_mock, mock_config_entry)
        state = hass.states.get("sensor.pleje_musterhaus_due_tasks")
        assert state is not None
        assert state.state == "3"

        aioclient_mock.clear_requests()
        counts = {**TODAY_PAYLOAD["zahlen"], "jetzt": 2}
        mock_standard_endpoints(aioclient_mock, heute={**TODAY_PAYLOAD, "zahlen": counts})
        trigger.set()
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()
        state = hass.states.get("sensor.pleje_musterhaus_due_tasks")
        assert state is not None
        assert state.state == "2"
        await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_sse_reconnects_and_catches_up(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test interruptions fall back to polling, and every connection reloads all."""
    attempts = 0
    intervals: list[timedelta | None] = []
    connected = asyncio.Event()

    async def _flaky_stream(
        _self: Any, *, on_connected: Any = None
    ) -> AsyncIterator[PlejeSseEvent]:
        nonlocal attempts
        attempts += 1
        intervals.append(mock_config_entry.runtime_data.update_interval)
        if attempts == 1:
            raise PlejeConnectionError("dropped")
        on_connected()
        if attempts == 2:
            # The server closes the connection, like during a restart
            return
        if attempts == 3:
            raise ValueError("line too long")
        connected.set()
        await asyncio.Event().wait()
        yield PlejeSseEvent("nie", {})

    with patch(STREAM, new=_flaky_stream):
        await setup_entry(hass, aioclient_mock, mock_config_entry)
        await asyncio.wait_for(connected.wait(), timeout=5)
        await hass.async_block_till_done()
        assert attempts == 4
        assert intervals == [timedelta(seconds=300)] * 4
        assert mock_config_entry.runtime_data.sse_connected is True
        assert len(requests(aioclient_mock, "GET", "/info")) == 4
        # Polling worked all the time, so there is nothing to repair
        assert not issue_registry.issues
        await hass.config_entries.async_unload(mock_config_entry.entry_id)


async def test_backoff_starts_over_after_a_stable_connection(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the delay grows while Pleje is away, and only then."""
    delays: list[float] = []
    now = 1000.0
    # Seconds each connection lasts
    durations = iter([0.0, 0.0, 0.0, 120.0, 0.0])
    done = asyncio.Event()

    async def _stream(_self: Any, *, on_connected: Any = None) -> AsyncIterator[PlejeSseEvent]:
        nonlocal now
        now += next(durations)
        raise PlejeConnectionError("dropped")
        yield PlejeSseEvent("nie", {})

    real_sleep = asyncio.sleep

    async def _sleep(delay: float) -> None:
        if delay == 0:
            await real_sleep(0)
            return
        delays.append(delay)
        if len(delays) == 5:
            done.set()
            await asyncio.Event().wait()

    with (
        patch(STREAM, new=_stream),
        patch("custom_components.pleje.coordinator.SSE_RECONNECT_BASE_DELAY", 2.0),
        patch("custom_components.pleje.coordinator.asyncio.sleep", new=_sleep),
        patch("custom_components.pleje.coordinator.monotonic", side_effect=lambda: now),
    ):
        await setup_entry(hass, aioclient_mock, mock_config_entry)
        await done.wait()
    assert delays == [2.0, 4.0, 8.0, 2.0, 4.0]
    await hass.config_entries.async_unload(mock_config_entry.entry_id)


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (PlejeAuthError("revoked", status=401), "auth_failed"),
        (PlejeScopeError("scope", status=403), "auth_failed_scope"),
    ],
)
async def test_sse_stops_when_the_key_is_rejected(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    error: Exception,
    key: str,
) -> None:
    """Test a revoked key asks for a new one instead of trying forever."""
    attempts = 0

    async def _rejected(_self: Any, *, on_connected: Any = None) -> AsyncIterator[PlejeSseEvent]:
        nonlocal attempts
        attempts += 1
        raise error
        yield PlejeSseEvent("nie", {})

    with patch(STREAM, new=_rejected):
        await setup_entry(hass, aioclient_mock, mock_config_entry)
        await asyncio.sleep(0.05)
    assert attempts == 1
    issue = issue_registry.async_get_issue(DOMAIN, auth_issue_id(mock_config_entry.entry_id))
    assert issue is not None
    assert issue.translation_key == key
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
