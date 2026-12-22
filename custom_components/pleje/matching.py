"""Find tasks, batteries, and material by name."""

from collections.abc import Callable, Iterable, Sequence
import re

from .models import PlejeTask

_NOT_A_WORD = re.compile(r"[^\w]+")

# Words that connect task and device when speaking, like "the filter of the boiler"
_FILLER_WORDS: frozenset[str] = frozenset(
    {
        # German
        *("der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einer"),
        *("am", "an", "auf", "bei", "beim", "für", "im", "in", "vom", "von", "zu", "zum", "zur"),
        *("aufgabe", "mein", "meine", "meinen", "unser", "unsere", "unseren"),
        # English
        *("a", "at", "for", "from", "of", "on", "the", "to", "my", "our", "task"),
    }
)


def _normalize(text: str) -> str:
    """Return text in lower case with single spaces and without punctuation."""
    return _NOT_A_WORD.sub(" ", text.casefold()).strip()


def by_name[T](items: Iterable[T], name: str, get_name: Callable[[T], str]) -> list[T]:
    """Return the items with exactly this name, ignoring case and punctuation."""
    wanted = _normalize(name)
    return [item for item in items if _normalize(get_name(item)) == wanted]


def by_title(tasks: Iterable[PlejeTask], title: str, device: str | None = None) -> list[PlejeTask]:
    """Return the tasks with exactly this title, and this device if given."""
    matches = by_name(tasks, title, lambda task: task.titel)
    if device:
        matches = by_name(matches, device, lambda task: task.geraet_name or "")
    return matches


def by_speech(tasks: Sequence[PlejeTask], spoken: str) -> list[PlejeTask]:
    """Return the tasks someone may have meant.

    That is every task with this title, or else every task whose title, device,
    and room contain all the words that were said.
    """
    if matches := by_title(tasks, spoken):
        return matches
    words = set(_normalize(spoken).split()) - _FILLER_WORDS
    if not words:
        return []
    return [
        task
        for task in tasks
        if words
        <= set(_normalize(f"{task.titel} {task.geraet_name or ''} {task.raum or ''}").split())
    ]
