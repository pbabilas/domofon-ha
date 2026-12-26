"""Wybór trybu nocnego, światła i sposobu rozmowy."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DomofonEntity
from .hub import DomofonConfigEntry, DomofonHub

# klucz: (grupa zgody, wartości)
SELECTS = {
    "night_mode": ("night", ["schedule", "on", "off"]),
    "canopy_mode": ("light", ["auto", "on", "off"]),
    "echo_mode": ("sound", ["device", "half_duplex"]),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: DomofonConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj wybory."""
    async_add_entities(DomofonSelect(entry.runtime_data, key, *spec) for key, spec in SELECTS.items())


class DomofonSelect(DomofonEntity, SelectEntity):
    """Jedno ustawienie z listy."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub: DomofonHub, key: str, group: str, options: list[str]) -> None:
        """Zapamiętaj klucz i zgodę."""
        super().__init__(hub, key)
        self._key, self._group = key, group
        self._attr_options = options

    @property
    def available(self) -> bool:
        """Bez zgody w domofonie ustawienia nie da się zmienić."""
        return super().available and self.hub.state["allow"].get(self._group, False)

    @property
    def current_option(self) -> str | None:
        """Wartość potwierdzona przez domofon."""
        value = self.hub.state.get(self._key)
        return value if value in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Poproś domofon o zmianę."""
        await self.hub.async_set(self._key, text=option)
