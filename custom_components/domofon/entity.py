"""Wspólna podstawa encji."""

from __future__ import annotations

from homeassistant.const import CONF_URL
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .hub import DomofonHub


class DomofonEntity(Entity):
    """Encja, która odświeża się, gdy domofon przyśle stan."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: DomofonHub, key: str) -> None:
        """Przypisz encję do jednego urządzenia Domofon."""
        self.hub = hub
        self._attr_translation_key = key
        self._attr_unique_id = f"{hub.entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(hub.entry.unique_id))},
            name="Domofon",
            manufacturer="b-code electronics",
            configuration_url=hub.entry.data[CONF_URL],
        )

    @property
    def available(self) -> bool:
        """Dostępna tylko przy żywym połączeniu z serwerem domofonu."""
        return self.hub.connected and bool(self.hub.state)

    async def async_added_to_hass(self) -> None:
        """Słuchaj zmian stanu."""
        self.async_on_remove(async_dispatcher_connect(self.hass, self.hub.signal_update, self.async_write_ha_state))
