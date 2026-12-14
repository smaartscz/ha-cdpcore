from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator, build_device_info
from .const import DOMAIN


@dataclass(frozen=True, kw_only=True)
class CDPcoreButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[CDPcoreCoordinator], Awaitable[None]]


async def _check_updates(coordinator: CDPcoreCoordinator) -> None:
    await coordinator.async_check_updates()
    coordinator.async_update_listeners()


SYSTEM_BUTTONS: tuple[CDPcoreButtonDescription, ...] = (
    CDPcoreButtonDescription(
        key="restart_backend",
        name="Restartovat backend",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        icon="mdi:restart",
        press_fn=lambda c: c.async_system_action("restart_backend"),
    ),
    CDPcoreButtonDescription(
        key="restart_all",
        name="Restartovat CDPcore",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        icon="mdi:restart-alert",
        press_fn=lambda c: c.async_system_action("restart_all"),
    ),
    CDPcoreButtonDescription(
        key="reboot",
        name="Restartovat Raspberry Pi",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        icon="mdi:restart",
        press_fn=lambda c: c.async_system_action("reboot"),
    ),
    CDPcoreButtonDescription(
        key="poweroff",
        name="Vypnout Raspberry Pi",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:power",
        press_fn=lambda c: c.async_system_action("poweroff"),
    ),
    CDPcoreButtonDescription(
        key="check_updates",
        name="Zkontrolovat aktualizace",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:update",
        press_fn=_check_updates,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CDPcoreCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[ButtonEntity] = [CDPcoreEjectButton(coordinator, entry)]
    entities.extend(
        CDPcoreActionButton(coordinator, entry, description)
        for description in SYSTEM_BUTTONS
    )
    async_add_entities(entities)


class CDPcoreEjectButton(CoordinatorEntity[CDPcoreCoordinator], ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Eject"
    _attr_icon = "mdi:eject"

    def __init__(self, coordinator: CDPcoreCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_eject"
        self._attr_device_info = build_device_info(coordinator, entry)

    @property
    def available(self) -> bool:
        # Tlačítko je dostupné jen tehdy, když je v mechanice vložený disk
        state = (self.coordinator.data or {}).get("state", "idle")
        return super().available and state != "idle"

    async def async_press(self) -> None:
        await self.coordinator.async_command("/eject")


class CDPcoreActionButton(CoordinatorEntity[CDPcoreCoordinator], ButtonEntity):
    entity_description: CDPcoreButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CDPcoreCoordinator,
        entry: ConfigEntry,
        description: CDPcoreButtonDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = build_device_info(coordinator, entry)

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)