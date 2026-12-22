"""Diagnostics support for the Pleje integration."""

from collections import Counter
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant

from .const import CONF_HA_USER_ID
from .coordinator import PlejeConfigEntry

TO_REDACT: frozenset[str] = frozenset({CONF_API_KEY, CONF_HA_USER_ID, "haushalt_name"})


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics, with numbers instead of names."""
    coordinator = entry.runtime_data
    data = coordinator.data
    diagnostics: dict[str, Any] = {
        "entry": {
            "entry_id": entry.entry_id,
            "source": entry.source,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "instance": {
            "version": data.info.version,
            "instanz_id": data.info.instanz_id,
            "haushalt_name": data.info.haushalt_name,
            "link": data.info.link,
            "funktionen": data.info.funktionen.to_dict(),
        },
        "coordinator": {
            "sse_connected": coordinator.sse_connected,
            "consecutive_failures": coordinator.consecutive_failures,
            "last_update_success": coordinator.last_update_success,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval is not None
                else None
            ),
        },
        "summary": {
            "tasks_by_status": Counter(task.stand for task in data.tasks.aufgaben),
            "completed_lately_count": len(data.completions),
            "calendar_entries_count": len(data.calendar),
            "batteries_known": data.batteries.bekannt,
            "batteries": data.batteries.zahlen.to_dict(),
            "battery_types_missing_count": sum(1 for n in data.batteries.zettel if n.fehlt > 0),
            "material_count": len(data.material),
            "material_missing_count": sum(1 for item in data.material if item.fehlt > 0),
        },
    }
    return async_redact_data(diagnostics, TO_REDACT)
