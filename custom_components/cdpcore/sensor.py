from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator
from .const import DOMAIN


@dataclass(frozen=True, kw_only=True)
class CDPcoreSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any]


SENSORS: tuple[CDPcoreSensorDescription, ...] = (
    CDPcoreSensorDescription(
        key="drive_state",
        name="Stav mechaniky",
        device_class=SensorDeviceClass.ENUM,
        options=["idle", "loaded", "playing", "paused"],
        icon="mdi:disc",
        value_fn=lambda data: data.get("state", "idle"),
    ),
    CDPcoreSensorDescription(
        key="tracks_total",
        name="Počet skladeb",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:playlist-music",
        value_fn=lambda data: data.get("tracks_total", 0),
    ),
    CDPcoreSensorDescription(
        key="c2_frames",
        name="C2 chyby čtení",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:disc-alert",
        value_fn=lambda data: data.get("c2_frames", 0),
    ),
    CDPcoreSensorDescription(
        key="alsa_device",
        name="Zvukový výstup",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:audio-video",
        value_fn=lambda data: data.get("alsa_device") or "unknown",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CDPcoreCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        CDPcoreSensor(coordinator, entry, description) for description in SENSORS
    )


class CDPcoreSensor(CoordinatorEntity[CDPcoreCoordinator], SensorEntity):
    entity_description: CDPcoreSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CDPcoreCoordinator,
        entry: ConfigEntry,
        description: CDPcoreSensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"CDPcore ({coordinator.host})",
            manufacturer="CDPcore",
            model="Raspberry Pi CD Player",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data or {})