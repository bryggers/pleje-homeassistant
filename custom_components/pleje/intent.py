"""Assist intent handlers and built-in sentences for Pleje."""

from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING, Final

import probatio as vol

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import intent

from .api import PlejeApiError, PlejeAuthError, PlejeConnectionError
from .const import (
    DOMAIN,
    INTENT_COMPLETE_TASK,
    INTENT_WHAT_IS_DUE,
    STATUS_OVERDUE,
    STATUS_WEEK,
)
from .coordinator import PlejeConfigEntry, PlejeCoordinator, PlejePart
from .helpers import task_label
from .matching import by_speech
from .models import PlejeCompleteResult, PlejeTask

if TYPE_CHECKING:
    from hassil.recognize import RecognizeResult

    from homeassistant.components.conversation import ConversationInput

SLOT_TASK: Final = "task"
MAX_SPOKEN_TASKS: Final = 5

SENTENCES_WHAT_IS_DUE: list[str] = [
    # German
    "was steht [gerade|heute|diese woche|im haus] (an der|in der|bei der) pflege an",
    "was steht [gerade|heute|diese woche] im haus an pflege an",
    "was (ist|steht) [gerade|heute|diese woche] in pleje (fällig|an)",
    "welche (wartung|wartungen|pflege|wartungsaufgaben|pflegeaufgaben) "
    "(ist|sind|steht|stehen) [gerade|heute|diese woche] (fällig|überfällig|an)",
    "was muss [gerade|heute|diese woche] [im haus] (gewartet|gepflegt) werden",
    # English
    "what [home|house|household] maintenance is (due|overdue|pending) [today|this week]",
    "(what|which) maintenance tasks are (due|overdue|pending) [today|this week]",
    "what('s| is) (due|overdue|pending) in pleje [today|this week]",
    "what needs (maintenance|servicing) [at home|in the house] [today|this week]",
]

SENTENCES_COMPLETE_TASK: list[str] = [
    # German
    "[bitte] (hake|hak) {task} in pleje ab",
    "[bitte] (hake|hak) in pleje {task} ab",
    "[bitte] (markiere|markier) {task} in pleje als erledigt",
    "[bitte] setz[e] {task} in pleje auf erledigt",
    # English
    "[please] (check|tick|mark) off {task} in pleje",
    "[please] (check|tick|mark) {task} off in pleje",
    "[please] (mark|set) {task} (as|to) (done|complete|completed|finished) in pleje",
    "[please] complete {task} in pleje",
]

_PHRASES_DE: dict[str, str] = {
    "not_connected": "Pleje ist gerade nicht verbunden.",
    "nothing_due": "An der Pflege steht gerade nichts an.",
    "next": " Als Nächstes kommt {task}, in {days} Tagen.",
    "overdue": "Überfällig: {tasks}.",
    "due": "Fällig: {tasks}.",
    "and": " und ",
    "or": " oder ",
    "more": "{count} weitere",
    "done": "Erledigt: {task}.",
    "next_time": " Nächstes Mal: {when}.",
    "not_found": "Ich finde in Pleje keine Aufgabe „{name}“.",
    "which": "Welche Aufgabe meinst du: {tasks}?",
    "no_access": "Der Schlüssel für Pleje erlaubt das nicht.",
    "no_answer": "Pleje antwortet gerade nicht.",
    "refused": "Pleje lehnt das ab: {reason}",
}
_PHRASES_EN: dict[str, str] = {
    "not_connected": "Pleje is not connected right now.",
    "nothing_due": "No maintenance is due right now.",
    "next": " Next up is {task}, in {days} days.",
    "overdue": "Overdue: {tasks}.",
    "due": "Due: {tasks}.",
    "and": " and ",
    "or": " or ",
    "more": "{count} more",
    "done": "Done: {task}.",
    "next_time": " Next time: {when}.",
    "not_found": "I can't find a task called “{name}” in Pleje.",
    "which": "Which task do you mean: {tasks}?",
    "no_access": "The key for Pleje does not allow that.",
    "no_answer": "Pleje does not answer right now.",
    "refused": "Pleje refused: {reason}",
}


def _is_german(language: str) -> bool:
    return language.lower().startswith("de")


def _phrases(language: str) -> dict[str, str]:
    """Return the answers in German or, for every other language, in English."""
    return _PHRASES_DE if _is_german(language) else _PHRASES_EN


def _spoken_list(tasks: Sequence[PlejeTask], phrases: dict[str, str], conjunction: str) -> str:
    """Return task titles as a list that sounds natural, limited to a few."""
    names = [task_label(task.titel, task.geraet_name) for task in tasks[:MAX_SPOKEN_TASKS]]
    if more := len(tasks) - len(names):
        names.append(phrases["more"].format(count=more))
        conjunction = phrases["and"]
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])}{conjunction}{names[-1]}"


