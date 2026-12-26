"""Stan rozmowy, ostatnie zdarzenie i temperatura."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import FLOORS
from .entity import DomofonEntity
from .hub import DomofonConfigEntry, DomofonHub


async def async_setup_entry(
    hass: HomeAssistant, entry: DomofonConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj czujniki."""
    hub = entry.runtime_data
    async_add_entities([*(CallSensor(hub, floor) for floor in FLOORS), LastEventSensor(hub), TemperatureSensor(hub)])


class CallSensor(DomofonEntity, SensorEntity):
    """Co się dzieje po naciśnięciu przycisku danego piętra."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["idle", "ringing", "connecting", "talking"]

    def __init__(self, hub: DomofonHub, floor: str) -> None:
        """Zapamiętaj piętro."""
        super().__init__(hub, f"call_{floor}")
        self._floor = floor

    @property
    def native_value(self) -> str | None:
        """Stan połączenia."""
        return self.hub.state.get("calls", {}).get(self._floor)


class LastEventSensor(DomofonEntity, SensorEntity):
    """Ostatni wpis o gościu albo otwarciu."""

    def __init__(self, hub: DomofonHub) -> None:
        """Nadaj klucz."""
        super().__init__(hub, "last_event")

    @property
    def native_value(self) -> str | None:
        """Treść wpisu; stan w HA mieści 255 znaków."""
        event = self.hub.state.get("last_event")
        return event["text"][:255] if event else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Czas wpisu."""
        event = self.hub.state.get("last_event")
        return {"at": datetime.fromtimestamp(event["at"] / 1000, UTC).isoformat()} if event else {}


class TemperatureSensor(DomofonEntity, SensorEntity):
    """Temperatura w obudowie."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: DomofonHub) -> None:
        """Nadaj klucz."""
        super().__init__(hub, "temperature")

    @property
    def available(self) -> bool:
        """Tylko z połączonego domofonu, który mierzy temperaturę."""
        return super().available and self.hub.state["panel"].get("temp_c") is not None

    @property
    def native_value(self) -> float | None:
        """Temperatura w stopniach."""
        return self.hub.state.get("panel", {}).get("temp_c")
