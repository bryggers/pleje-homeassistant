"""Shared fixtures and mock payloads for Pleje tests."""

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.const import DOMAIN
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant

BASE_URL = "http://pleje.example.net:3000"
API_KEY = "pleje_0123456789abcdef0123456789abcdef"
INSTANCE_ID = "11111111-1111-4111-8111-111111111111"
STYR_URL = "http://styr.example.net:3000"
STYR_KEY = "styr_0123456789abcdef0123456789abcdef"
TODAY = "2026-12-22"

INFO_PAYLOAD: dict[str, Any] = {
    "app": "pleje",
    "version": "0.2.0",
    "instanz_id": INSTANCE_ID,
    "haushalt_name": "Musterhaus",
    "link": "https://pleje.example.net",
    "bereich": "haushalt",
    "funktionen": {
        "home_assistant": True,
        "styr": True,
        "web_push": True,
        "metriken": False,
        "oidc": False,
    },
}


def features(**changes: bool) -> dict[str, Any]:
    """Return the info payload with other features."""
    return {**INFO_PAYLOAD, "funktionen": {**INFO_PAYLOAD["funktionen"], **changes}}


def connections(info: dict[str, Any], **changes: str) -> dict[str, Any]:
    """Return the /verbund payload that belongs to an info payload."""
    states = {
        app: "verbunden" if info.get("funktionen", {}).get(app) else "aus"
        for app in ("home_assistant", "styr", "vink")
    } | changes
    return {app: {"stand": state, "url": None} for app, state in states.items()}


def task(task_id: int, title: str, status: str, **changes: Any) -> dict[str, Any]:
    """Return a task payload."""
    return {
        "id": task_id,
        "titel": title,
        "art": "intervall",
        "wichtig": False,
        "geraet": {"id": 6, "name": "Lüftung", "art": "luft"},
        "raum": "Hauswirtschaft",
        "stand": status,
        "faellig_am": None,
        "tage": None,
        "text": None,
        "rhythmus": None,
        "letzte": None,
        "verschoben": False,
        "notiz": None,
        "material": None,
        "anleitung": None,
        "auslassbar": True,
        "pfad": "/geraete/6",
        **changes,
    }


TASK_OVERDUE = task(
    9,
    "Filter tauschen",
    "ueberfaellig",
    wichtig=True,
    faellig_am="2026-12-16",
    tage=-6,
    text="seit 6 Tagen",
    rhythmus="halbjährlich",
    letzte="2026-06-16",
    notiz="Klasse F7",
    material={
        "id": 1,
        "name": "Filterset",
        "menge": 1,
        "bestand": None,
        "unterwegs": 0,
        "fehlt": 1,
    },
    anleitung={"schritte": ["Deckel öffnen"], "teilenummer": "F7-160", "url": None},
)
TASK_COUNTER = task(
    12,
    "Entkalken",
    "woche",
    art="zaehler",
    geraet={"id": 3, "name": "Kaffeemaschine", "art": "kueche"},
    raum="Küche",
    text="noch 34 Getränke",
    rhythmus="alle 200 Getränke",
)
TASK_WEEK = task(
    14,
    "Sieb reinigen",
    "woche",
    geraet={"id": 4, "name": "Geschirrspüler", "art": "kueche"},
    raum=None,
    faellig_am="2026-12-27",
    tage=5,
    text="in 5 Tagen",
    rhythmus="monatlich",
    verschoben=True,
)
TASK_SOON = task(
    21,
    "Filter tauschen",
    "bald",
    geraet={"id": 8, "name": "Dunstabzug", "art": "kueche"},
    raum="Küche",
    faellig_am="2027-01-10",
    tage=19,
    text="10. Januar",
    rhythmus="vierteljährlich",
)
TASK_LATER = task(
    30,
    "Dachrinne reinigen",
    "spaeter",
    geraet={"id": 9, "name": "Dach", "art": "haus"},
    raum=None,
    faellig_am="2027-11-01",
    tage=314,
    text="1. November 2027",
    rhythmus="jährlich",
    auslassbar=False,
)
TASKS_PAYLOAD: dict[str, Any] = {
    "heute": TODAY,
    "aufgaben": [TASK_OVERDUE, TASK_COUNTER, TASK_WEEK, TASK_SOON, TASK_LATER],
}

