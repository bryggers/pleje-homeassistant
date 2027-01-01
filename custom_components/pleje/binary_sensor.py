"""Binary sensor platform for the Pleje integration."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PlejeConfigEntry, PlejeCoordinator
from .entity import PlejeEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PlejeBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe a Pleje binary sensor entity."""

    is_on_fn: Callable[[PlejeCoordinator], bool | None]


BINARY_SENSOR_DESCRIPTIONS: tuple[PlejeBinarySensorEntityDescription, ...] = (
    PlejeBinarySensorEntityDescription(
        key="overdue",
        translation_key="overdue",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda coordinator: coordinator.data.today.zahlen.ueberfaellig > 0,
    ),
    PlejeBinarySensorEntityDescription(
        key="important_overdue",
        translation_key="important_overdue",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda coordinator: coordinator.data.today.wichtig_ueberfaellig > 0,
    ),
    PlejeBinarySensorEntityDescription(
        key="sse_connected",
        translation_key="sse_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_on_fn=lambda coordinator: coordinator.sse_connected,
    ),
    PlejeBinarySensorEntityDescription(
        key="pleje_ha_connected",
        translation_key="pleje_ha_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda coordinator: coordinator.data.today.ha_verbunden,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Pleje binary sensor entities."""
    async_add_entities(
        PlejeBinarySensorEntity(entry.runtime_data, description)
        for description in BINARY_SENSOR_DESCRIPTIONS
    )


class PlejeBinarySensorEntity(PlejeEntity, BinarySensorEntity):
    """Binary sensor entity for Pleje."""

    entity_description: PlejeBinarySensorEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return whether the binary sensor is active."""
        return self.entity_description.is_on_fn(self.coordinator)
