"""DataUpdateCoordinator and SSE push manager for Pleje."""

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field, replace
from datetime import timedelta
from enum import Enum, auto
import logging
from time import monotonic
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import PlejeApiClient, PlejeApiError, PlejeAuthError, PlejeScopeError
from .const import (
    COMPLETED_DAYS,
    CONF_CALENDAR_DAYS,
    CONF_DEVICE_SENSORS,
    CONF_POLLING_INTERVAL,
    CONF_TODO_HORIZON,
    DEFAULT_CALENDAR_DAYS,
    DEFAULT_POLLING_INTERVAL,
    DEFAULT_TODO_HORIZON,
    DOMAIN,
    EVENT_PLEJE,
    HORIZON_STATUSES,
    POLLING_WHEN_SSE_CONNECTED,
    SSE_EVENT_BATTERIES,
    SSE_EVENT_BATTERY_REPLACED,
    SSE_EVENT_CONNECTIONS,
    SSE_EVENT_MATERIAL,
    SSE_EVENT_TASK_COMPLETED,
    SSE_EVENT_TASK_DUE,
    SSE_EVENT_TASKS,
    SSE_RECONNECT_BASE_DELAY,
    SSE_RECONNECT_MAX_DELAY,
    SSE_REFRESH_COOLDOWN,
    SSE_STRUCTURED_EVENTS,
    UNREACHABLE_REPAIR_THRESHOLD,
)
from .errors import error_translation
from .models import (
    PlejeBatteries,
    PlejeCalendarEntry,
    PlejeCompletion,
    PlejeInfo,
    PlejeMaterial,
    PlejeSseEvent,
    PlejeTaskList,
    PlejeToday,
)
from .repairs import clear_entry_issues, create_auth_issue, create_unreachable_issue

_LOGGER = logging.getLogger(__name__)

type PlejeConfigEntry = ConfigEntry[PlejeCoordinator]
type PlejeEventCallback = Callable[[dict[str, Any]], None]


class PlejePart(Enum):
    """Part of the data that can be refreshed on its own."""

    INFO = auto()
    TASKS = auto()
    BATTERIES = auto()
    MATERIAL = auto()


# What an SSE event makes outdated. A structured event refreshes as well: a task
# that becomes due with a new day has not been changed by anyone.
_EVENT_PARTS: dict[str, frozenset[PlejePart]] = {
    SSE_EVENT_TASKS: frozenset({PlejePart.TASKS}),
    SSE_EVENT_TASK_DUE: frozenset({PlejePart.TASKS}),
    SSE_EVENT_TASK_COMPLETED: frozenset({PlejePart.TASKS}),
    SSE_EVENT_BATTERIES: frozenset({PlejePart.BATTERIES}),
    SSE_EVENT_BATTERY_REPLACED: frozenset({PlejePart.BATTERIES}),
    SSE_EVENT_MATERIAL: frozenset({PlejePart.MATERIAL}),
    # Meter values, batteries, and stock all come from the connected apps
    SSE_EVENT_CONNECTIONS: frozenset(PlejePart),
}


@dataclass(frozen=True, slots=True)
class PlejeData:
    """Aggregated snapshot of a Pleje instance."""

    info: PlejeInfo
    today: PlejeToday
    tasks: PlejeTaskList
    completions: list[PlejeCompletion]
    calendar: list[PlejeCalendarEntry]
    batteries: PlejeBatteries
    material: list[PlejeMaterial]
    devices: dict[int, str] = field(default_factory=dict)


