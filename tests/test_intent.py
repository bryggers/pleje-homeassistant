"""Tests for Assist: sentences, answers, and intents."""

from typing import Any

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.pleje.const import INTENT_COMPLETE_TASK, INTENT_WHAT_IS_DUE
from custom_components.pleje.matching import by_speech
from custom_components.pleje.models import PlejeTask
from homeassistant.components.conversation import async_converse
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component

from .conftest import (
    BASE_URL,
    COMPLETE_RESULT,
    TASK_LATER,
    TASK_OVERDUE,
    TASK_SOON,
    TASKS_PAYLOAD,
    TODAY_PAYLOAD,
    features,
    make_entry,
    mock_standard_endpoints,
    requests,
    setup_entry,
    task,
)

API = f"{BASE_URL}/api/v1"

pytestmark = pytest.mark.usefixtures("disable_sse")

DUE_DE = (
    "Überfällig: Filter tauschen (Lüftung). "
    "Fällig: Entkalken (Kaffeemaschine) und Sieb reinigen (Geschirrspüler)."
)
DUE_EN = (
    "Overdue: Filter tauschen (Lüftung). "
    "Due: Entkalken (Kaffeemaschine) and Sieb reinigen (Geschirrspüler)."
)


@pytest.fixture(autouse=True)
async def conversation(hass: HomeAssistant) -> None:
    """Set up the built-in conversation agent."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})


async def say(hass: HomeAssistant, text: str, language: str = "de") -> str:
    """Say something to Assist and return what it answers."""
    result = await async_converse(hass, text, None, Context(), language=language)
    return str(result.response.speech["plain"]["speech"])


@pytest.mark.parametrize(
    ("text", "language", "answer"),
    [
        ("Was steht an der Pflege an?", "de", DUE_DE),
        ("Was steht im Haus an Pflege an?", "de", DUE_DE),
        ("Was ist in Pleje fällig?", "de", DUE_DE),
        ("Welche Wartung ist fällig?", "de", DUE_DE),
        ("Was muss im Haus gewartet werden?", "de", DUE_DE),
        ("What maintenance is due?", "en", DUE_EN),
        ("What's due in Pleje?", "en", DUE_EN),
        ("What needs servicing in the house?", "en", DUE_EN),
    ],
)
async def test_what_is_due(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    text: str,
    language: str,
    answer: str,
) -> None:
    """Test the question works in many words, and is answered in its language."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    assert await say(hass, text, language) == answer


@pytest.mark.parametrize(
    ("text", "language", "answer"),
    [
        ("Was steht heute an der Pflege an?", "de", "Heute fällig: Prüfung."),
        (
            "Welche Wartungen stehen diese Woche an?",
            "de",
            "Diese Woche fällig: Prüfung und Sieb reinigen (Geschirrspüler).",
        ),
        ("Welche Pflegeaufgaben sind überfällig?", "de", "Überfällig: Filter tauschen (Lüftung)."),
        ("What is due in Pleje today?", "en", "Due today: Prüfung."),
        (
            "What home maintenance is pending this week?",
            "en",
            "Due this week: Prüfung and Sieb reinigen (Geschirrspüler).",
        ),
        ("Which maintenance tasks are overdue?", "en", "Overdue: Filter tauschen (Lüftung)."),
    ],
)
async def test_due_period(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    text: str,
    language: str,
    answer: str,
) -> None:
    """Use Pleje's date and stop at Sunday, even if Monday is marked due soon."""
    today = task(40, "Prüfung", "woche", geraet=None, faellig_am=TODAY_PAYLOAD["heute"])
    monday = task(41, "Testlauf", "woche", geraet=None, faellig_am="2026-12-28")
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        aufgaben={
            **TASKS_PAYLOAD,
            "heute": "2026-12-23",
            "aufgaben": [today, *TASKS_PAYLOAD["aufgaben"], monday],
        },
    )
    assert await say(hass, text, language) == answer


