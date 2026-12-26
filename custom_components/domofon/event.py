"""Dzwonek każdego piętra."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import (
    DoorbellEventType,
    EventDeviceClass,
    EventEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import FLOORS
from .entity import DomofonEntity
from .hub import DomofonConfigEntry, DomofonHub


async def async_setup_entry(
    hass: HomeAssistant, entry: DomofonConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj po jednym dzwonku na piętro."""
    async_add_entities(DomofonDoorbell(entry.runtime_data, floor) for floor in FLOORS)


class DomofonDoorbell(DomofonEntity, EventEntity):
    """Naciśnięcie przycisku."""

    _attr_device_class = EventDeviceClass.DOORBELL
    _attr_event_types = [DoorbellEventType.RING]

    def __init__(self, hub: DomofonHub, floor: str) -> None:
        """Zapamiętaj piętro."""
        super().__init__(hub, f"doorbell_{floor}")
        self._floor = floor

    async def async_added_to_hass(self) -> None:
        """Słuchaj naciśnięć."""
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, self.hub.signal_ring, self._on_ring))

    @callback
    def _on_ring(self, ring: dict[str, Any]) -> None:
        if ring.get("floor") == self._floor:
            self._trigger_event(DoorbellEventType.RING)
            self.async_write_ha_state()
