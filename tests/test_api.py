"""Unit tests for the async Pleje API client and SSE parser."""

from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any, Self

import aiohttp
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.api import (
    PlejeApiClient,
    PlejeApiError,
    PlejeAuthError,
    PlejeBadRequestError,
    PlejeConflictError,
    PlejeConnectionError,
    PlejeNotFoundError,
    PlejeRedirectError,
    PlejeScopeError,
    PlejeUnprocessableError,
    PlejeWrongAppError,
)
from custom_components.pleje.models import PlejeConnectResult, PlejeMaterial
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import (
    API_KEY,
    BASE_URL,
    COMPLETE_RESULT,
    INFO_PAYLOAD,
    MATERIAL_PAYLOAD,
    TASK_LATER,
    TASK_OVERDUE,
    mock_standard_endpoints,
    requests,
)

API = f"{BASE_URL}/api/v1"


@pytest.fixture
async def client(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> PlejeApiClient:
    """Return a client whose address has a trailing slash."""
    return PlejeApiClient(f"{BASE_URL}/", API_KEY, async_get_clientsession(hass))


async def test_read_endpoints(client: PlejeApiClient, aioclient_mock: AiohttpClientMocker) -> None:
    """Test every GET endpoint, its parameters, and the bearer header."""
    mock_standard_endpoints(aioclient_mock)
    assert client.base_url == BASE_URL

    info = await client.async_get_info()
    assert info.version == "0.2.0"
    assert info.haushalt_name == "Musterhaus"
    assert info.link == "https://pleje.example.net"
    assert info.funktionen.styr is True
    assert info.funktionen.oidc is False

    today = await client.async_get_today()
    assert today.zahlen.jetzt == 3
    assert today.wichtig_ueberfaellig == 1
    assert today.naechste is not None
    assert today.naechste.titel == "Filter tauschen"
    assert today.batterien.still == 3
    assert today.material_bestellen == 1

    tasks = await client.async_get_tasks()
    assert [task.id for task in tasks.aufgaben] == [9, 12, 14, 21, 30]
    # The answer of an action is what Pleje sent, with nothing lost or reformatted
    assert tasks.aufgaben[0].to_dict() == TASK_OVERDUE
    assert tasks.aufgaben[4].to_dict() == TASK_LATER
    await client.async_get_tasks(["ueberfaellig", "woche"])
    assert aioclient_mock.mock_calls[-1][1].query == {"stand": "ueberfaellig,woche"}

    completions = await client.async_get_completions(7)
    assert [entry.quelle for entry in completions] == ["hand", "uebersprungen", "ha"]
    assert aioclient_mock.mock_calls[-1][1].query == {"tage": "7"}

    entries = await client.async_get_calendar("2026-12-22", "2027-03-22")
    assert entries[1].id == "21-2027-01-10"
    assert aioclient_mock.mock_calls[-1][1].query == {"von": "2026-12-22", "bis": "2027-03-22"}

    batteries = await client.async_get_batteries()
    assert batteries.bekannt is True
    assert batteries.batterien[2].stand == 9.5
    assert batteries.zettel[0].fehlt == 2

    material = await client.async_get_material()
    assert [item.to_dict() for item in material] == MATERIAL_PAYLOAD["material"]

    assert all(
        call[3]["Authorization"] == f"Bearer {API_KEY}" for call in aioclient_mock.mock_calls
    )


async def test_write_endpoints(client: PlejeApiClient, aioclient_mock: AiohttpClientMocker) -> None:
    """Test every write endpoint and the body it sends."""
    aioclient_mock.post(f"{API}/aufgaben/9/erledigen", json=COMPLETE_RESULT)
    aioclient_mock.post(f"{API}/aufgaben/9/verschieben", json={"aufgabe": TASK_OVERDUE})
    aioclient_mock.post(
        f"{API}/aufgaben/9/auslassen", json={"erledigt_id": 8, "aufgabe": TASK_OVERDUE}
    )
    aioclient_mock.delete(f"{API}/erledigt/7", json={"id": 7, "zurueckgenommen": True})
    aioclient_mock.post(
        f"{API}/batterien/gewechselt",
        json={"wechsel_id": 3, "name": "Fenster Bad", "hinweise": ["Noch eine da."]},
    )
    aioclient_mock.post(
        f"{API}/batterien/auf-die-liste", json={"eingetragen": [{"typ": "CR2032", "menge": 2}]}
    )
    aioclient_mock.patch(f"{API}/material/1", json={"id": 1, "name": "Filterset", "bestand": 3})
    aioclient_mock.post(f"{API}/material/1/bestellen", json={"bestellung_id": 4})
    aioclient_mock.post(f"{API}/bestellungen/4/angekommen", json={"id": 4, "angekommen": True})
    aioclient_mock.post(f"{API}/verbund", json={"app": "pleje", "gegenseitig": True})
    aioclient_mock.delete(f"{API}/verbund/home_assistant", json={})

    result = await client.async_complete_task(9)
    assert result.to_dict() == COMPLETE_RESULT
    await client.async_complete_task(
        9, completed_on="2026-12-20", note="Klasse F7", cost=0, deduct_material=False
    )
    assert requests(aioclient_mock, "POST", "/aufgaben/9/erledigen") == [
        {},
        {"am": "2026-12-20", "notiz": "Klasse F7", "kosten": 0, "ausbuchen": False},
    ]

    assert (await client.async_snooze_task(9, "2026-12-30")).id == 9
    await client.async_snooze_task(9, None)
    assert requests(aioclient_mock, "POST", "/aufgaben/9/verschieben") == [
        {"bis": "2026-12-30"},
        {"bis": None},
    ]

    assert (await client.async_skip_task(9)).erledigt_id == 8
    assert await client.async_undo_completion(7) == {"id": 7, "zurueckgenommen": True}

    replaced = await client.async_battery_replaced("fenster-bad")
    assert replaced.hinweise == ["Noch eine da."]
    await client.async_battery_replaced("fenster-bad", "2026-12-20")
    assert requests(aioclient_mock, "POST", "/batterien/gewechselt") == [
        {"id": "fenster-bad"},
        {"id": "fenster-bad", "am": "2026-12-20"},
    ]
    listed = await client.async_add_batteries_to_shopping_list()
    assert listed == {"eingetragen": [{"typ": "CR2032", "menge": 2}]}

    assert (await client.async_set_material_stock(1, 3)).bestand == 3
    assert requests(aioclient_mock, "PATCH", "/material/1") == [{"bestand": 3}]
    assert await client.async_order_material(1, 2) == {"bestellung_id": 4}
    assert requests(aioclient_mock, "POST", "/material/1/bestellen") == [{"menge": 2}]
    assert await client.async_order_arrived(4) == {"id": 4, "angekommen": True}

    connected = await client.async_connect_app("home_assistant", url="http://ha", api_key="t")
    assert connected == PlejeConnectResult(gegenseitig=True, grund=None)
    await client.async_connect_app(
        "styr", url="http://styr", api_key="s", borrowed=True, pleje_url=BASE_URL
    )
    assert requests(aioclient_mock, "POST", "/verbund") == [
        {
            "app": "home_assistant",
            "url": "http://ha",
            "schluessel": "t",
            "leihweise": False,
            "ersetzen": False,
        },
        {
            "app": "styr",
            "url": "http://styr",
            "schluessel": "s",
            "leihweise": True,
            "ersetzen": False,
            "deine_url": BASE_URL,
        },
    ]
    await client.async_disconnect_app("home_assistant")
    assert len(requests(aioclient_mock, "DELETE", "/verbund/home_assistant")) == 1


@pytest.mark.parametrize(
    ("status", "body", "expected", "message"),
    [
        (
            400,
            {"fehler": "am liegt in der Zukunft"},
            PlejeBadRequestError,
            "am liegt in der Zukunft",
        ),
        (401, {"fehler": "Ungültiger Schlüssel"}, PlejeAuthError, "Ungültiger Schlüssel"),
        (403, {"fehler": "Nur lesen"}, PlejeScopeError, "Nur lesen"),
        (404, {"fehler": "Unbekannt"}, PlejeNotFoundError, "Unbekannt"),
        (409, {"fehler": "Geht gerade nicht"}, PlejeConflictError, "Geht gerade nicht"),
        (422, {"fehler": "Kein Styr"}, PlejeUnprocessableError, "Kein Styr"),
        (300, None, PlejeRedirectError, "HTTP 300"),
        (399, {"fehler": "x"}, PlejeRedirectError, "HTTP 399"),
        (500, {"fehler": ""}, PlejeConnectionError, "HTTP 500"),
        (503, ["kaputt"], PlejeConnectionError, "HTTP 503"),
    ],
)
async def test_error_mapping(
    client: PlejeApiClient,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    body: Any,
    expected: type[PlejeApiError],
    message: str,
) -> None:
    """Test HTTP errors map to typed exceptions with the message of the server."""
    aioclient_mock.get(f"{API}/heute", status=status, json=body)
    with pytest.raises(expected) as err:
        await client.async_get_today()
    assert type(err.value) is expected
    assert err.value.message == message
    assert err.value.status == status


@pytest.mark.parametrize(
    "answer",
    [
        {"exc": aiohttp.ClientError("offline")},
        {"exc": TimeoutError()},
        {"text": "not-json"},
        {"json": ["not", "an", "object"]},
        {"json": {"heute": "2026-12-22"}},
        {"json": {"heute": "2026-12-22", "zahlen": None}},
    ],
)
async def test_unusable_answers(
    client: PlejeApiClient, aioclient_mock: AiohttpClientMocker, answer: dict[str, Any]
) -> None:
    """Test network errors and malformed answers all count as no connection."""
    aioclient_mock.get(f"{API}/heute", **answer)
    with pytest.raises(PlejeConnectionError) as err:
        await client.async_get_today()
    assert err.value.status is None
    assert API_KEY not in str(err.value)


async def test_error_page_without_json(
    client: PlejeApiClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test the HTML error page of a proxy."""
    aioclient_mock.get(f"{API}/heute", status=502, text="<h1>Bad Gateway</h1>")
    with pytest.raises(PlejeConnectionError, match="HTTP 502"):
        await client.async_get_today()


@pytest.mark.parametrize("app", ["styr", None])
async def test_other_app_at_the_address(
    client: PlejeApiClient, aioclient_mock: AiohttpClientMocker, app: str | None
) -> None:
    """Test a server that answers, but is not Pleje."""
    aioclient_mock.get(f"{API}/info", json={**INFO_PAYLOAD, "app": app})
    with pytest.raises(PlejeWrongAppError):
        await client.async_get_info()


async def test_optional_fields(client: PlejeApiClient, aioclient_mock: AiohttpClientMocker) -> None:
    """Test everything the contract allows to be null or empty."""
    mock_standard_endpoints(
        aioclient_mock,
        info={"app": "pleje", "version": "0.2.0", "instanz_id": "x", "haushalt_name": None},
        aufgaben={
            "heute": "2026-12-22",
            "aufgaben": [{"id": 1, "titel": "Prüfen", "stand": "unbekannt", "geraet": None}],
        },
    )
    info = await client.async_get_info()
    assert info.haushalt_name is None
    assert info.link is None
    assert info.funktionen.home_assistant is False

    task = (await client.async_get_tasks()).aufgaben[0]
    assert task.geraet_name is None
    assert task.material is None
    assert task.anleitung is None


class _FakeSession:
    """Session whose event stream consists of the given lines."""

    def __init__(self, lines: list[bytes]) -> None:
        self.status = 200
        self.content = self._stream(lines)

    async def _stream(self, lines: list[bytes]) -> AsyncIterator[bytes]:
        for line in lines:
            yield line

    def get(self, *_args: Any, **_kwargs: Any) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


async def test_sse_stream_parsing() -> None:
    """Test comments, unknown fields, split and broken data, and unfinished events."""
    session = _FakeSession(
        [
            b"retry: 3000\n",
            b": verbunden\n",
            b"\n",
            b"event: pflege\r\n",
            b"data: {}\r\n",
            b"\r\n",
            b"event:aufgabe_erledigt\n",
            b'data:{"erledigt_id": 7,\n',
            b'data: "titel": "L\xc3\xbcfter \xc3\xb6len"}\n',
            b"id: 3\n",
            b"\n",
            b"event: kaputt\n",
            b"data: not-json\n",
            b"\n",
            b"event: liste\n",
            b"data: [1]\n",
            b"\n",
            b"event: ohne_daten\n",
            b"\n",
            b"data: {}\n",
            b"\n",
            b": herzschlag\n",
            b"event: abgebrochen\n",
        ]
    )
    client = PlejeApiClient(BASE_URL, API_KEY, session)  # type: ignore[arg-type]
    connected: list[bool] = []
    events = [
        (event.event_type, event.data)
        async for event in client.async_stream_events(on_connected=lambda: connected.append(True))
    ]
    assert connected == [True]
    assert events == [
        ("pflege", {}),
        ("aufgabe_erledigt", {"erledigt_id": 7, "titel": "Lüfter ölen"}),
        ("kaputt", {}),
        ("liste", {}),
        ("message", {}),
    ]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"exc": aiohttp.ClientError("reset")}, PlejeConnectionError),
        ({"exc": TimeoutError()}, PlejeConnectionError),
        ({"status": 302}, PlejeRedirectError),
        ({"status": 401, "json": {"fehler": "Nein"}}, PlejeAuthError),
    ],
)
async def test_sse_stream_errors(
    client: PlejeApiClient,
    aioclient_mock: AiohttpClientMocker,
    answer: dict[str, Any],
    expected: type[PlejeApiError],
) -> None:
    """Test the event stream raises the same errors as requests."""
    aioclient_mock.get(f"{API}/ereignisse", **answer)
    with pytest.raises(expected):
        await anext(client.async_stream_events(on_connected=lambda: None))


@pytest.mark.parametrize(
    "call",
    [
        lambda client: client.async_connect_app("styr", url="http://styr", api_key="geheim"),
        lambda client: client.async_get_info(),
    ],
)
async def test_secrets_are_not_logged(
    client: PlejeApiClient,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    call: Callable[[PlejeApiClient], Coroutine[Any, Any, Any]],
) -> None:
    """Test neither errors nor the log contain a key."""
    aioclient_mock.request("post", f"{API}/verbund", exc=aiohttp.ClientError("offline"))
    aioclient_mock.get(f"{API}/info", exc=aiohttp.ClientError("offline"))
    with pytest.raises(PlejeConnectionError) as err:
        await call(client)
    for secret in (API_KEY, "geheim"):
        assert secret not in str(err.value)
        assert secret not in caplog.text


@pytest.mark.parametrize(
    ("reason", "expected"),
    [("Styr antwortet nicht.", "Styr antwortet nicht."), (" ", None), (None, None), ({}, None)],
)
async def test_why_the_other_app_does_not_know_pleje(
    client: PlejeApiClient, aioclient_mock: AiohttpClientMocker, reason: Any, expected: str | None
) -> None:
    """Test the reason is a sentence or nothing, older servers do not send one."""
    answer = {"app": "pleje", "gegenseitig": False, "grund": reason}
    aioclient_mock.post(f"{API}/verbund", json=answer)
    result = await client.async_connect_app("styr", url="http://styr", api_key="s")
    assert result == PlejeConnectResult(gegenseitig=False, grund=expected)


def test_material_of_an_older_server() -> None:
    """Test a server which does not say what a material is for."""
    item = PlejeMaterial.from_dict({"id": 1, "name": "Filterset", "bestand": 2})
    assert (item.einheit, item.geraet, item.erinnern_ab) == (None, None, None)
