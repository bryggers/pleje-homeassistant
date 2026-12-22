"""Connect Pleje with Home Assistant itself and with Styr.

Pleje reads meter values, batteries, and the weather from Home Assistant. It
gets a user of its own for that, without administrator rights, so the access can
be revoked at any time and never grants more than reading and using entities.
"""

import logging
from typing import Any

import probatio as vol

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import (
    NoURLAvailableError,
    get_supervisor_network_url,
    get_url,
)
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    PlejeApiClient,
    PlejeApiError,
    PlejeAuthError,
    PlejeConflictError,
    PlejeConnectionError,
    PlejeScopeError,
    PlejeUnprocessableError,
)
from .const import (
    APP_HOME_ASSISTANT,
    APP_STYR,
    CONF_CONNECT_HOME_ASSISTANT,
    CONF_CONNECT_STYR,
    CONF_HA_USER_ID,
    CONF_HOME_ASSISTANT_URL,
    CONF_STYR_ENTRY,
    CONNECTION_BROKEN,
    CONNECTION_UP,
    HA_TOKEN_EXPIRATION,
    HA_USER_NAME,
    SCOPE_READ,
    STYR_DOMAIN,
)
from .helpers import normalize_url
from .models import PlejeInfo

_LOGGER = logging.getLogger(__name__)

URL_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))


@callback
def suggest_home_assistant_url(hass: HomeAssistant, *, is_app: bool) -> str | None:
    """Suggest the address at which Pleje reaches this Home Assistant."""
    if is_app and (url := get_supervisor_network_url(hass)) is not None:
        return url
    try:
        return get_url(hass, allow_cloud=False)
    except NoURLAvailableError:
        return None


async def async_connect_home_assistant(
    hass: HomeAssistant, client: PlejeApiClient, home_assistant_url: str, *, replace: bool
) -> str:
    """Give Pleje access to Home Assistant and return the ID of its new user.

    The user is removed again if Pleje does not accept the connection.
    """
    user = await hass.auth.async_create_system_user(HA_USER_NAME, group_ids=[GROUP_ID_USER])
    connected = False
    try:
        # System users cannot have a token of the long-lived type, but the
        # access tokens of their refresh token may be valid just as long
        refresh_token = await hass.auth.async_create_refresh_token(
            user, access_token_expiration=HA_TOKEN_EXPIRATION
        )
        await client.async_connect_app(
            APP_HOME_ASSISTANT,
            url=home_assistant_url,
            api_key=hass.auth.async_create_access_token(refresh_token),
            replace=replace,
        )
        connected = True
    finally:
        if not connected:
            await hass.auth.async_remove_user(user)
    return user.id


async def async_remove_home_assistant_user(hass: HomeAssistant, user_id: str) -> None:
    """Remove a user created for Pleje, which revokes its token."""
    user = await hass.auth.async_get_user(user_id)
    if user is not None and user.system_generated:
        await hass.auth.async_remove_user(user)


