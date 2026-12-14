from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator, build_device_info
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CDPcoreCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([CDPcoreUpdateEntity(coordinator, entry)])


class CDPcoreUpdateEntity(CoordinatorEntity[CDPcoreCoordinator], UpdateEntity):
    _attr_has_entity_name = True
    _attr_name = "Aktualizace"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = UpdateEntityFeature.INSTALL

    def __init__(self, coordinator: CDPcoreCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_update"
        self._attr_device_info = build_device_info(coordinator, entry)
        self._installing = False

    @property
    def _info(self) -> dict[str, Any]:
        return self.coordinator.update_info or {}

    @property
    def installed_version(self) -> str | None:
        return self._info.get("current")

    @property
    def latest_version(self) -> str | None:
        current = self.installed_version
        if not self._info:
            return None
        if not self._info.get("update_available"):
            return current
        latest = self._info.get("latest")
        if isinstance(latest, str) and latest:
            return latest.lstrip("v")
        return current

    @property
    def release_url(self) -> str | None:
        return self._info.get("notes_url")

    @property
    def in_progress(self) -> bool:
        return self._installing

    async def async_install(
        self, version: str | None, backup: bool, **kwargs: Any
    ) -> None:
        self._installing = True
        self.async_write_ha_state()
        try:
            await self.coordinator.async_apply_update()
            await self.coordinator.async_check_updates()
        finally:
            self._installing = False
            self.async_write_ha_state()