def _coordinators(hass: HomeAssistant) -> list[PlejeCoordinator]:
    """Return the coordinators of all Pleje instances that are set up."""
    entries: list[PlejeConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    return [entry.runtime_data for entry in entries]


@callback
def async_say_what_is_due(hass: HomeAssistant, language: str) -> str:
    """Answer which maintenance tasks are due."""
    phrases = _phrases(language)
    coordinators = _coordinators(hass)
    if not coordinators:
        return phrases["not_connected"]

    tasks = [task for item in coordinators for task in item.data.tasks.aufgaben]
    sentences = []
    for status, phrase in ((STATUS_OVERDUE, "overdue"), (STATUS_WEEK, "due")):
        if matches := [task for task in tasks if task.stand == status]:
            spoken = _spoken_list(matches, phrases, phrases["and"])
            sentences.append(phrases[phrase].format(tasks=spoken))
    if sentences:
        return " ".join(sentences)

    answer = phrases["nothing_due"]
    upcoming = [
        (task.tage, task_label(task.titel, task.geraet_name))
        for item in coordinators
        if (task := item.data.today.naechste) is not None and task.tage
    ]
    if upcoming:
        days, label = min(upcoming)
        answer += phrases["next"].format(task=label, days=days)
    return answer


def _next_time(result: PlejeCompleteResult, language: str) -> str | None:
    """Return when a task is due again, Pleje itself only says it in German."""
    if result.naechste is None:
        return None
    if _is_german(language):
        return result.naechste.text
    if result.naechste.faellig_am is None:
        return None
    day = date.fromisoformat(result.naechste.faellig_am)
    return f"{day:%B} {day.day}, {day.year}"


async def async_complete_by_speech(
    hass: HomeAssistant, spoken: str, language: str
) -> tuple[str, intent.IntentResponseErrorCode | None]:
    """Complete the task someone named, or ask which one if it is not clear."""
    phrases = _phrases(language)
    coordinators = _coordinators(hass)
    if not coordinators:
        return phrases["not_connected"], intent.IntentResponseErrorCode.FAILED_TO_HANDLE

    matches = [
        (item, task)
        for item in coordinators
        for task in by_speech(item.data.tasks.aufgaben, spoken)
    ]
    if not matches:
        return (
            phrases["not_found"].format(name=spoken),
            intent.IntentResponseErrorCode.NO_VALID_TARGETS,
        )
    if len(matches) > 1:
        # Assist keeps listening after an answer that ends with a question mark
        tasks = _spoken_list([task for _, task in matches], phrases, phrases["or"])
        return phrases["which"].format(tasks=tasks), None

    coordinator, task = matches[0]
    try:
        result = await coordinator.client.async_complete_task(task.id)
    except PlejeApiError as err:
        if isinstance(err, PlejeAuthError):
            answer = phrases["no_access"]
        elif isinstance(err, PlejeConnectionError):
            answer = phrases["no_answer"]
        else:
            answer = phrases["refused"].format(reason=err.message)
        return answer, intent.IntentResponseErrorCode.FAILED_TO_HANDLE
    await coordinator.async_refresh_parts(PlejePart.TASKS, PlejePart.MATERIAL)

    answer = phrases["done"].format(task=task_label(task.titel, task.geraet_name))
    if when := _next_time(result, language):
        answer += phrases["next_time"].format(when=when)
    return answer, None


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Register Pleje Assist intent handlers."""
    intent.async_register(hass, PlejeWhatIsDueIntentHandler())
    intent.async_register(hass, PlejeCompleteTaskIntentHandler())


class PlejeWhatIsDueIntentHandler(intent.IntentHandler):
    """Handle 'Which maintenance is due?'."""

    intent_type = INTENT_WHAT_IS_DUE
    description = "Answers which maintenance tasks in the house are due in Pleje"

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Return the due tasks."""
        response = intent_obj.create_response()
        response.response_type = intent.IntentResponseType.QUERY_ANSWER
        response.async_set_speech(async_say_what_is_due(intent_obj.hass, intent_obj.language))
        return response


class PlejeCompleteTaskIntentHandler(intent.IntentHandler):
    """Handle 'Check off a task in Pleje'."""

    intent_type = INTENT_COMPLETE_TASK
    description = "Completes a maintenance task in Pleje by its title, device, or both"

    @property
    def slot_schema(self) -> dict[vol.Marker, object]:
        """Return the slots this intent needs."""
        return {
            vol.Required(
                SLOT_TASK, description="Title of the task, with the device if needed"
            ): intent.non_empty_string
        }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Complete the task or ask back."""
        slots = self.async_validate_slots(intent_obj.slots)
        speech, error = await async_complete_by_speech(
            intent_obj.hass, slots[SLOT_TASK]["value"], intent_obj.language
        )
        response = intent_obj.create_response()
        if error is not None:
            response.async_set_error(error, speech)
        else:
            response.async_set_speech(speech)
        return response


@callback
def async_register_assist_sentences(hass: HomeAssistant) -> CALLBACK_TYPE | None:
    """Teach the built-in conversation agent the German and English sentences."""
    if "conversation" not in hass.config.components:
        return None
    from homeassistant.components.conversation import (  # noqa: PLC0415
        get_agent_manager,
    )

    async def _handle_what_is_due(user_input: ConversationInput, _result: RecognizeResult) -> str:
        return async_say_what_is_due(hass, user_input.language)

    async def _handle_complete_task(user_input: ConversationInput, result: RecognizeResult) -> str:
        spoken = str(result.entities[SLOT_TASK].value).strip()
        speech, _ = await async_complete_by_speech(hass, spoken, user_input.language)
        return speech

    manager = get_agent_manager(hass)
    unregister = [
        manager.register_trigger(SENTENCES_WHAT_IS_DUE, _handle_what_is_due),
        manager.register_trigger(SENTENCES_COMPLETE_TASK, _handle_complete_task),
    ]

    @callback
    def _unregister() -> None:
        for unsubscribe in unregister:
            unsubscribe()

    return _unregister
