from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_VOLUME_CONTROL,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VOLUME_CONTROL,
    DOMAIN,
    SYSTEM_INFO_INTERVAL,
    UPDATE_CHECK_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [
    Platform.MEDIA_PLAYER,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.UPDATE,
]


class CDPcoreCoordinator(DataUpdateCoordinator[dict]):
    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        port: int,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
        volume_control: bool = DEFAULT_VOLUME_CONTROL,
    ) -> None:
        self.host = host
        self.port = port
        self.volume_control = volume_control
        self.base_url = f"http://{host}:{port}"
        self.ws_url = f"ws://{host}:{port}/ws"
        self.session = async_get_clientsession(hass)
        self._ws_task: asyncio.Task | None = None
        self._system_task: asyncio.Task | None = None
        self._stop_ws = False
        self.system_info: dict[str, Any] = {}
        self.audio_devices: list[dict[str, Any]] = []
        self.update_info: dict[str, Any] = {}
        self._last_system_fetch: float | None = None
        self._last_update_check: float | None = None

        super().__init__(
            hass,
            _LOGGER,
            name=f"CDPcore ({host})",
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_fetch_json(self, path: str) -> Any:
        async with self.session.get(
            f"{self.base_url}{path}", timeout=aiohttp.ClientTimeout(total=5)
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _async_refresh_system_info(self) -> None:
        results = await asyncio.gather(
            self._async_fetch_json("/system/info"),
            self._async_fetch_json("/devices"),
            return_exceptions=True,
        )
        sys_res, dev_res = results
        if isinstance(sys_res, dict):
            self.system_info = sys_res
        elif isinstance(sys_res, Exception):
            _LOGGER.debug("Nepodařilo se načíst /system/info: %s", sys_res)

        if isinstance(dev_res, list):
            self.audio_devices = dev_res
        elif isinstance(dev_res, Exception):
            _LOGGER.debug("Nepodařilo se načíst /devices: %s", dev_res)

    async def _async_update_data(self) -> dict:
        try:
            status = await self._async_fetch_json("/status")
        except Exception as err:
            raise UpdateFailed(f"Chyba komunikace s CDPcore: {err}") from err

        now = time.monotonic()
        if (
            self._last_system_fetch is None
            or (now - self._last_system_fetch) >= SYSTEM_INFO_INTERVAL
        ):
            await self._async_refresh_system_info()
            self._last_system_fetch = now

        if (
            self._last_update_check is None
            or (now - self._last_update_check) >= UPDATE_CHECK_INTERVAL
        ):
            await self.async_check_updates()

        return status

    def start_ws(self) -> None:
        self._stop_ws = False
        if self._ws_task is None or self._ws_task.done():
            self._ws_task = self.hass.async_create_background_task(
                self._ws_loop(), name=f"cdpcore_ws_{self.host}"
            )
        if self._system_task is None or self._system_task.done():
            self._system_task = self.hass.async_create_background_task(
                self._system_loop(), name=f"cdpcore_sys_{self.host}"
            )

    async def stop_ws(self) -> None:
        self._stop_ws = True
        for task in (self._ws_task, self._system_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    async def _system_loop(self) -> None:
        while not self._stop_ws:
            try:
                await asyncio.sleep(SYSTEM_INFO_INTERVAL)
                if self._stop_ws:
                    break
                await self._async_refresh_system_info()
                self._last_system_fetch = time.monotonic()
                if (
                    self._last_update_check is None
                    or (time.monotonic() - self._last_update_check)
                    >= UPDATE_CHECK_INTERVAL
                ):
                    await self.async_check_updates()
                self.async_update_listeners()
            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.debug(
                    "Chyba při periodické aktualizaci systémových dat: %s", err
                )

    async def _ws_loop(self) -> None:
        while not self._stop_ws:
            try:
                async with self.session.ws_connect(self.ws_url, heartbeat=30) as ws:
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                data = json.loads(msg.data)
                                self.async_set_updated_data(data)
                            except ValueError:
                                pass
                        elif msg.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            break
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(5)

    async def async_command(self, path: str) -> None:
        async with self.session.post(
            f"{self.base_url}{path}", timeout=aiohttp.ClientTimeout(total=5)
        ) as resp:
            resp.raise_for_status()
        await self.async_request_refresh()

    async def async_set_volume(self, volume: int) -> dict | None:
        """Set output volume (0-100); gracefully handle HTTP 501 for bit-perfect DACs."""
        if not self.volume_control:
            _LOGGER.debug("Ovládání hlasitosti je v nastavení integrace vypnuté")
            return None
        async with self.session.post(
            f"{self.base_url}/volume",
            json={"volume": volume},
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status == 501:
                _LOGGER.warning(
                    "CDPcore nepodporuje ovládání hlasitosti pro aktuální výstup (HTTP 501)"
                )
                await self.async_request_refresh()
                return None
            resp.raise_for_status()
            data = await resp.json()
        self.async_set_updated_data(data)
        return data

    async def async_set_mute(self, muted: bool | None = None) -> dict | None:
        """Set or toggle mute state on the backend."""
        if not self.volume_control:
            _LOGGER.debug("Ovládání hlasitosti je v nastavení integrace vypnuté")
            return None
        payload = {"muted": muted} if muted is not None else {}
        async with self.session.post(
            f"{self.base_url}/mute",
            json=payload,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            resp.raise_for_status()
            data = await resp.json()
        self.async_set_updated_data(data)
        return data
        
    async def async_get_tracks(self) -> list[dict]:
        async with self.session.get(
            f"{self.base_url}/tracks", timeout=aiohttp.ClientTimeout(total=5)
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def async_system_action(self, action: str) -> dict | None:
        """Execute a system action (restart_backend, restart_all, reboot, poweroff)."""
        try:
            async with self.session.post(
                f"{self.base_url}/system/action",
                json={"action": action},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                resp.raise_for_status()
                return await resp.json()
        except aiohttp.ClientError as err:
            # Reboot/poweroff/restart may close the connection mid-response
            _LOGGER.debug("Systemová akce '%s' ukončila spojení: %s", action, err)
            return None

    async def async_check_updates(self) -> dict:
        """Check current vs latest release on /system/update/check."""
        try:
            async with self.session.get(
                f"{self.base_url}/system/update/check",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()
            if isinstance(data, dict):
                self.update_info = data
                self._last_update_check = time.monotonic()
            return self.update_info
        except Exception as err:
            _LOGGER.debug("Nepodařilo se načíst /system/update/check: %s", err)
            self._last_update_check = time.monotonic()
            return self.update_info

    async def async_get_update_status(self) -> dict:
        """Fetch ongoing update progress from /system/update/status."""
        async with self.session.get(
            f"{self.base_url}/system/update/status",
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def async_apply_update(self) -> dict:
        """Trigger software update via POST /system/update/apply."""
        async with self.session.post(
            f"{self.base_url}/system/update/apply",
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    host = entry.options.get(CONF_HOST, entry.data[CONF_HOST])
    port = entry.options.get(CONF_PORT, entry.data[CONF_PORT])
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    volume_control = entry.options.get(
        CONF_VOLUME_CONTROL,
        entry.data.get(CONF_VOLUME_CONTROL, DEFAULT_VOLUME_CONTROL),
    )

    coordinator = CDPcoreCoordinator(
        hass, host, port, scan_interval, volume_control=volume_control
    )
    await coordinator.async_config_entry_first_refresh()
    coordinator.start_ws()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: CDPcoreCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.stop_ws()
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def build_device_info(
    coordinator: CDPcoreCoordinator, entry: ConfigEntry
) -> DeviceInfo:
    """Build DeviceInfo enriched with hardware/OS details from /system/info."""
    sys_info = coordinator.system_info or {}
    drive = sys_info.get("drive") or {}
    network = sys_info.get("network") or {}

    connections: set[tuple[str, str]] = set()
    for iface in network.values():
        if isinstance(iface, dict) and iface.get("mac"):
            connections.add((CONNECTION_NETWORK_MAC, iface["mac"]))

    kwargs: dict[str, Any] = {
        "identifiers": {(DOMAIN, entry.entry_id)},
        "name": f"CDPcore ({coordinator.host})",
        "manufacturer": "CDPcore",
        "model": sys_info.get("model") or "Raspberry Pi CD Player",
    }
    if sys_info.get("os"):
        kwargs["sw_version"] = sys_info["os"]
    if drive.get("model"):
        kwargs["hw_version"] = drive["model"]
    if connections:
        kwargs["connections"] = connections

    return DeviceInfo(**kwargs)