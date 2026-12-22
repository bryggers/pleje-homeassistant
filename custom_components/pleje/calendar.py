"""Calendar platform: when tasks are due and when they were done."""

from datetime import date, datetime, time, timedelta

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityDescription,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import KIND_DUE, MAX_CALENDAR_QUERY_DAYS
from .coordinator import PlejeConfigEntry
from .entity import PlejeEntity
from .errors import translated_errors
from .helpers import task_label
from .models import PlejeCalendarEntry

PARALLEL_UPDATES = 0

CALENDAR_DESCRIPTION = CalendarEntityDescription(key="maintenance", translation_key="maintenance")


def _to_event(entry: PlejeCalendarEntry) -> CalendarEvent:
    """Convert a Pleje calendar entry to an all-day event."""
    day = date.fromisoformat(entry.datum)
    label = task_label(entry.titel, entry.geraet)
    return CalendarEvent(
        uid=entry.id,
        summary=label if entry.art == KIND_DUE else f"✓ {label}",
        start=day,
        end=day + timedelta(days=1),
        location=entry.raum,
        description=entry.beschreibung,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Pleje maintenance calendar."""
    async_add_entities([PlejeCalendarEntity(entry.runtime_data, CALENDAR_DESCRIPTION)])


class PlejeCalendarEntity(PlejeEntity, CalendarEntity):
    """Read-only calendar with due dates and completed tasks."""

    @property
    def event(self) -> CalendarEvent | None:
        """Return what is due today, or the next due date."""
        today = dt_util.now().date().isoformat()
        upcoming = [
            entry
            for entry in self.coordinator.data.calendar
            if entry.art == KIND_DUE and entry.datum >= today
        ]
        if not upcoming:
            return None
        return _to_event(min(upcoming, key=lambda entry: entry.datum))

    async def async_get_events(
        self,
        hass: HomeAssistant,
        start_date: datetime,
        end_date: datetime,
    ) -> list[CalendarEvent]:
        """Return all entries in a range, in portions Pleje accepts."""
        cursor = dt_util.as_local(start_date).date()
        local_end = dt_util.as_local(end_date)
        # The end is exclusive, so a range that ends at midnight excludes that day
        last_day = local_end.date()
        if local_end.time() == time.min:
            last_day -= timedelta(days=1)

        entries: list[PlejeCalendarEntry] = []
        with translated_errors():
            while cursor <= last_day:
                portion_end = min(cursor + timedelta(days=MAX_CALENDAR_QUERY_DAYS - 1), last_day)
                entries += await self.coordinator.client.async_get_calendar(
                    cursor.isoformat(), portion_end.isoformat()
                )
                cursor = portion_end + timedelta(days=1)
        return [_to_event(entry) for entry in entries]
