"""Button platform for the Pleje integration."""

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SCOPE_READ
from .coordinator import PlejeConfigEntry, PlejePart
from .entity import PlejeEntity
from .errors import translated_errors

PARALLEL_UPDATES = 1

BATTERIES_TO_LIST_DESCRIPTION = ButtonEntityDescription(
    key="batteries_to_shopping_list",
    translation_key="batteries_to_shopping_list",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PlejeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Pleje button entity."""
    async_add_entities(
        [PlejeBatteriesToListButton(entry.runtime_data, BATTERIES_TO_LIST_DESCRIPTION)]
    )


class PlejeBatteriesToListButton(PlejeEntity, ButtonEntity):
    """Button to put missing batteries on the shopping list in Styr."""

    @property
    def available(self) -> bool:
        """Return whether Pleje is connected to Styr, which keeps the list."""
        info = self.coordinator.data.info
        return super().available and info.funktionen.styr and info.bereich != SCOPE_READ

    async def async_press(self) -> None:
        """Put missing batteries on the shopping list."""
        with translated_errors():
            await self.coordinator.client.async_add_batteries_to_shopping_list()
        await self.coordinator.async_refresh_parts(PlejePart.BATTERIES)
