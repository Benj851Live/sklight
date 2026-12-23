"""Config flow: discover SKLight lanterns over Bluetooth."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_NAME

from .const import ADV_NAME, DOMAIN, MFG_PASSWORD
from .device import decode_adv


def _is_sklight(info: BluetoothServiceInfoBleak) -> bool:
    return info.name == ADV_NAME or MFG_PASSWORD in info.manufacturer_data


def _title(info: BluetoothServiceInfoBleak) -> str:
    adv = decode_adv(info.manufacturer_data)
    label = adv.get("name") or "Lantern"
    return f"SKLight {label} {info.address[-5:].replace(':', '')}"


class SKLightConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        self._pending: BluetoothServiceInfoBleak | None = None

    async def async_step_bluetooth(self, discovery_info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._pending = discovery_info
        self.context["title_placeholders"] = {"name": _title(discovery_info)}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._pending is not None
        if user_input is not None:
            return self._create(self._pending)
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": _title(self._pending), "address": self._pending.address},
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            info = self._discovered[user_input[CONF_ADDRESS]]
            await self.async_set_unique_id(info.address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self._create(info)

        current = self._async_current_ids()
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in current or not _is_sklight(info):
                continue
            self._discovered[info.address] = info
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")
        options = {addr: f"{_title(i)} ({addr}, {i.rssi} dBm)" for addr, i in self._discovered.items()}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(options)}),
        )

    def _create(self, info: BluetoothServiceInfoBleak) -> ConfigFlowResult:
        title = _title(info)
        return self.async_create_entry(title=title, data={CONF_ADDRESS: info.address, CONF_NAME: title})
