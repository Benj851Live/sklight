"""Light entity for one SKLight lantern."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ATTR_WHITE,
    ColorMode,
    LightEntity,
    LightEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, EFFECT_PREFIX, SCENE_COUNT, WHITE_FLOOR
from .device import SKLightDevice, decode_adv

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    device: SKLightDevice = hass.data[DOMAIN][entry.entry_id]
    add([SKLightLight(hass, entry, device)])


class SKLightLight(LightEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.WHITE}
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = [f"{EFFECT_PREFIX}{n}" for n in range(1, SCENE_COUNT + 1)]
    _attr_assumed_state = True

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device: SKLightDevice) -> None:
        self.hass = hass
        self._device = device
        self._attr_unique_id = device.address
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.address)},
            connections={(CONNECTION_BLUETOOTH, device.address)},
            name=entry.title,
            manufacturer="Sky Rich Star (Honeywell)",
            model="BT0312AA0820 SKLight",
        )
        self._attr_color_mode = ColorMode.WHITE
        self._attr_brightness = 255
        self._attr_rgb_color = (255, 255, 255)
        self._attr_is_on = None

    @property
    def available(self) -> bool:
        return bluetooth.async_address_present(self.hass, self._device.address, connectable=True)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        info = bluetooth.async_last_service_info(self.hass, self._device.address, connectable=True)
        attrs: dict[str, Any] = {}
        if info:
            attrs["rssi"] = info.rssi
            attrs["via"] = info.source
            attrs.update({k: v for k, v in decode_adv(info.manufacturer_data).items() if k in ("password", "name")})
        return attrs

    def _sync_from_state(self) -> None:
        s = self._device.state
        if s.is_on is not None:
            self._attr_is_on = s.is_on
        if s.mode == "rgb" and s.rgb:
            self._attr_color_mode, self._attr_rgb_color, self._attr_effect = ColorMode.RGB, s.rgb, None
        elif s.mode == "white" and s.white is not None:
            self._attr_color_mode, self._attr_brightness, self._attr_effect = ColorMode.WHITE, s.white, None
        elif s.mode == "scene" and s.scene:
            self._attr_effect = f"{EFFECT_PREFIX}{s.scene}"

    async def async_turn_on(self, **kwargs: Any) -> None:
        d = self._device
        if ATTR_EFFECT in kwargs:
            await d.set_scene(int(kwargs[ATTR_EFFECT].removeprefix(EFFECT_PREFIX)))
        elif ATTR_WHITE in kwargs:
            await d.set_white(max(WHITE_FLOOR, int(kwargs[ATTR_WHITE])))
        elif ATTR_RGB_COLOR in kwargs or (ATTR_BRIGHTNESS in kwargs and self._attr_color_mode == ColorMode.RGB):
            r, g, b = kwargs.get(ATTR_RGB_COLOR, self._attr_rgb_color)
            scale = kwargs.get(ATTR_BRIGHTNESS, self._attr_brightness or 255) / 255
            self._attr_brightness = int(scale * 255)
            await d.set_rgb(round(r * scale), round(g * scale), round(b * scale))
        elif ATTR_BRIGHTNESS in kwargs:
            await d.set_white(max(WHITE_FLOOR, int(kwargs[ATTR_BRIGHTNESS])))
        elif self._attr_is_on is False or self._attr_is_on is None:
            await d.set_power(True)
        else:
            return
        self._sync_from_state()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._device.set_power(False)
        self._sync_from_state()
        self.async_write_ha_state()
