"""Async HTTP and SSE client for the Pleje API v1."""

from collections.abc import AsyncIterator, Callable, Iterable
import json
import logging
from typing import Any

import aiohttp

from .const import (
    API_TIMEOUT_SECONDS,
    APP_HOME_ASSISTANT,
    APP_PLEJE,
    APP_STYR,
    CONNECT_TIMEOUT_SECONDS,
    CONNECTION_MANAGED,
    CONNECTION_UP,
    SSE_HEARTBEAT_TIMEOUT,
)
from .models import (
    PlejeBatteries,
    PlejeBatteryReplacedResult,
    PlejeCalendarEntry,
    PlejeCompleteResult,
    PlejeCompletion,
    PlejeConnectResult,
    PlejeInfo,
    PlejeMaterial,
    PlejeSkipResult,
    PlejeSseEvent,
    PlejeStockResult,
    PlejeTask,
    PlejeTaskList,
    PlejeToday,
)

_LOGGER = logging.getLogger(__name__)


class PlejeApiError(Exception):
    """Base exception for Pleje API errors."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        """Keep the message of the server and the HTTP status."""
        super().__init__(message)
        self.status = status
        self.message = message


class PlejeConnectionError(PlejeApiError):
    """Raised when Pleje cannot be reached or gives an unexpected answer."""


class PlejeRedirectError(PlejeConnectionError):
    """Raised when the address leads to another one.

    Nothing follows it there: aiohttp drops the API key on the way, and the answer
    would be that the key is wrong.
    """


class PlejeWrongAppError(PlejeConnectionError):
    """Raised when something else than Pleje answers at the address."""


class PlejeAuthError(PlejeApiError):
    """Raised on HTTP 401 when the API key is missing, invalid, or revoked."""


class PlejeScopeError(PlejeAuthError):
    """Raised on HTTP 403 when the API key lacks the 'haushalt' scope."""


class PlejeBadRequestError(PlejeApiError):
    """Raised on HTTP 400 when input validation fails."""


class PlejeNotFoundError(PlejeApiError):
    """Raised on HTTP 404 when a resource does not exist."""


class PlejeConflictError(PlejeApiError):
    """Raised on HTTP 409 when something is not possible right now."""


class PlejeUnprocessableError(PlejeApiError):
    """Raised on HTTP 422 when Pleje does not find the other app at its address."""


_ERRORS: dict[int, type[PlejeApiError]] = {
    400: PlejeBadRequestError,
    401: PlejeAuthError,
    403: PlejeScopeError,
    404: PlejeNotFoundError,
    409: PlejeConflictError,
    422: PlejeUnprocessableError,
}


class PlejeApiClient:
    """Async client for Pleje API v1 using an injected aiohttp ClientSession."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        session: aiohttp.ClientSession,
    ) -> None:
        """Initialize the client."""
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._session = session

    @property
    def base_url(self) -> str:
        """Return the normalized base URL."""
        return self._base_url

    def _headers(self, accept: str = "application/json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": accept,
            "X-Pleje-Client": "home-assistant",
        }

    @staticmethod
    async def _raise_for_status(response: aiohttp.ClientResponse) -> None:
        """Raise the matching error with the message Pleje sent."""
        if 200 <= response.status < 300:
            return
        message = f"HTTP {response.status}"
        if 300 <= response.status < 400:
            raise PlejeRedirectError(message, status=response.status)
        try:
            payload = await response.json(content_type=None)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("fehler"), str):
            message = payload["fehler"] or message
        raise _ERRORS.get(response.status, PlejeConnectionError)(message, status=response.status)

    async def _request[T](
        self,
        method: str,
        path: str,
        parse: Callable[[dict[str, Any]], T],
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = API_TIMEOUT_SECONDS,  # noqa: ASYNC109
    ) -> T:
        """Send a request to /api/v1 and parse the JSON object in the answer."""
        try:
            async with self._session.request(
                method,
                f"{self._base_url}/api/v1{path}",
                headers=self._headers(),
                params=params,
                json=json_body,
                timeout=aiohttp.ClientTimeout(total=timeout),
                allow_redirects=False,
            ) as response:
                await self._raise_for_status(response)
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PlejeConnectionError(
                f"Error communicating with Pleje: {err or type(err).__name__}"
            ) from err
        except ValueError as err:
            raise PlejeConnectionError(f"Invalid JSON from Pleje at {path}") from err

        if not isinstance(data, dict):
            raise PlejeConnectionError(f"Unexpected non-object JSON from Pleje at {path}")
        try:
            return parse(data)
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            raise PlejeConnectionError(f"Malformed answer from Pleje at {path}: {err!r}") from err

    async def async_get_info(self) -> PlejeInfo:
        """Fetch instance metadata via GET /api/v1/info."""

        def _parse(data: dict[str, Any]) -> PlejeInfo:
            if data.get("app") != APP_PLEJE:
                raise PlejeWrongAppError("The server at this address is not Pleje")
            return PlejeInfo.from_dict(data)

        return await self._request("GET", "/info", _parse)

    async def async_get_today(self) -> PlejeToday:
        """Fetch the overview via GET /api/v1/heute."""
        return await self._request("GET", "/heute", PlejeToday.from_dict)

    async def async_get_devices(self) -> dict[int, str]:
        """Include active devices even if they have no scheduled task or supply."""
        return await self._request(
            "GET",
            "/geraete",
            lambda data: {int(item["id"]): str(item["name"]) for item in data["geraete"]},
        )

    async def async_get_tasks(self, statuses: Iterable[str] | None = None) -> PlejeTaskList:
        """Fetch tasks via GET /api/v1/aufgaben, most urgent first."""
        params = {"stand": ",".join(statuses)} if statuses else None
        return await self._request("GET", "/aufgaben", PlejeTaskList.from_dict, params=params)

    async def async_complete_task(
        self,
        task_id: int,
        *,
        completed_on: str | None = None,
        note: str | None = None,
        cost: float | None = None,
        deduct_material: bool | None = None,
    ) -> PlejeCompleteResult:
        """Complete a task via POST /api/v1/aufgaben/{id}/erledigen."""
        payload = {
            "am": completed_on,
            "notiz": note,
            "kosten": cost,
            "ausbuchen": deduct_material,
        }
        return await self._request(
            "POST",
            f"/aufgaben/{task_id}/erledigen",
            PlejeCompleteResult.from_dict,
            json_body={key: value for key, value in payload.items() if value is not None},
        )

    async def async_snooze_task(self, task_id: int, until: str | None) -> PlejeTask:
        """Postpone a task via POST /api/v1/aufgaben/{id}/verschieben, None cancels it."""
        return await self._request(
            "POST",
            f"/aufgaben/{task_id}/verschieben",
            lambda data: PlejeTask.from_dict(data["aufgabe"]),
            json_body={"bis": until},
        )

    async def async_skip_task(self, task_id: int) -> PlejeSkipResult:
        """Skip a task once via POST /api/v1/aufgaben/{id}/auslassen."""
        return await self._request(
            "POST",
            f"/aufgaben/{task_id}/auslassen",
            PlejeSkipResult.from_dict,
            json_body={},
        )

    async def async_get_completions(self, days: int) -> list[PlejeCompletion]:
        """Fetch what was done lately via GET /api/v1/erledigt, newest first."""
        return await self._request(
            "GET",
            "/erledigt",
            lambda data: [PlejeCompletion.from_dict(entry) for entry in data["eintraege"]],
            params={"tage": str(days)},
        )

    async def async_undo_completion(self, completion_id: int) -> dict[str, Any]:
        """Take back a completed or skipped task via DELETE /api/v1/erledigt/{id}."""
        return await self._request("DELETE", f"/erledigt/{completion_id}", dict)

    async def async_get_calendar(self, start: str, end: str) -> list[PlejeCalendarEntry]:
        """Fetch due dates and completed tasks via GET /api/v1/kalender."""
        return await self._request(
            "GET",
            "/kalender",
            lambda data: [PlejeCalendarEntry.from_dict(entry) for entry in data["eintraege"]],
            params={"von": start, "bis": end},
        )

    async def async_get_batteries(self) -> PlejeBatteries:
        """Fetch all batteries via GET /api/v1/batterien."""
        return await self._request("GET", "/batterien", PlejeBatteries.from_dict)

    async def async_battery_replaced(
        self, battery_id: str, replaced_on: str | None = None
    ) -> PlejeBatteryReplacedResult:
        """Record a battery change via POST /api/v1/batterien/gewechselt."""
        payload = {"id": battery_id}
        if replaced_on is not None:
            payload["am"] = replaced_on
        return await self._request(
            "POST",
            "/batterien/gewechselt",
            PlejeBatteryReplacedResult.from_dict,
            json_body=payload,
        )

    async def async_add_batteries_to_shopping_list(self) -> dict[str, Any]:
        """Put missing cells on Styr's list via POST /api/v1/batterien/auf-die-liste."""
        return await self._request("POST", "/batterien/auf-die-liste", dict, json_body={})

    async def async_get_material(self) -> list[PlejeMaterial]:
        """Fetch consumables via GET /api/v1/material, missing ones first."""
        return await self._request(
            "GET",
            "/material",
            lambda data: [PlejeMaterial.from_dict(item) for item in data["material"]],
        )

    async def async_set_material_stock(self, material_id: int, stock: int) -> PlejeStockResult:
        """Set the counted stock via PATCH /api/v1/material/{id}."""
        return await self._request(
            "PATCH",
            f"/material/{material_id}",
            PlejeStockResult.from_dict,
            json_body={"bestand": stock},
        )

    async def async_order_material(self, material_id: int, quantity: int) -> dict[str, Any]:
        """Record an order via POST /api/v1/material/{id}/bestellen."""
        return await self._request(
            "POST",
            f"/material/{material_id}/bestellen",
            dict,
            json_body={"menge": quantity},
        )

    async def async_order_arrived(self, order_id: int) -> dict[str, Any]:
        """Record a delivery via POST /api/v1/bestellungen/{id}/angekommen."""
        return await self._request(
            "POST", f"/bestellungen/{order_id}/angekommen", dict, json_body={}
        )

    async def async_get_connections(self, *, is_app: bool = False) -> dict[str, str]:
        """Fetch the state of each connection from GET /api/v1/verbund."""

        def _parse(data: dict[str, Any]) -> dict[str, str]:
            # Missing states are unknown, not an invitation to connect.
            if APP_HOME_ASSISTANT not in data or APP_STYR not in data:
                raise PlejeConnectionError("Incomplete connection status from Pleje")
            states = {app: str(connection["stand"]) for app, connection in data.items()}
            # A Supervisor-managed connection can be down while Core is starting.
            # Older apps omit "fest" and use the Supervisor's internal Core URL.
            ha = data[APP_HOME_ASSISTANT]
            if ha.get("fest") is True or (
                is_app
                and "fest" not in ha
                and str(ha.get("url")).rstrip("/") == "http://supervisor/core"
            ):
                states[APP_HOME_ASSISTANT] = CONNECTION_MANAGED
            if states[APP_STYR] == CONNECTION_UP and data[APP_STYR].get("gegenseitig") is False:
                states[APP_STYR] = "einseitig"
            return states

        return await self._request("GET", "/verbund", _parse)

    async def async_connect_app(
        self,
        app: str,
        *,
        url: str,
        api_key: str,
        borrowed: bool = False,
        replace: bool = False,
        pleje_url: str | None = None,
    ) -> PlejeConnectResult:
        """Introduce another app via POST /api/v1/verbund."""
        payload: dict[str, Any] = {
            "app": app,
            "url": url,
            "schluessel": api_key,
            "leihweise": borrowed,
            "ersetzen": replace,
        }
        if pleje_url is not None:
            payload["deine_url"] = pleje_url

        def _parse(data: dict[str, Any]) -> PlejeConnectResult:
            if data.get("app") != APP_PLEJE:
                raise PlejeWrongAppError("Unexpected app in connection response")
            return PlejeConnectResult.from_dict(data)

        return await self._request(
            "POST",
            "/verbund",
            _parse,
            json_body=payload,
            timeout=CONNECT_TIMEOUT_SECONDS,
        )

    async def async_disconnect_app(self, app: str) -> None:
        """Forget another app via DELETE /api/v1/verbund/{app}."""
        await self._request("DELETE", f"/verbund/{app}", dict)

    async def async_stream_events(
        self, *, on_connected: Callable[[], None]
    ) -> AsyncIterator[PlejeSseEvent]:
        """Subscribe to GET /api/v1/ereignisse and yield parsed SSE events."""
        timeout = aiohttp.ClientTimeout(
            total=None,
            sock_connect=API_TIMEOUT_SECONDS,
            sock_read=SSE_HEARTBEAT_TIMEOUT,
        )
        try:
            async with self._session.get(
                f"{self._base_url}/api/v1/ereignisse",
                headers={**self._headers("text/event-stream"), "Cache-Control": "no-cache"},
                timeout=timeout,
                allow_redirects=False,
            ) as response:
                await self._raise_for_status(response)
                on_connected()
                event_name = "message"
                data_lines: list[str] = []

                async for raw_line in response.content:
                    line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                    if not line:
                        if data_lines:
                            yield PlejeSseEvent(event_name, _parse_event(event_name, data_lines))
                        event_name = "message"
                        data_lines = []
                        continue

                    # A line starting with a colon is a comment, such as the heartbeat
                    name, _, value = line.partition(":")
                    if name == "event":
                        event_name = value.removeprefix(" ")
                    elif name == "data":
                        data_lines.append(value.removeprefix(" "))
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PlejeConnectionError(f"SSE connection lost: {err or type(err).__name__}") from err


def _parse_event(event_name: str, data_lines: list[str]) -> dict[str, Any]:
    """Return the JSON object of an event, or an empty one if it is broken."""
    try:
        payload = json.loads("\n".join(data_lines))
    except ValueError:
        _LOGGER.debug("Ignoring payload of Pleje event %s, it is not JSON", event_name)
        return {}
    return payload if isinstance(payload, dict) else {}
