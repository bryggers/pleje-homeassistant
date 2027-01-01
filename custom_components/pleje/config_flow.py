"""Config flow for the Pleje integration."""

from collections.abc import Mapping
import logging
from typing import Any

import probatio as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .api import (
    PlejeApiClient,
    PlejeApiError,
    PlejeAuthError,
    PlejeNotFoundError,
    PlejeRedirectError,
    PlejeScopeError,
    PlejeWrongAppError,
)
from .connect import URL_SELECTOR, ConnectStep, async_remove_home_assistant_user
from .const import (
    CONF_CALENDAR_DAYS,
    CONF_DEVICE_SENSORS,
    CONF_HA_USER_ID,
    CONF_POLLING_INTERVAL,
    CONF_SLUG,
    CONF_TASK_SENSORS,
    CONF_TODO_HORIZON,
    DEFAULT_CALENDAR_DAYS,
    DEFAULT_POLLING_INTERVAL,
    DEFAULT_TODO_HORIZON,
    DOMAIN,
    EXAMPLE_URL,
    MAX_CALENDAR_DAYS,
    MAX_POLLING_INTERVAL,
    MIN_CALENDAR_DAYS,
    MIN_POLLING_INTERVAL,
    TODO_HORIZONS,
)
from .entity import instance_name
from .helpers import normalize_url
from .models import PlejeInfo
from .pairing import Pairing, PairingError

_LOGGER = logging.getLogger(__name__)

API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): URL_SELECTOR,
        vol.Optional(CONF_API_KEY): API_KEY_SELECTOR,
    }
)

RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): URL_SELECTOR,
        vol.Required(CONF_API_KEY): API_KEY_SELECTOR,
    }
)

REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): API_KEY_SELECTOR,
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_TODO_HORIZON, default=DEFAULT_TODO_HORIZON): SelectSelector(
            SelectSelectorConfig(
                options=list(TODO_HORIZONS),
                translation_key=CONF_TODO_HORIZON,
            )
        ),
        vol.Required(CONF_TASK_SENSORS, default=False): BooleanSelector(),
        vol.Required(CONF_DEVICE_SENSORS, default=False): BooleanSelector(),
        vol.Required(CONF_CALENDAR_DAYS, default=DEFAULT_CALENDAR_DAYS): NumberSelector(
            NumberSelectorConfig(
                min=MIN_CALENDAR_DAYS,
                max=MAX_CALENDAR_DAYS,
                step=1,
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Required(CONF_POLLING_INTERVAL, default=DEFAULT_POLLING_INTERVAL): NumberSelector(
            NumberSelectorConfig(
                min=MIN_POLLING_INTERVAL,
                max=MAX_POLLING_INTERVAL,
                step=10,
                mode=NumberSelectorMode.BOX,
            )
        ),
    }
)


class PlejeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Pleje."""

    VERSION = 1
    MINOR_VERSION = 1

    _pairing: Pairing

    # Set as soon as the server has been asked who it is
    _info: PlejeInfo
    _data: dict[str, Any]
    # Set before the connect step is shown
    _connect: ConnectStep

    def _client(self, url: str, api_key: str) -> PlejeApiClient:
        return PlejeApiClient(url, api_key, async_get_clientsession(self.hass))

    async def _async_validate_connection(self, url: str, api_key: str) -> str | None:
        """Ask the server who it is, keep the answer or return an error."""
        try:
            self._info = await self._client(url, api_key).async_get_info()
        except PlejeScopeError:
            return "insufficient_scope"
        except PlejeAuthError:
            return "invalid_auth"
        except PlejeWrongAppError, PlejeNotFoundError:
            return "not_pleje"
        except PlejeRedirectError:
            # The form to sign in again has no field for the address
            return "redirected_reauth" if self.source == SOURCE_REAUTH else "redirected"
        except PlejeApiError:
            return "cannot_connect"
        except Exception as err:
            # The exception text may contain credentials.
            _LOGGER.error(  # noqa: TRY400
                "Unexpected %s while connecting to Pleje at %s", type(err).__name__, url
            )
            return "unknown"
        return None

    async def _async_validate_input(
        self, url: str | None, api_key: str
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Validate address and key, return form errors and the cleaned input."""
        if url is None:
            return {CONF_URL: "invalid_url"}, {}
        if error := await self._async_validate_connection(url, api_key):
            return {"base": error}, {}
        # A waiting discovery must not keep the user from adding Pleje by hand
        await self.async_set_unique_id(self._info.instanz_id, raise_on_progress=False)
        return {}, {CONF_URL: url, CONF_API_KEY: api_key}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Connect by address, optionally with an existing key."""
        if user_input is None:
            return self._show_user(None, {})
        url = normalize_url(user_input[CONF_URL])
        if url is None:
            return self._show_user(None, {CONF_URL: "invalid_url"})
        if api_key := user_input.get(CONF_API_KEY, "").strip():
            return await self._async_use_key(url, api_key)

        self._async_abort_entries_match({CONF_URL: url})
        try:
            self._pairing = await Pairing.async_start(async_get_clientsession(self.hass), url)
        except PairingError as err:
            return self._show_user(url, {"base": str(err)})
        return await self.async_step_pair()

    async def _async_use_key(self, url: str, api_key: str) -> ConfigFlowResult:
        """Check both manual and approved keys before continuing setup."""
        errors, self._data = await self._async_validate_input(url, api_key)
        if errors:
            return self._show_user(url, errors)
        self._abort_if_unique_id_configured()
        return await self._async_start_connect()

    def _show_user(self, url: str | None, errors: dict[str, str]) -> ConfigFlowResult:
        """Only suggest the validated address, never the key."""
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_URL: url} if url else None
            ),
            errors=errors,
            description_placeholders={"example_url": EXAMPLE_URL},
        )

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wait for the user to confirm the same number in the app."""
        pairing = self._pairing
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_URL: pairing.url})
            try:
                api_key = await pairing.async_redeem(async_get_clientsession(self.hass))
            except PairingError as err:
                errors["base"] = str(err)
                if errors["base"] not in ("pair_pending", "pair_rate_limit", "cannot_connect"):
                    del self._pairing
                    return self._show_user(pairing.url, errors)
            else:
                del self._pairing
                return await self._async_use_key(pairing.url, api_key)

        return self.async_show_form(
            step_id="pair",
            errors=errors,
            description_placeholders={
                "user_code": pairing.user_code,
                "url": f"{pairing.url}/home-assistant?code={pairing.user_code}",
            },
        )

    async def async_step_hassio(self, discovery_info: HassioServiceInfo) -> ConfigFlowResult:
        """Handle discovery from the Pleje Home Assistant app (Supervisor add-on)."""
        config = discovery_info.config
        host, port = config.get("host"), config.get("port")
        api_key = str(config.get("api_key") or "").strip()
        if not host or not port:
            return self.async_abort(reason="cannot_connect")
        if not api_key:
            return self.async_abort(reason="invalid_auth")

        url = f"http://{host}:{port}"
        if error := await self._async_validate_connection(url, api_key):
            return self.async_abort(reason=error)
        # What the app said before is outdated, for example after a reinstallation
        flows = self.hass.config_entries.flow
        for flow in flows.async_progress_by_init_data_type(
            HassioServiceInfo, lambda info: info.slug == discovery_info.slug
        ):
            if flow["flow_id"] != self.flow_id:
                flows.async_abort(flow["flow_id"])

        self._data = {
            CONF_URL: url,
            CONF_API_KEY: api_key,
            CONF_SLUG: config.get("slug") or discovery_info.slug,
        }
        entry = await self.async_set_unique_id(self._info.instanz_id)
        # The helper below only reloads entries that are loaded or waiting to try again
        if entry is not None and entry.state in (
            ConfigEntryState.SETUP_ERROR,
            ConfigEntryState.SETUP_IN_PROGRESS,
        ):
            return self.async_update_reload_and_abort(
                entry,
                data_updates=self._data,
                reason="already_configured",
                reload_even_if_entry_is_unchanged=entry.state is ConfigEntryState.SETUP_ERROR,
            )
        self._abort_if_unique_id_configured(updates=self._data)
        self.context["title_placeholders"] = {"name": instance_name(self._info)}
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding the discovered Pleje Home Assistant app."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # This may have waited for days, and the app may be gone or a new one by now
            error = await self._async_validate_connection(
                self._data[CONF_URL], self._data[CONF_API_KEY]
            )
            if error is None:
                if self._info.instanz_id != self.unique_id:
                    return self.async_abort(reason="instance_changed")
                return await self._async_start_connect()
            if error != "cannot_connect":
                return self.async_abort(reason=error)
            # It may just be starting. The Supervisor does not announce it a second time
            errors["base"] = "app_cannot_connect"

        return self.async_show_form(
            step_id="hassio_confirm",
            errors=errors,
            description_placeholders={
                "name": instance_name(self._info),
                "url": self._data[CONF_URL],
            },
        )

    async def _async_start_connect(self) -> ConfigFlowResult:
        """Offer connections if there are any left, or finish right away."""
        connect = await ConnectStep.async_create(
            self.hass,
            self._client(self._data[CONF_URL], self._data[CONF_API_KEY]),
            self._info,
            is_app=CONF_SLUG in self._data,
        )
        if connect is None:
            return self._finish()
        self._connect = connect
        return await self.async_step_connect()

    async def async_step_connect(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect Pleje with Home Assistant and Styr."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._connect.async_submit(user_input)
            if not errors:
                if self._connect.ha_user_id is not None:
                    self._data[CONF_HA_USER_ID] = self._connect.ha_user_id
                return self._finish()

        return self.async_show_form(
            step_id="connect",
            data_schema=self.add_suggested_values_to_schema(self._connect.schema, user_input),
            errors=errors,
            description_placeholders={"reason": self._connect.reason},
        )

    @callback
    def _finish(self) -> ConfigFlowResult:
        """Create the config entry."""
        return self.async_create_entry(title=instance_name(self._info), data=self._data)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Initiate re-authentication when the API key is rejected or revoked."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle re-authentication confirmation with a new API key."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, data = await self._async_validate_input(
                normalize_url(entry.data[CONF_URL]), user_input[CONF_API_KEY].strip()
            )
            if not errors:
                self._abort_if_unique_id_mismatch(reason="wrong_instance")
                return self.async_update_reload_and_abort(entry, data_updates=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"url": entry.data[CONF_URL]},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of URL and API key."""
        entry = self._get_reconfigure_entry()
        url = normalize_url((user_input or entry.data)[CONF_URL])
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, updates = await self._async_validate_input(
                url, user_input[CONF_API_KEY].strip()
            )
            if not errors:
                self._abort_if_unique_id_mismatch(reason="wrong_instance")
                data = {**entry.data, **updates}
                if data[CONF_URL] != entry.data[CONF_URL]:
                    # Pleje moved, so it is no longer the app with this slug
                    data.pop(CONF_SLUG, None)
                return self.async_update_reload_and_abort(
                    entry, title=instance_name(self._info), data=data
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, {CONF_URL: url} if url else None
            ),
            errors=errors,
            description_placeholders={"example_url": EXAMPLE_URL},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PlejeOptionsFlow:
        """Create the Pleje options flow."""
        return PlejeOptionsFlow()


class PlejeOptionsFlow(OptionsFlowWithReload):
    """Handle Pleje options with automatic entry reload on save."""

    # Set before the menu offers the connect step
    _connect: ConnectStep

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the settings, and the connections if something can be connected."""
        client = PlejeApiClient(
            self.config_entry.data[CONF_URL],
            self.config_entry.data[CONF_API_KEY],
            async_get_clientsession(self.hass),
        )
        try:
            info = await client.async_get_info()
        except PlejeApiError as err:
            _LOGGER.debug("Not offering connections, Pleje does not answer: %s", err)
            return await self.async_step_settings()

        connect = await ConnectStep.async_create(
            self.hass, client, info, is_app=CONF_SLUG in self.config_entry.data
        )
        if connect is None:
            return await self.async_step_settings()
        self._connect = connect
        return self.async_show_menu(step_id="init", menu_options=["settings", "connect"])

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Pleje integration options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_TODO_HORIZON: user_input[CONF_TODO_HORIZON],
                    CONF_TASK_SENSORS: user_input[CONF_TASK_SENSORS],
                    CONF_DEVICE_SENSORS: user_input[CONF_DEVICE_SENSORS],
                    CONF_CALENDAR_DAYS: int(user_input[CONF_CALENDAR_DAYS]),
                    CONF_POLLING_INTERVAL: int(user_input[CONF_POLLING_INTERVAL]),
                }
            )

        return self.async_show_form(
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )

    async def async_step_connect(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Connect Pleje with Home Assistant and Styr."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._connect.async_submit(user_input)
            if not errors:
                return await self._async_finish_connect()

        return self.async_show_form(
            step_id="connect",
            data_schema=self.add_suggested_values_to_schema(self._connect.schema, user_input),
            errors=errors,
            description_placeholders={"reason": self._connect.reason},
        )

    async def _async_finish_connect(self) -> ConfigFlowResult:
        """Remember the new user of Pleje and update what is connected."""
        entry = self.config_entry
        if self._connect.ha_user_id is not None:
            old_user_id = entry.data.get(CONF_HA_USER_ID)
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_HA_USER_ID: self._connect.ha_user_id}
            )
            if old_user_id is not None:
                await async_remove_home_assistant_user(self.hass, old_user_id)
        if entry.state is ConfigEntryState.LOADED:
            await entry.runtime_data.async_request_refresh()
        return self.async_create_entry(data=dict(entry.options))
