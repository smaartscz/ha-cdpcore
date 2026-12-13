from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CDPcoreCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CDPcoreEjectButton(coordinator, entry)])


class CDPcoreEjectButton(CoordinatorEntity[CDPcoreCoordinator], ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Eject"
    _attr_icon = "mdi:eject"

    def __init__(self, coordinator: CDPcoreCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_eject"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"CDPcore ({coordinator.host})",
            manufacturer="CDPcore",
            model="Raspberry Pi CD Player",
        )

    @property
    def available(self) -> bool:
        # Tlačítko je dostupné jen tehdy, když je v mechanice vložený disk
        state = (self.coordinator.data or {}).get("state", "idle")
        return super().available and state != "idle"

    async def async_press(self) -> None:
        await self.coordinator.async_command("/eject")