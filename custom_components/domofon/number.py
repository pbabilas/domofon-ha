"""Głośność, czułość mikrofonu i jasność."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import DomofonEntity
from .hub import DomofonConfigEntry, DomofonHub

# klucz: grupa zgody
NUMBERS = {
    "volume_day": "sound",
    "volume_night": "sound",
    "mic_gain": "sound",
    "canopy_brightness": "light",
}


async def async_setup_entry(
    hass: HomeAssistant, entry: DomofonConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj suwaki."""
    async_add_entities(DomofonNumber(entry.runtime_data, key, group) for key, group in NUMBERS.items())


class DomofonNumber(DomofonEntity, NumberEntity):
    """Jeden suwak 0-100%."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_mode = NumberMode.SLIDER

    def __init__(self, hub: DomofonHub, key: str, group: str) -> None:
        """Zapamiętaj klucz i zgodę."""
        super().__init__(hub, key)
        self._key, self._group = key, group

    @property
    def available(self) -> bool:
        """Bez zgody w domofonie ustawienia nie da się zmienić."""
        return super().available and self.hub.state["allow"].get(self._group, False)

    @property
    def native_value(self) -> int | None:
        """Wartość potwierdzona przez domofon."""
        return self.hub.state.get(self._key)

    async def async_set_native_value(self, value: float) -> None:
        """Poproś domofon o zmianę."""
        await self.hub.async_set(self._key, number=round(value))