class PlejeCoordinator(DataUpdateCoordinator[PlejeData]):
    """Coordinate Pleje data via SSE push with automatic polling fallback."""

    config_entry: PlejeConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PlejeConfigEntry,
        client: PlejeApiClient,
    ) -> None:
        """Initialize the Pleje coordinator."""
        self.client = client
        self._polling_interval = timedelta(
            seconds=int(entry.options.get(CONF_POLLING_INTERVAL, DEFAULT_POLLING_INTERVAL))
        )
        self._sse_connected = False
        self._fetch_lock = asyncio.Lock()
        self._consecutive_failures = 0
        self._event_listeners: dict[str, list[PlejeEventCallback]] = {}
        self._outdated: set[PlejePart] = set()
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=self._polling_interval,
        )
        # One change in Pleje sends several events, answer them with one refresh
        self._outdated_debouncer = Debouncer(
            hass,
            _LOGGER,
            cooldown=SSE_REFRESH_COOLDOWN,
            immediate=False,
            function=self._async_refresh_outdated,
        )
        entry.async_on_unload(self._outdated_debouncer.async_shutdown)

    @property
    def calendar_days(self) -> int:
        """Return how many days ahead the calendar looks for the next event."""
        return int(self.config_entry.options.get(CONF_CALENDAR_DAYS, DEFAULT_CALENDAR_DAYS))

    @property
    def todo_statuses(self) -> frozenset[str]:
        """Return the task states that belong on the to-do list."""
        horizon = self.config_entry.options.get(CONF_TODO_HORIZON, DEFAULT_TODO_HORIZON)
        return HORIZON_STATUSES[horizon]

    @property
    def sse_connected(self) -> bool:
        """Return whether the SSE event stream is currently connected."""
        return self._sse_connected

    @property
    def consecutive_failures(self) -> int:
        """Return number of consecutive failed contact attempts."""
        return self._consecutive_failures

    @callback
    def async_add_event_listener(
        self,
        event_type: str,
        listener: PlejeEventCallback,
    ) -> CALLBACK_TYPE:
        """Register a listener for a specific structured Pleje SSE event."""
        listeners = self._event_listeners.setdefault(event_type, [])
        listeners.append(listener)

        @callback
        def _unsubscribe() -> None:
            listeners.remove(listener)

        return _unsubscribe

    async def _async_fetch(self, parts: set[PlejePart]) -> dict[str, Any]:
        """Fetch parts of the data at once, keyed by the fields of PlejeData."""
        requests: dict[str, Coroutine[Any, Any, Any]] = {"today": self.client.async_get_today()}
        if PlejePart.INFO in parts:
            requests["info"] = self.client.async_get_info()
        if PlejePart.TASKS in parts:
            today = dt_util.now().date()
            end = today + timedelta(days=self.calendar_days)
            requests["tasks"] = self.client.async_get_tasks()
            if self.config_entry.options.get(CONF_DEVICE_SENSORS, False):
                requests["devices"] = self.client.async_get_devices()
            requests["completions"] = self.client.async_get_completions(COMPLETED_DAYS)
            requests["calendar"] = self.client.async_get_calendar(
                today.isoformat(), end.isoformat()
            )
        if PlejePart.BATTERIES in parts:
            requests["batteries"] = self.client.async_get_batteries()
        if PlejePart.MATERIAL in parts:
            requests["material"] = self.client.async_get_material()
        results = await asyncio.gather(*requests.values())
        return dict(zip(requests, results, strict=True))

    async def _async_update_data(self) -> PlejeData:
        """Fetch a complete snapshot from Pleje."""
        async with self._fetch_lock:
            try:
                data = PlejeData(**await self._async_fetch(set(PlejePart)))
            except PlejeApiError as err:
                key, placeholders = error_translation(err)
                if isinstance(err, PlejeAuthError):
                    create_auth_issue(
                        self.hass,
                        self.config_entry,
                        insufficient_scope=isinstance(err, PlejeScopeError),
                    )
                    raise ConfigEntryAuthFailed(
                        translation_domain=DOMAIN, translation_key=key
                    ) from err
                self._consecutive_failures += 1
                if self._consecutive_failures >= UNREACHABLE_REPAIR_THRESHOLD:
                    create_unreachable_issue(self.hass, self.config_entry)
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key=key,
                    translation_placeholders=placeholders,
                ) from err

            self._consecutive_failures = 0
            clear_entry_issues(self.hass, self.config_entry.entry_id)
            return data

    async def async_refresh_parts(self, *parts: PlejePart) -> None:
        """Refresh the overview and the given parts immediately."""
        async with self._fetch_lock:
            try:
                changes = await self._async_fetch(set(parts))
            except PlejeApiError as err:
                # The next full refresh deals with a lasting problem
                _LOGGER.debug("Partial refresh failed: %s", err)
                return
            self.async_set_updated_data(replace(self.data, **changes))

    async def _async_refresh_outdated(self) -> None:
        """Refresh everything SSE events have reported as changed."""
        parts = self._outdated
        self._outdated = set()
        await self.async_refresh_parts(*parts)

    @callback
    def _set_sse_state(self, connected: bool) -> None:
        """Adjust polling interval based on whether SSE push is active."""
        if self._sse_connected == connected:
            return
        self._sse_connected = connected
        self.update_interval = POLLING_WHEN_SSE_CONNECTED if connected else self._polling_interval
        self._schedule_refresh()
        self.async_update_listeners()

    @callback
    def async_start_sse(self) -> None:
        """Start the SSE subscription, it ends with the config entry."""
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_sse_loop(),
            f"{DOMAIN}_sse_{self.config_entry.entry_id}",
        )

    async def _async_sse_loop(self) -> None:
        """Maintain the SSE connection with exponential backoff."""
        delay = SSE_RECONNECT_BASE_DELAY

        def _on_connected() -> None:
            _LOGGER.debug("Connected to Pleje SSE stream")
            self._set_sse_state(True)
            # Pleje does not repeat events that were missed in the meantime
            self.config_entry.async_create_task(self.hass, self.async_refresh())

        while True:
            started = monotonic()
            try:
                async for sse_event in self.client.async_stream_events(on_connected=_on_connected):
                    self._handle_sse_event(sse_event)
                # Stream ended cleanly (e.g. Pleje container restart)
                _LOGGER.debug("Pleje SSE stream closed by server; reconnecting")
            except PlejeAuthError as err:
                _LOGGER.warning("Pleje rejected the API key of the SSE stream: %s", err)
                self._set_sse_state(False)
                create_auth_issue(
                    self.hass,
                    self.config_entry,
                    insufficient_scope=isinstance(err, PlejeScopeError),
                )
                self.config_entry.async_start_reauth(self.hass)
                return
            except Exception as err:
                _LOGGER.debug("Pleje SSE stream interrupted: %s", err)

            self._set_sse_state(False)
            if monotonic() - started > SSE_RECONNECT_MAX_DELAY:
                # It worked for a while, so this is not another failed attempt
                delay = SSE_RECONNECT_BASE_DELAY
            await asyncio.sleep(delay)
            delay = min(delay * 2.0, SSE_RECONNECT_MAX_DELAY)

    @callback
    def _handle_sse_event(self, sse_event: PlejeSseEvent) -> None:
        """Dispatch an incoming SSE event to refreshes, entities, and HA bus."""
        event_type = sse_event.event_type
        _LOGGER.debug("Received Pleje SSE event %s", event_type)

        if event_type in SSE_STRUCTURED_EVENTS:
            self._dispatch_structured_event(event_type, sse_event.data)
        if (parts := _EVENT_PARTS.get(event_type)) is not None:
            self._outdated |= parts
            self._outdated_debouncer.async_schedule_call()

    @callback
    def _dispatch_structured_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Fire HA bus event and notify event entity listeners."""
        self.hass.bus.async_fire(
            EVENT_PLEJE,
            {
                **data,
                "entry_id": self.config_entry.entry_id,
                "instance_id": self.data.info.instanz_id,
                "event_type": event_type,
            },
        )
        for listener in list(self._event_listeners.get(event_type, ())):
            listener(data)
