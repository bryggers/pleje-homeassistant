"""The Pleje integration for Home Assistant."""

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.hass_dict import HassKey

from .api import PlejeApiClient
from .connect import async_disconnect_home_assistant, async_restrict_pleje_user
from .const import DOMAIN, PLATFORMS
from .coordinator import PlejeConfigEntry, PlejeCoordinator
from .entity import device_info
from .intent import async_register_assist_sentences
from .repairs import clear_entry_issues
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_KEY_ASSIST_UNSUB: HassKey[CALLBACK_TYPE] = HassKey(f"{DOMAIN}_assist_unsub")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Pleje component and register domain actions."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: PlejeConfigEntry) -> bool:
    """Set up Pleje from a config entry."""
    await async_restrict_pleje_user(hass, entry)
    client = PlejeApiClient(
        entry.data[CONF_URL], entry.data[CONF_API_KEY], async_get_clientsession(hass)
    )
    coordinator = PlejeCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    @callback
    def _update_device() -> None:
        """Keep version and address of the device up to date."""
        dr.async_get(hass).async_get_or_create_from_info(
            config_entry_id=entry.entry_id,
            device_info=device_info(entry, coordinator.data.info),
        )

    _update_device()
    entry.async_on_unload(coordinator.async_add_listener(_update_device))

    if _KEY_ASSIST_UNSUB not in hass.data and (
        unsubscribe := async_register_assist_sentences(hass)
    ):
        hass.data[_KEY_ASSIST_UNSUB] = unsubscribe

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The key works, so nobody has to enter another one after an earlier attempt failed
    for flow in list(entry.async_get_active_flows(hass, {SOURCE_REAUTH})):
        hass.config_entries.flow.async_abort(flow["flow_id"])
    # Last, so that no event arrives before the event entities listen
    coordinator.async_start_sse()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PlejeConfigEntry) -> bool:
    """Unload a Pleje config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    others = [
        other
        for other in hass.config_entries.async_loaded_entries(DOMAIN)
        if other.entry_id != entry.entry_id
    ]
    if unload_ok and not others and (unsubscribe := hass.data.pop(_KEY_ASSIST_UNSUB, None)):
        unsubscribe()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: PlejeConfigEntry) -> None:
    """Clean up what the integration has set up outside of the config entry."""
    clear_entry_issues(hass, entry.entry_id)
    await async_disconnect_home_assistant(hass, entry)
