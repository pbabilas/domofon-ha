"""Dodawanie domofonu przez wklejenie klucza."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import (
    CannotConnectError,
    ConnectionKey,
    InvalidKeyError,
    UntrustedServerError,
    async_pair,
)
from .const import CONF_CA, CONF_KEY, DOMAIN

_SCHEMA = vol.Schema({vol.Required(CONF_KEY): str})


class DomofonConfigFlow(ConfigFlow, domain=DOMAIN):
    """Jeden krok: klucz ze strony ustawień domofonu."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Poproś o klucz i sparuj."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                key = ConnectionKey.parse(user_input[CONF_KEY])
                name = (self.hass.config.location_name or "Home Assistant")[:40]
                pairing = await async_pair(async_get_clientsession(self.hass), key, name)
            except InvalidKeyError:
                errors[CONF_KEY] = "invalid_key"
            except UntrustedServerError:
                errors["base"] = "untrusted"
            except CannotConnectError:
                errors["base"] = "cannot_connect"
            else:
                data = {CONF_URL: key.url, CONF_TOKEN: pairing.token, CONF_CA: pairing.ca}
                await self.async_set_unique_id(pairing.instance_id)
                if self.source == SOURCE_REAUTH:
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                    return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Domofon", data=data)
        return self.async_show_form(step_id="user", data_schema=_SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Domofon cofnął dostęp: poproś o nowy klucz."""
        return await self.async_step_user()