TODAY_PAYLOAD: dict[str, Any] = {
    "heute": TODAY,
    "zahlen": {
        "ueberfaellig": 1,
        "woche": 2,
        "bald": 1,
        "spaeter": 1,
        "unbekannt": 0,
        "jetzt": 3,
    },
    "wichtig_ueberfaellig": 1,
    "aufgaben": [TASK_OVERDUE, TASK_COUNTER, TASK_WEEK],
    "naechste": TASK_OVERDUE,
    "batterien": {"bekannt": True, "alle": 43, "leer": 1, "bald": 2, "still": 3},
    "material": {"bestellen": 1, "unterwegs": 1},
}

COMPLETIONS_PAYLOAD: dict[str, Any] = {
    "eintraege": [
        {
            "id": 7,
            "art": "erledigt",
            "aufgabe_id": 9,
            "am": "2026-12-21",
            "titel": "Lager ölen",
            "geraet": "Lüftung",
            "geraet_id": 6,
            "notiz": "Zwei Tropfen",
            "kosten": 38.9,
            "quelle": "hand",
            "wer": "Beispielperson",
        },
        {
            "id": 8,
            "art": "erledigt",
            "aufgabe_id": 21,
            "am": "2026-12-20",
            "titel": "Fett abwischen",
            "geraet": "Dunstabzug",
            "geraet_id": 8,
            "notiz": None,
            "kosten": None,
            "quelle": "uebersprungen",
            "wer": "Beispielperson",
        },
        {
            "id": 7,
            "art": "batterie",
            "aufgabe_id": None,
            "am": "2026-12-19",
            "titel": "Fenster Bad",
            "geraet": None,
            "geraet_id": None,
            "notiz": None,
            "kosten": None,
            "quelle": "ha",
            "wer": None,
        },
    ]
}

CALENDAR_PAYLOAD: dict[str, Any] = {
    "von": TODAY,
    "bis": "2027-03-22",
    "eintraege": [
        {
            "id": "7",
            "aufgabe_id": 9,
            "datum": "2026-12-21",
            "titel": "Lager ölen",
            "geraet": "Lüftung",
            "raum": "Hauswirtschaft",
            "art": "erledigt",
            "wichtig": False,
            "beschreibung": None,
        },
        {
            "id": "21-2027-01-10",
            "aufgabe_id": 21,
            "datum": "2027-01-10",
            "titel": "Filter tauschen",
            "geraet": "Dunstabzug",
            "raum": "Küche",
            "art": "faellig",
            "wichtig": False,
            "beschreibung": "vierteljährlich",
        },
        {
            "id": "9-2026-12-22",
            "aufgabe_id": 9,
            "datum": TODAY,
            "titel": "Filter tauschen",
            "geraet": "Lüftung",
            "raum": "Hauswirtschaft",
            "art": "faellig",
            "wichtig": True,
            "beschreibung": "halbjährlich",
        },
    ],
}


def battery(battery_id: str, name: str, **changes: Any) -> dict[str, Any]:
    """Return a battery payload."""
    return {
        "id": battery_id,
        "name": name,
        "stand": 80,
        "meldet": None,
        "zelltyp": "CR2032",
        "anzahl": 1,
        "gewechselt_am": None,
        "leer": False,
        "bald": False,
        "still": False,
        "still_seit_tagen": None,
        **changes,
    }


BATTERIES_PAYLOAD: dict[str, Any] = {
    "bekannt": True,
    "styr": True,
    "zahlen": {"alle": 43, "leer": 1, "bald": 2, "still": 3},
    "batterien": [
        battery("fenster-bad", "Fenster Bad", stand=0, leer=True),
        battery("fenster-kueche", "Fenster Küche", stand=7, bald=True),
        battery("taster-flur", "Taster Flur", stand=9.5, bald=True),
        battery("rauchmelder-1", "Rauchmelder", still=True, still_seit_tagen=12),
        battery(
            "rauchmelder-2", "Rauchmelder", stand=None, meldet="gut", still=True, still_seit_tagen=9
        ),
    ],
    "zettel": [{"typ": "CR2032", "menge": 3, "vorrat": 1, "fehlt": 2, "auf_der_liste": False}],
}

