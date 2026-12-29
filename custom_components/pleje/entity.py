"""Device and base entity class for the Pleje integration."""

from homeassistant.const import CONF_URL
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SLUG, DOMAIN, MANUFACTURER
from .coordinator import PlejeConfigEntry, PlejeCoordinator
from .helpers import is_loopback, normalize_url
from .models import PlejeInfo


def instance_name(info: PlejeInfo) -> str:
    """Return a human-friendly name for a Pleje instance."""
    if info.haushalt_name:
        return f"Pleje ({info.haushalt_name})"
    return "Pleje"


def configuration_url(entry: PlejeConfigEntry, info: PlejeInfo) -> str:
    """Return the address that opens Pleje in a browser."""
    # Without its public address, Pleje names localhost
    if (link := normalize_url(info.link or "")) and not is_loopback(link):
        return link
    if slug := entry.data.get(CONF_SLUG):
        return f"homeassistant://app/{slug}"
    return str(entry.data[CONF_URL])


def device_info(entry: PlejeConfigEntry, info: PlejeInfo) -> DeviceInfo:
    """Return the service device that represents a Pleje instance."""
    return DeviceInfo(
        identifiers={(DOMAIN, info.instanz_id)},
        name=instance_name(info),
        manufacturer=MANUFACTURER,
        model="Pleje",
        sw_version=info.version,
        configuration_url=configuration_url(entry, info),
        entry_type=DeviceEntryType.SERVICE,
    )


class PlejeEntity(CoordinatorEntity[PlejeCoordinator]):
    """Base entity representing a feature of a Pleje instance."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PlejeCoordinator, description: EntityDescription) -> None:
        """Initialize the Pleje entity."""
        super().__init__(coordinator)
        self.entity_description = description
        info = coordinator.data.info
        self._attr_unique_id = f"{info.instanz_id}_{description.key}"
        self._attr_device_info = device_info(coordinator.config_entry, info)
