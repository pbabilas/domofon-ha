"""Czujniki tak/nie."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import KnefelEntity
from .hub import KnefelConfigEntry, KnefelHub


@dataclass(frozen=True, kw_only=True)
class KnefelBinaryDescription(BinarySensorEntityDescription):
    """Opis czujnika i sposób odczytu ze stanu."""

    value: Callable[[dict[str, Any]], bool | None]
    needs_panel: bool = True


SENSORS = (
    KnefelBinaryDescription(
        key="panel_online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: s["panel"]["online"],
        needs_panel=False,
    ),
    KnefelBinaryDescription(key="near", device_class=BinarySensorDeviceClass.OCCUPANCY, value=lambda s: s["panel"]["near"]),
    KnefelBinaryDescription(
        key="tamper",
        device_class=BinarySensorDeviceClass.TAMPER,
        value=lambda s: s["panel"]["tamper"] in ("open", "fault") if s["panel"]["tamper"] else None,
    ),
    KnefelBinaryDescription(key="night_active", value=lambda s: s["night_active"], needs_panel=False),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: KnefelConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Dodaj czujniki."""
    async_add_entities(KnefelBinarySensor(entry.runtime_data, description) for description in SENSORS)


class KnefelBinarySensor(KnefelEntity, BinarySensorEntity):
    """Jeden czujnik."""

    entity_description: KnefelBinaryDescription

    def __init__(self, hub: KnefelHub, description: KnefelBinaryDescription) -> None:
        """Przypisz opis."""
        super().__init__(hub, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Czujniki domofonu znikają razem z nim, żeby nie pokazywać dawnego stanu."""
        return super().available and (not self.entity_description.needs_panel or self.hub.state["panel"]["online"])

    @property
    def is_on(self) -> bool | None:
        """Bieżący stan."""
        return self.entity_description.value(self.hub.state) if self.hub.state else None