MATERIAL_PAYLOAD: dict[str, Any] = {
    "material": [
        {
            "id": 1,
            "name": "Filterset",
            "bestand": None,
            "einheit": None,
            "geraet": None,
            "erinnern_ab": None,
            "fehlt": 1,
            "unterwegs": [{"id": 4, "menge": 1, "bestellt_am": "2026-12-20"}],
            "aufgaben": [{"titel": "Filter tauschen", "geraet": "Lüftung"}],
            "teilenummer": "F7-160",
            "url": None,
        },
        {
            "id": 2,
            "name": "Entkalker",
            "bestand": 2.5,
            "einheit": "Tassen",
            "geraet": {"id": 8, "name": "Kaffeemaschine"},
            "erinnern_ab": 1,
            "fehlt": 0,
            "unterwegs": [
                {"id": 5, "menge": 1, "bestellt_am": "2026-12-18"},
                {"id": 6, "menge": 2, "bestellt_am": "2026-12-19"},
            ],
            "aufgaben": [{"titel": "Entkalken", "geraet": "Kaffeemaschine"}],
            "teilenummer": None,
            "url": "https://shop.example.net/entkalker",
        },
        {
            "id": 3,
            "name": "Silikonöl",
            "bestand": 1,
            "einheit": None,
            "geraet": None,
            "erinnern_ab": None,
            "fehlt": 0,
            "unterwegs": [],
            "aufgaben": [],
            "teilenummer": None,
            "url": None,
        },
    ]
}

COMPLETE_RESULT: dict[str, Any] = {
    "erledigt_id": 17,
    "titel": "Filter tauschen",
    "am": TODAY,
    "naechste": {
        "stand": "spaeter",
        "faellig_am": "2027-06-22",
        "tage": 182,
        "text": "22. Juni 2027",
    },
    "material": "1 × Filter abgezogen.",
}


@pytest.fixture(autouse=True)
async def berlin_time_zone(hass: HomeAssistant) -> None:
    """Use a time zone that differs from UTC, so mixing them up is noticed."""
    await hass.config.async_set_time_zone("Europe/Berlin")


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Create a standard Pleje MockConfigEntry."""
    return make_entry()


def make_entry(**changes: Any) -> MockConfigEntry:
    """Create a Pleje MockConfigEntry with changed arguments."""
    data = {CONF_URL: BASE_URL, CONF_API_KEY: API_KEY, **changes.pop("data", {})}
    return MockConfigEntry(
        **{
            "domain": DOMAIN,
            "title": "Pleje (Musterhaus)",
            "unique_id": INSTANCE_ID,
            "data": data,
            **changes,
        }
    )


@pytest.fixture
def disable_sse() -> Generator[None]:
    """Prevent background SSE task from starting during non-SSE tests."""
    with patch("custom_components.pleje.coordinator.PlejeCoordinator.async_start_sse"):
        yield


def mock_standard_endpoints(
    aioclient_mock: AiohttpClientMocker,
    *,
    base_url: str = BASE_URL,
    **payloads: Any,
) -> None:
    """Register standard Pleje GET endpoints on aioclient_mock."""
    defaults = {
        "info": INFO_PAYLOAD,
        "heute": TODAY_PAYLOAD,
        "aufgaben": TASKS_PAYLOAD,
        "geraete": {"geraete": []},
        "erledigt": COMPLETIONS_PAYLOAD,
        "kalender": CALENDAR_PAYLOAD,
        "batterien": BATTERIES_PAYLOAD,
        "material": MATERIAL_PAYLOAD,
        "verbund": connections(payloads.get("info", INFO_PAYLOAD)),
    }
    for path, payload in {**defaults, **payloads}.items():
        aioclient_mock.get(f"{base_url}/api/v1/{path}", json=payload)


async def setup_entry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
    **payloads: Any,
) -> None:
    """Set up an entry against mocked endpoints."""
    entry.add_to_hass(hass)
    mock_standard_endpoints(aioclient_mock, **payloads)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def requests(aioclient_mock: AiohttpClientMocker, method: str, path: str) -> list[Any]:
    """Return the JSON bodies of all requests to a path."""
    return [
        body
        for called_method, url, body, _headers in aioclient_mock.mock_calls
        if called_method == method and url.path == f"/api/v1{path}"
    ]
