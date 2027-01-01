"""Connect Pleje with Home Assistant itself and with Styr.

Pleje reads meter values, batteries, and the weather from Home Assistant. It
gets its own read-only account, which is removed together with the integration.
"""

import logging
from typing import Any

import probatio as vol

from homeassistant.auth.const import GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
)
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
    PlejeWrongAppError,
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
    CONNECTION_MANAGED,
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
    user = await hass.auth.async_create_system_user(HA_USER_NAME, group_ids=[GROUP_ID_READ_ONLY])
    connected = False
    try:
        # System users cannot have a token of the long-lived type, but the
        # access tokens of their refresh token may be valid just as long
        refresh_token = await hass.auth.async_create_refresh_token(
            user, access_token_expiration=HA_TOKEN_EXPIRATION
        )
        result = await client.async_connect_app(
            APP_HOME_ASSISTANT,
            url=home_assistant_url,
            api_key=hass.auth.async_create_access_token(refresh_token),
            replace=replace,
        )
        if not result.gegenseitig:
            raise PlejeApiError("Pleje did not confirm the Home Assistant connection")
        connected = True
    finally:
        if not connected:
            await hass.auth.async_remove_user(user)
    return user.id


async def async_restrict_pleje_user(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Keep the original token when upgrading accounts provisioned by this entry."""
    if not (user_id := entry.data.get(CONF_HA_USER_ID)):
        return
    user = await hass.auth.async_get_user(user_id)
    if user is None or not user.system_generated or user.name != HA_USER_NAME:
        return
    if [group.id for group in user.groups] == [GROUP_ID_USER]:
        await hass.auth.async_update_user(user, group_ids=[GROUP_ID_READ_ONLY])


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
    if isinstance(err, PlejeWrongAppError):
        return f"{app}_failed"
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
        self._offer_home_assistant = connections[APP_HOME_ASSISTANT] not in (
            CONNECTION_UP,
            CONNECTION_MANAGED,
        )
        self._suggested_url = suggest_home_assistant_url(hass, is_app=is_app)
        self._styr_entries: list[ConfigEntry] = []
        if connections[APP_STYR] != CONNECTION_UP:
            self._styr_entries = [
                entry
                for entry in sorted(
                    hass.config_entries.async_entries(STYR_DOMAIN),
                    key=lambda entry: entry.created_at,
                    reverse=True,
                )
                if entry.state is ConfigEntryState.LOADED
                and entry.data.get(CONF_URL)
                and entry.data.get(CONF_API_KEY)
                # Styr no longer accepts its key, for example after a reinstallation
                and not any(entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
            ]
        self._selected_styr = self._styr_entries[0] if self._styr_entries else None
        self.ha_user_id: str | None = None
        # Why Styr does not know Pleje, in the words of Pleje
        self.reason = ""

    @classmethod
    async def async_create(
        cls, hass: HomeAssistant, client: PlejeApiClient, info: PlejeInfo, *, is_app: bool
    ) -> ConnectStep | None:
        """Ask Pleje what it is connected to, return None if nothing is left to do."""
        if info.bereich == SCOPE_READ:
            return None
        try:
            connections = await client.async_get_connections(is_app=is_app)
        except PlejeApiError as err:
            _LOGGER.debug("Not offering connections, Pleje does not name them: %s", err)
            return None
        step = cls(hass, client, connections, is_app=is_app)
        return step if step.is_needed else None

    @property
    def is_needed(self) -> bool:
        """Return whether there is anything left to connect."""
        return self._offer_home_assistant or self._selected_styr is not None

    @property
    def schema(self) -> vol.Schema:
        """Return the form with everything that is left to connect."""
        fields: dict[vol.Marker, Any] = {}
        if self._offer_home_assistant:
            fields[vol.Required(CONF_CONNECT_HOME_ASSISTANT, default=False)] = BooleanSelector()
            fields[
                vol.Optional(
                    CONF_HOME_ASSISTANT_URL,
                    description={"suggested_value": self._suggested_url},
                )
            ] = URL_SELECTOR
        if self._selected_styr is not None:
            selected = self._selected_styr
            fields[vol.Required(CONF_CONNECT_STYR, default=False)] = BooleanSelector()
            if len(self._styr_entries) > 1:
                titles = [entry.title for entry in self._styr_entries]
                fields[vol.Required(CONF_STYR_ENTRY, default=selected.entry_id)] = SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=entry.entry_id,
                                # Two households without a name have the same title
                                label=entry.title
                                if titles.count(entry.title) == 1
                                else f"{entry.title} ({entry.data[CONF_URL]})",
                            )
                            for entry in self._styr_entries
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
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
        if self._offer_home_assistant and user_input.get(CONF_CONNECT_HOME_ASSISTANT, False):
            home_assistant_url = normalize_url(user_input.get(CONF_HOME_ASSISTANT_URL, ""))
            if home_assistant_url is None:
                errors[CONF_HOME_ASSISTANT_URL] = "invalid_url"
                return errors

        if user_input.get(CONF_CONNECT_STYR, False):
            try:
                if not await self._async_connect_styr(user_input.get(CONF_STYR_ENTRY)):
                    error = "styr_one_way" if self.reason else "styr_one_way_no_reason"
                    return {CONF_CONNECT_STYR: error}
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

    async def _async_connect_styr(self, entry_id: str | None) -> bool:
        """Introduce Pleje and Styr to each other."""
        entry = self._selected_styr
        if entry_id is not None:
            entry = next((e for e in self._styr_entries if e.entry_id == entry_id), None)
        if entry is None:
            raise PlejeApiError("No Styr selected")
        # HA applies the schema default when a retry omits the selector.
        self._selected_styr = entry
        # The key belongs to Home Assistant, Pleje exchanges it for one of its own
        result = await self._client.async_connect_app(
            APP_STYR,
            url=str(entry.data[CONF_URL]),
            api_key=str(entry.data[CONF_API_KEY]),
            borrowed=True,
            replace=APP_STYR in self._broken,
            pleje_url=self._client.base_url,
        )
        if not result.gegenseitig:
            self.reason = result.grund or ""
            # Pleje now has a working outbound connection. A retry must not
            # replace another household if the selected entry has changed.
            self._broken.discard(APP_STYR)
            return False
        # Do not connect Styr a second time if Home Assistant fails afterwards
        self._selected_styr = None
        return True
