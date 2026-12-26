"""Podświetlanie, gdy ktoś podejdzie."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DomofonEntity
from .hub import DomofonConfigEntry, DomofonHub


async def async_setup_entry(
    hass: HomeAssistant, entry: DomofonConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj przełącznik."""
    async_add_entities([PresenceLightSwitch(entry.runtime_data)])


class PresenceLightSwitch(DomofonEntity, SwitchEntity):
    """Światło zapalane czujnikiem zbliżenia."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub: DomofonHub) -> None:
        """Nadaj klucz."""
        super().__init__(hub, "presence_light")

    @property
    def available(self) -> bool:
        """Bez zgody w domofonie ustawienia nie da się zmienić."""
        return super().available and self.hub.state["allow"].get("light", False)

    @property
    def is_on(self) -> bool | None:
        """Stan potwierdzony przez domofon."""
        return self.hub.state.get("presence_light")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Włącz."""
        await self.hub.async_set("presence_light", flag=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Wyłącz."""
        await self.hub.async_set("presence_light", flag=False)
