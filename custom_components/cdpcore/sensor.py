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
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import CDPcoreCoordinator, build_device_info
from .const import DOMAIN


@dataclass(frozen=True, kw_only=True)
class CDPcoreSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any], dict[str, Any], list[dict[str, Any]]], Any]
    attrs_fn: (
        Callable[
            [dict[str, Any], dict[str, Any], list[dict[str, Any]]],
            dict[str, Any] | None,
        ]
        | None
    ) = None


def _alsa_attrs(
    status: dict[str, Any],
    _sys_info: dict[str, Any],
    devices: list[dict[str, Any]],
) -> dict[str, Any] | None:
    attrs: dict[str, Any] = {}
    if status.get("audio_state"):
        attrs["audio_state"] = status["audio_state"]
    alsa_id = status.get("alsa_device")
    for dev in devices:
        if dev.get("id") == alsa_id:
            if dev.get("name"):
                attrs["device_name"] = dev["name"]
            if dev.get("card_id"):
                attrs["card_id"] = dev["card_id"]
            if "is_usb" in dev:
                attrs["is_usb"] = dev["is_usb"]
            if dev.get("usb_id"):
                attrs["usb_id"] = dev["usb_id"]
            break
    return attrs or None


def _cpu_load_attrs(
    _status: dict[str, Any],
    sys_info: dict[str, Any],
    _devices: list[dict[str, Any]],
) -> dict[str, Any] | None:
    attrs: dict[str, Any] = {}
    load = sys_info.get("load")
    if isinstance(load, list) and len(load) >= 3:
        attrs["load_1m"] = load[0]
        attrs["load_5m"] = load[1]
        attrs["load_15m"] = load[2]
    if sys_info.get("cpu_count") is not None:
        attrs["cpu_count"] = sys_info["cpu_count"]
    return attrs or None


def _memory_attrs(
    _status: dict[str, Any],
    sys_info: dict[str, Any],
    _devices: list[dict[str, Any]],
) -> dict[str, Any] | None:
    mem = sys_info.get("memory") or {}
    if not mem:
        return None
    attrs: dict[str, Any] = {}
    if mem.get("used") is not None:
        attrs["used_mb"] = round(mem["used"] / (1024**2), 1)
    if mem.get("total") is not None:
        attrs["total_gb"] = round(mem["total"] / (1024**3), 2)
    return attrs or None


def _disk_attrs(
    _status: dict[str, Any],
    sys_info: dict[str, Any],
    _devices: list[dict[str, Any]],
) -> dict[str, Any] | None:
    disk = sys_info.get("disk") or {}
    if not disk:
        return None
    attrs: dict[str, Any] = {}
    if disk.get("used") is not None:
        attrs["used_gb"] = round(disk["used"] / (1024**3), 2)
    if disk.get("free") is not None:
        attrs["free_gb"] = round(disk["free"] / (1024**3), 2)
    if disk.get("total") is not None:
        attrs["total_gb"] = round(disk["total"] / (1024**3), 2)
    return attrs or None


SENSORS: tuple[CDPcoreSensorDescription, ...] = (
    CDPcoreSensorDescription(
        key="drive_state",
        name="Stav mechaniky",
        device_class=SensorDeviceClass.ENUM,
        options=["idle", "loaded", "playing", "paused"],
        icon="mdi:disc",
        value_fn=lambda status, _sys, _dev: status.get("state", "idle"),
    ),
    CDPcoreSensorDescription(
        key="tracks_total",
        name="Počet skladeb",
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:playlist-music",
        value_fn=lambda status, _sys, _dev: status.get("tracks_total", 0),
    ),
    CDPcoreSensorDescription(
        key="c2_frames",
        name="C2 chyby čtení",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:disc-alert",
        value_fn=lambda status, _sys, _dev: status.get("c2_frames", 0),
    ),
    CDPcoreSensorDescription(
        key="alsa_device",
        name="Zvukový výstup",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:audio-video",
        value_fn=lambda status, _sys, _dev: status.get("alsa_device") or "unknown",
        attrs_fn=_alsa_attrs,
    ),
    CDPcoreSensorDescription(
        key="cpu_temp",
        name="Teplota CPU",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _status, sys_info, _dev: sys_info.get("cpu_temp"),
    ),
    CDPcoreSensorDescription(
        key="cpu_load",
        name="Vytížení CPU",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:cpu-64-bit",
        value_fn=lambda _status, sys_info, _dev: sys_info.get("load_pct"),
        attrs_fn=_cpu_load_attrs,
    ),
    CDPcoreSensorDescription(
        key="memory_usage",
        name="Využití RAM",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:memory",
        value_fn=lambda _status, sys_info, _dev: (sys_info.get("memory") or {}).get(
            "pct"
        ),
        attrs_fn=_memory_attrs,
    ),
    CDPcoreSensorDescription(
        key="disk_usage",
        name="Využití disku",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:harddisk",
        value_fn=lambda _status, sys_info, _dev: (sys_info.get("disk") or {}).get(
            "pct"
        ),
        attrs_fn=_disk_attrs,
    ),
    CDPcoreSensorDescription(
        key="uptime",
        name="Doba běhu",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:timer-outline",
        value_fn=lambda _status, sys_info, _dev: (
            round(sys_info["uptime_sec"])
            if sys_info.get("uptime_sec") is not None
            else None
        ),
        attrs_fn=lambda _status, sys_info, _dev: (
            {"formatted": sys_info["uptime"]} if sys_info.get("uptime") else None
        ),
    ),
    CDPcoreSensorDescription(
        key="drive_speed",
        name="Rychlost čtení mechaniky",
        native_unit_of_measurement="×",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:disc-player",
        value_fn=lambda _status, sys_info, _dev: (sys_info.get("drive") or {}).get(
            "speed_measured"
        ),
        attrs_fn=lambda _status, sys_info, _dev: (
            {
                "model": (sys_info.get("drive") or {}).get("model"),
                "speed_control": (sys_info.get("drive") or {}).get("speed_control"),
            }
            if sys_info.get("drive")
            else None
        ),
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
        self._attr_device_info = build_device_info(coordinator, entry)

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(
            self.coordinator.data or {},
            self.coordinator.system_info or {},
            self.coordinator.audio_devices or [],
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(
            self.coordinator.data or {},
            self.coordinator.system_info or {},
            self.coordinator.audio_devices or [],
        )