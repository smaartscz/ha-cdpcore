from __future__ import annotations

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_VOLUME_CONTROL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VOLUME_CONTROL,
    DOMAIN,
)


async def _validate_connection(hass, host: str, port: int) -> bool:
    """Ověří, že na adrese běží CDPcore API."""
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            f"http://{host}:{port}/health",
            timeout=aiohttp.ClientTimeout(total=4),
        ) as resp:
            if resp.status != 200:
                return False
            data = await resp.json()
            return data.get("status") == "ok" and "version" in data
    except Exception:
        return False


class CDPcoreConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovered_host: str | None = None
        self._discovered_port: int = DEFAULT_PORT

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> CDPcoreOptionsFlow:
        return CDPcoreOptionsFlow(config_entry)

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]

            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()

            if await _validate_connection(self.hass, host, port):
                return self.async_create_entry(
                    title=f"CDPcore ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_VOLUME_CONTROL: user_input.get(
                            CONF_VOLUME_CONTROL, DEFAULT_VOLUME_CONTROL
                        ),
                    },
                )
            errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default="cd-prehravac.local"): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
                vol.Optional(
                    CONF_VOLUME_CONTROL, default=DEFAULT_VOLUME_CONTROL
                ): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo):
        """Automatické zachycení mDNS služby z Avahi."""
        host = discovery_info.host.rstrip(".")
        port = discovery_info.port or DEFAULT_PORT
        service_name = discovery_info.name.lower()

        if "cdpcore" not in service_name and "cd-prehravac" not in host.lower():
            return self.async_abort(reason="not_cdpcore")

        await self.async_set_unique_id(f"{host}:{port}")
        self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})

        if not await _validate_connection(self.hass, host, port):
            return self.async_abort(reason="not_cdpcore")

        self._discovered_host = host
        self._discovered_port = port
        self.context["title_placeholders"] = {"name": f"CDPcore ({host})"}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(self, user_input=None):
        """Potvrzovací dialog v HA UI po objevení zařízení."""
        assert self._discovered_host is not None

        if user_input is not None:
            return self.async_create_entry(
                title=f"CDPcore ({self._discovered_host})",
                data={
                    CONF_HOST: self._discovered_host,
                    CONF_PORT: self._discovered_port,
                    CONF_VOLUME_CONTROL: user_input.get(
                        CONF_VOLUME_CONTROL, DEFAULT_VOLUME_CONTROL
                    ),
                },
            )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_VOLUME_CONTROL, default=DEFAULT_VOLUME_CONTROL
                ): bool,
            }
        )
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=schema,
            description_placeholders={
                "host": self._discovered_host,
                "port": str(self._discovered_port),
            },
        )


class CDPcoreOptionsFlow(config_entries.OptionsFlow):
    """Úprava nastavení integrace přes tlačítko Konfigurovat v HA UI."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(self, user_input=None):
        errors = {}
        current_host = self._config_entry.options.get(
            CONF_HOST, self._config_entry.data[CONF_HOST]
        )
        current_port = self._config_entry.options.get(
            CONF_PORT, self._config_entry.data[CONF_PORT]
        )
        current_interval = self._config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        current_volume_control = self._config_entry.options.get(
            CONF_VOLUME_CONTROL,
            self._config_entry.data.get(CONF_VOLUME_CONTROL, DEFAULT_VOLUME_CONTROL),
        )

        if user_input is not None:
            new_host = user_input[CONF_HOST].strip()
            new_port = user_input[CONF_PORT]
            new_interval = user_input[CONF_SCAN_INTERVAL]
            new_volume_control = user_input.get(
                CONF_VOLUME_CONTROL, DEFAULT_VOLUME_CONTROL
            )

            if await _validate_connection(self.hass, new_host, new_port):
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_HOST: new_host,
                        CONF_PORT: new_port,
                        CONF_SCAN_INTERVAL: new_interval,
                        CONF_VOLUME_CONTROL: new_volume_control,
                    },
                )
            errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=current_host): str,
                vol.Required(CONF_PORT, default=current_port): int,
                vol.Required(CONF_SCAN_INTERVAL, default=current_interval): vol.All(
                    int, vol.Range(min=1, max=30)
                ),
                vol.Optional(
                    CONF_VOLUME_CONTROL, default=current_volume_control
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)