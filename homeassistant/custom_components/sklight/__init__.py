"""SKLight lanterns - Honeywell / Sky Rich Star Bluetooth wall lights."""

from __future__ import annotations

import logging

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .device import SKLightDevice

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.LIGHT]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    address = entry.data[CONF_ADDRESS]
    device = SKLightDevice(address, entry.data.get(CONF_NAME) or entry.title)
    device.ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if device.ble_device is None:
        raise ConfigEntryNotReady(f"SKLight {address} not seen by any Bluetooth radio yet")

    @callback
    def _seen(info: bluetooth.BluetoothServiceInfoBleak, _change) -> None:
        device.ble_device = info.device

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _seen,
            {"address": address, "connectable": True},
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = device
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return ok