async def async_disconnect_home_assistant(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Undo a connection to Home Assistant made by this integration."""
    if (user_id := entry.data.get(CONF_HA_USER_ID)) is None:
        return
    client = PlejeApiClient(
        entry.data[CONF_URL], entry.data[CONF_API_KEY], async_get_clientsession(hass)
    )
    try:
        await client.async_disconnect_app(APP_HOME_ASSISTANT)
    except PlejeApiError as err:
        _LOGGER.info("Pleje could not be told to forget this Home Assistant: %s", err)
    finally:
        # Afterwards, so that Pleje does not run into a login that no longer works
        await async_remove_home_assistant_user(hass, user_id)


def _error_key(err: PlejeApiError, app: str) -> str:
    """Return the form error for a connection Pleje refused."""
    if isinstance(err, PlejeUnprocessableError):
        return f"{app}_not_found"
    if isinstance(err, PlejeConflictError):
        return f"{app}_conflict"
    if isinstance(err, PlejeScopeError):
        return "connect_not_allowed"
    if isinstance(err, PlejeAuthError):
        return "invalid_auth"
    if isinstance(err, PlejeConnectionError) and err.status is None:
        return "cannot_connect"
    return f"{app}_failed"


class ConnectStep:
    """State of the 'connect' form, shared by the config and the options flow."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: PlejeApiClient,
        connections: dict[str, str],
        *,
        is_app: bool,
    ) -> None:
        """Offer everything Pleje has no working connection to."""
        self._hass = hass
        self._client = client
        # A broken connection makes room for a new one
        self._broken = {app for app, state in connections.items() if state == CONNECTION_BROKEN}
        self._offer_home_assistant = connections[APP_HOME_ASSISTANT] != CONNECTION_UP
        self._suggested_url = suggest_home_assistant_url(hass, is_app=is_app)
        self._styr_entries: list[ConfigEntry] = []
        if connections[APP_STYR] != CONNECTION_UP:
            self._styr_entries = [
                entry
                for entry in hass.config_entries.async_entries(STYR_DOMAIN)
                if entry.state is ConfigEntryState.LOADED
                and entry.data.get(CONF_URL)
                and entry.data.get(CONF_API_KEY)
            ]
        self.ha_user_id: str | None = None

    @classmethod
    async def async_create(
        cls, hass: HomeAssistant, client: PlejeApiClient, info: PlejeInfo, *, is_app: bool
    ) -> ConnectStep | None:
        """Ask Pleje what it is connected to, return None if nothing is left to do."""
        if info.bereich == SCOPE_READ:
            return None
        try:
            connections = await client.async_get_connections()
        except PlejeApiError as err:
            _LOGGER.debug("Not offering connections, Pleje does not name them: %s", err)
            return None
        step = cls(hass, client, connections, is_app=is_app)
        return step if step.is_needed else None

    @property
    def is_needed(self) -> bool:
        """Return whether there is anything left to connect."""
        return self._offer_home_assistant or bool(self._styr_entries)

    @property
    def schema(self) -> vol.Schema:
        """Return the form with everything that is left to connect."""
        fields: dict[vol.Marker, Any] = {}
        if self._offer_home_assistant:
            fields[vol.Required(CONF_CONNECT_HOME_ASSISTANT, default=True)] = BooleanSelector()
            fields[
                vol.Optional(
                    CONF_HOME_ASSISTANT_URL,
                    description={"suggested_value": self._suggested_url},
                )
            ] = URL_SELECTOR
        if self._styr_entries:
            fields[vol.Required(CONF_CONNECT_STYR, default=True)] = BooleanSelector()
        if len(self._styr_entries) > 1:
            fields[vol.Required(CONF_STYR_ENTRY, default=self._styr_entries[0].entry_id)] = (
                SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=entry.entry_id, label=entry.title)
                            for entry in self._styr_entries
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                )
            )
        return vol.Schema(fields)

    async def async_submit(self, user_input: dict[str, Any]) -> dict[str, str]:
        """Connect what the user selected and return form errors.

        Home Assistant comes last: once its user exists, nothing can fail
        anymore that would leave the user behind without a config entry.
        """
        errors: dict[str, str] = {}
        home_assistant_url: str | None = None
        connect_home_assistant = user_input.get(CONF_CONNECT_HOME_ASSISTANT, False)
        if connect_home_assistant:
            home_assistant_url = normalize_url(user_input.get(CONF_HOME_ASSISTANT_URL, ""))
            if home_assistant_url is None:
                errors[CONF_HOME_ASSISTANT_URL] = "invalid_url"
                return errors

        if user_input.get(CONF_CONNECT_STYR, False):
            try:
                await self._async_connect_styr(user_input.get(CONF_STYR_ENTRY))
            except PlejeApiError as err:
                errors[CONF_CONNECT_STYR] = _error_key(err, APP_STYR)
                return errors

        if home_assistant_url is not None:
            try:
                self.ha_user_id = await async_connect_home_assistant(
                    self._hass,
                    self._client,
                    home_assistant_url,
                    replace=APP_HOME_ASSISTANT in self._broken,
                )
            except PlejeApiError as err:
                errors[CONF_HOME_ASSISTANT_URL] = _error_key(err, APP_HOME_ASSISTANT)
        return errors

    async def _async_connect_styr(self, entry_id: str | None) -> None:
        """Introduce Pleje and Styr to each other."""
        entry = next(
            (entry for entry in self._styr_entries if entry.entry_id == entry_id),
            self._styr_entries[0],
        )
        # The key belongs to Home Assistant, Pleje exchanges it for one of its own
        mutual = await self._client.async_connect_app(
            APP_STYR,
            url=str(entry.data[CONF_URL]),
            api_key=str(entry.data[CONF_API_KEY]),
            borrowed=True,
            replace=APP_STYR in self._broken,
            pleje_url=self._client.base_url,
        )
        if not mutual:
            _LOGGER.warning(
                "Pleje is connected to Styr, but Styr does not know Pleje at %s",
                self._client.base_url,
            )
        # Do not connect Styr a second time if Home Assistant fails afterwards
        self._styr_entries = []
