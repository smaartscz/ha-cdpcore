from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.MEDIA_PLAYER, Platform.BUTTON, Platform.SENSOR]


class CDPcoreCoordinator(DataUpdateCoordinator[dict]):
    def __init__(
        self,
        hass: HomeAssistant,
        host: str,
        port: int,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
    ) -> None:
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"
        self.ws_url = f"ws://{host}:{port}/ws"
        self.session = async_get_clientsession(hass)
        self._ws_task: asyncio.Task | None = None
        self._stop_ws = False

        super().__init__(
            hass,
            _LOGGER,
            name=f"CDPcore ({host})",
            update_interval=timedelta(seconds=scan_interval),
        )

    async def _async_update_data(self) -> dict:
        try:
            async with self.session.get(
                f"{self.base_url}/status", timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                resp.raise_for_status()
                return await resp.json()
        except Exception as err:
            raise UpdateFailed(f"Chyba komunikace s CDPcore: {err}") from err

    def start_ws(self) -> None:
        if self._ws_task is None or self._ws_task.done():
            self._stop_ws = False
            self._ws_task = self.hass.async_create_background_task(
                self._ws_loop(), name=f"cdpcore_ws_{self.host}"
            )

    async def stop_ws(self) -> None:
        self._stop_ws = True
        if self._ws_task:
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass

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
        
    async def async_get_tracks(self) -> list[dict]:
        async with self.session.get(
            f"{self.base_url}/tracks", timeout=aiohttp.ClientTimeout(total=5)
        ) as resp:
            resp.raise_for_status()
            return await resp.json()

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    host = entry.options.get(CONF_HOST, entry.data[CONF_HOST])
    port = entry.options.get(CONF_PORT, entry.data[CONF_PORT])
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

    coordinator = CDPcoreCoordinator(hass, host, port, scan_interval)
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