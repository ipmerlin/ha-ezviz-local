"""User interface configuration, connection validation, and reauthentication."""

from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.helpers import selector
from homeassistant.core import callback

from .client import CameraAuthenticationError, CameraClient, CameraUnavailable, SdkUnavailable
from .const import CONF_SDK_PATH, DEFAULT_PORT, DOMAIN


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            user_input = dict(user_input)
            user_input[CONF_HOST] = user_input[CONF_HOST].strip()
            client = CameraClient(user_input[CONF_HOST], user_input[CONF_PORT],
                                  user_input[CONF_USERNAME], user_input[CONF_PASSWORD], user_input[CONF_SDK_PATH])
            try:
                data = await client.async_read()
            except CameraAuthenticationError:
                errors["base"] = "invalid_auth"
            except SdkUnavailable:
                errors["base"] = "sdk_unavailable"
            except (CameraUnavailable, ValueError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(data["device_id"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=data["name"], data=user_input)
            finally:
                await client.async_close()
        # Never echo passwords back into a failed form's schema defaults.
        return self.async_show_form(step_id="user", data_schema=vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            vol.Required(CONF_USERNAME, default="admin"): str,
            vol.Required(CONF_PASSWORD): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required(CONF_SDK_PATH, default="/config/ezviz_sdk/lib"): str,
        }), errors=errors)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            client = CameraClient(data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD], data[CONF_SDK_PATH])
            try:
                snapshot = await client.async_read()
                await self.async_set_unique_id(snapshot["device_id"])
                self._abort_if_unique_id_mismatch()
            except CameraAuthenticationError:
                errors["base"] = "invalid_auth"
            except SdkUnavailable:
                errors["base"] = "sdk_unavailable"
            except CameraUnavailable:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
            finally:
                await client.async_close()
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({
            vol.Required(CONF_PASSWORD): selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        }), errors=errors)


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional("local_events", default=self.config_entry.options.get("local_events", False)): bool,
        }))