async def test_nothing_is_due(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test the answer looks ahead if there is nothing to do."""
    quiet = {**TASKS_PAYLOAD, "aufgaben": [TASK_SOON, TASK_LATER]}
    await setup_entry(
        hass,
        aioclient_mock,
        mock_config_entry,
        aufgaben=quiet,
        heute={**TODAY_PAYLOAD, "naechste": TASK_SOON},
    )
    assert await say(hass, "Welche Wartung ist fällig?") == (
        "An der Pflege steht gerade nichts an. "
        "Als Nächstes kommt Filter tauschen (Dunstabzug), in 19 Tagen."
    )
    assert await say(hass, "What maintenance is due?", "en") == (
        "No maintenance is due right now. Next up is Filter tauschen (Dunstabzug), in 19 days."
    )

    aioclient_mock.clear_requests()
    mock_standard_endpoints(
        aioclient_mock, aufgaben=quiet, heute={**TODAY_PAYLOAD, "naechste": None}
    )
    await mock_config_entry.runtime_data.async_refresh()
    assert await say(hass, "Welche Wartung ist fällig?") == "An der Pflege steht gerade nichts an."
    assert (
        await say(hass, "Was steht diese Woche an der Pflege an?")
        == "Bis Sonntag ist keine Wartung fällig."
    )
    assert await say(hass, "What maintenance is due today?", "en") == "No maintenance is due today."


async def test_many_tasks_are_summed_up(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test nobody has to listen to a list of nine tasks."""
    many = [task(number, f"Aufgabe {number}", "woche", geraet=None) for number in range(1, 10)]
    await setup_entry(
        hass, aioclient_mock, mock_config_entry, aufgaben={**TASKS_PAYLOAD, "aufgaben": many}
    )
    assert await say(hass, "Welche Wartung ist fällig?") == (
        "Fällig: Aufgabe 1, Aufgabe 2, Aufgabe 3, Aufgabe 4, Aufgabe 5 und 4 weitere."
    )


@pytest.mark.parametrize(
    ("text", "language", "task_id", "answer"),
    [
        (
            "Hake Entkalken in Pleje ab",
            "de",
            12,
            "Erledigt: Entkalken (Kaffeemaschine). Nächstes Mal: 22. Juni 2027.",
        ),
        (
            "Bitte hake in Pleje den Filter der Lüftung ab.",
            "de",
            9,
            "Erledigt: Filter tauschen (Lüftung). Nächstes Mal: 22. Juni 2027.",
        ),
        (
            "Markiere Filter tauschen Dunstabzug in Pleje als erledigt",
            "de",
            21,
            "Erledigt: Filter tauschen (Dunstabzug). Nächstes Mal: 22. Juni 2027.",
        ),
        (
            "Setze Entkalken in Pleje auf erledigt",
            "de",
            12,
            "Erledigt: Entkalken (Kaffeemaschine). Nächstes Mal: 22. Juni 2027.",
        ),
        (
            "Check off Entkalken in Pleje",
            "en",
            12,
            "Done: Entkalken (Kaffeemaschine). Next time: June 22, 2027.",
        ),
        (
            "Tick Filter tauschen for the Lüftung off in Pleje",
            "en",
            9,
            "Done: Filter tauschen (Lüftung). Next time: June 22, 2027.",
        ),
        (
            "Mark Entkalken as done in Pleje",
            "en",
            12,
            "Done: Entkalken (Kaffeemaschine). Next time: June 22, 2027.",
        ),
        (
            "Please complete Entkalken in Pleje",
            "en",
            12,
            "Done: Entkalken (Kaffeemaschine). Next time: June 22, 2027.",
        ),
    ],
)
async def test_complete_task(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    text: str,
    language: str,
    task_id: int,
    answer: str,
) -> None:
    """Test a task is completed if it is clear which one is meant."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/{task_id}/erledigen", json=COMPLETE_RESULT)
    assert await say(hass, text, language) == answer
    assert requests(aioclient_mock, "POST", f"/aufgaben/{task_id}/erledigen") == [{}]
    # The list is up to date for the next question
    assert len(requests(aioclient_mock, "GET", "/aufgaben")) == 2


@pytest.mark.parametrize(
    ("text", "language", "answer"),
    [
        (
            "Hake Filter tauschen in Pleje ab",
            "de",
            "Welche Aufgabe meinst du: "
            "Filter tauschen (Lüftung) oder Filter tauschen (Dunstabzug)?",
        ),
        (
            "Check off the filter in Pleje",
            "en",
            "Which task do you mean: Filter tauschen (Lüftung) or Filter tauschen (Dunstabzug)?",
        ),
        (
            "Hake Rasen mähen in Pleje ab",
            "de",
            "Ich finde in Pleje keine Aufgabe „Rasen mähen“.",
        ),
        ("Hake die Aufgabe in Pleje ab", "de", "Ich finde in Pleje keine Aufgabe „die Aufgabe“."),
    ],
)
async def test_nothing_is_guessed(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    text: str,
    language: str,
    answer: str,
) -> None:
    """Test Assist asks back instead of completing something at random."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    assert await say(hass, text, language) == answer
    assert {call[0] for call in aioclient_mock.mock_calls} == {"GET"}


@pytest.mark.parametrize(
    ("answer", "german", "english"),
    [
        (
            {"status": 403, "json": {"fehler": "x"}},
            "Der Schlüssel für Pleje erlaubt das nicht.",
            "The key for Pleje does not allow that.",
        ),
        (
            {"exc": aiohttp.ClientError("down")},
            "Pleje antwortet gerade nicht.",
            "Pleje does not answer right now.",
        ),
        (
            {"status": 409, "json": {"fehler": "Heute schon erledigt."}},
            "Pleje lehnt das ab: Heute schon erledigt.",
            "Pleje refused: Heute schon erledigt.",
        ),
    ],
)
async def test_errors_are_spoken(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    answer: dict[str, Any],
    german: str,
    english: str,
) -> None:
    """Test nobody believes a task was completed when it was not."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/12/erledigen", **answer)
    assert await say(hass, "Hake Entkalken in Pleje ab") == german
    assert await say(hass, "Check off Entkalken in Pleje", "en") == english


@pytest.mark.parametrize(
    ("next_due", "german", "english"),
    [
        (None, "", ""),
        (
            {"stand": "spaeter", "faellig_am": None, "tage": None, "text": "noch 200 Getränke"},
            " Nächstes Mal: noch 200 Getränke.",
            "",
        ),
    ],
)
async def test_no_date_for_the_next_time(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
    next_due: dict[str, Any] | None,
    german: str,
    english: str,
) -> None:
    """Test tasks that depend on a counter instead of a date."""
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(
        f"{API}/aufgaben/12/erledigen", json={**COMPLETE_RESULT, "naechste": next_due}
    )
    assert await say(hass, "Hake Entkalken in Pleje ab") == (
        f"Erledigt: Entkalken (Kaffeemaschine).{german}"
    )
    assert await say(hass, "Check off Entkalken in Pleje", "en") == (
        f"Done: Entkalken (Kaffeemaschine).{english}"
    )


async def test_intents(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Test custom sentences and other agents can use the same intents."""

    async def _handle(
        intent_type: str, slots: dict[str, Any] | None = None, language: str = "de"
    ) -> tuple[str, intent.IntentResponseType, intent.IntentResponseErrorCode | None]:
        response = await intent.async_handle(hass, "test", intent_type, slots, language=language)
        speech = response.speech["plain"]["speech"]
        return speech, response.response_type, response.error_code

    async def _complete(name: str) -> tuple[Any, ...]:
        return await _handle(INTENT_COMPLETE_TASK, {"task": {"value": name}})

    # Pleje has to be known to Home Assistant for the intents to exist
    await setup_entry(hass, aioclient_mock, mock_config_entry)
    aioclient_mock.post(f"{API}/aufgaben/12/erledigen", json=COMPLETE_RESULT)
    query, done, error = (
        intent.IntentResponseType.QUERY_ANSWER,
        intent.IntentResponseType.ACTION_DONE,
        intent.IntentResponseType.ERROR,
    )
    codes = intent.IntentResponseErrorCode
    assert await _handle(INTENT_WHAT_IS_DUE) == (DUE_DE, query, None)
    assert await _handle(INTENT_WHAT_IS_DUE, language="en") == (DUE_EN, query, None)
    assert await _handle(INTENT_WHAT_IS_DUE, {"period": {"value": "overdue"}}) == (
        "Überfällig: Filter tauschen (Lüftung).",
        query,
        None,
    )
    assert (await _complete("Entkalken"))[1:] == (done, None)
    assert (await _complete("Filter"))[1:] == (done, None)
    assert (await _complete("Rasen mähen"))[1:] == (error, codes.NO_VALID_TARGETS)
    with pytest.raises(intent.InvalidSlotInfo):
        await _complete(" ")

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert await _handle(INTENT_WHAT_IS_DUE) == ("Pleje ist gerade nicht verbunden.", query, None)
    assert await _handle(INTENT_WHAT_IS_DUE, language="en") == (
        "Pleje is not connected right now.",
        query,
        None,
    )
    assert (await _complete("Entkalken"))[1:] == (error, codes.FAILED_TO_HANDLE)


async def test_sentences_disappear_with_the_last_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test sentences are registered once, and only while Pleje is set up."""
    first = make_entry()
    second = make_entry(unique_id="other")
    first.add_to_hass(hass)
    await setup_entry(hass, aioclient_mock, second)
    question = "Was ist in Pleje fällig?"
    assert first.state is second.state
    assert await hass.config_entries.async_unload(first.entry_id)
    assert await say(hass, question) == DUE_DE
    assert await hass.config_entries.async_unload(second.entry_id)
    assert "Überfällig" not in await say(hass, question)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    assert await say(hass, question) == DUE_DE


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        # The exact title wins over other tasks that contain the same words
        ("Filter tauschen", [1, 2]),
        ("filter tauschen!", [1, 2]),
        ("Filter tauschen und reinigen", [3]),
        ("Filter der Lüftung", [1, 3]),
        ("Filter tauschen bei der Lüftung", [1, 3]),
        ("Filter in der Küche", [2]),
        ("Küche", [2]),
        ("Lüfter", []),
        ("die", []),
        ("", []),
    ],
)
def test_matching(spoken: str, expected: list[int]) -> None:
    """Test which tasks someone may have meant."""
    device = {"id": 6, "name": "Lüftung", "art": "luft"}
    hood = {"id": 8, "name": "Dunstabzug", "art": "kueche"}
    tasks = [
        PlejeTask.from_dict(payload)
        for payload in (
            {**TASK_OVERDUE, "id": 1, "geraet": device, "raum": None},
            {**TASK_OVERDUE, "id": 2, "geraet": hood, "raum": "Küche"},
            {
                **TASK_OVERDUE,
                "id": 3,
                "titel": "Filter tauschen und reinigen",
                "geraet": device,
                "raum": None,
            },
        )
    ]
    assert [item.id for item in by_speech(tasks, spoken)] == expected


async def test_read_only_assist_does_not_attempt_a_write(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock_config_entry: MockConfigEntry
) -> None:
    """Assist explains how to enable changes without submitting a completion."""
    await setup_entry(
        hass, aioclient_mock, mock_config_entry, info={**features(), "bereich": "lesen"}
    )
    assert "Änderungen in Pleje" in await say(hass, "Hake Entkalken in Pleje ab")
    assert "read-only" in await say(hass, "Check off Entkalken in Pleje", "en")
    assert {call[0] for call in aioclient_mock.mock_calls} == {"GET"}
