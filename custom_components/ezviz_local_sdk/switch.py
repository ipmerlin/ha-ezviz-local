"""Smart IR bit and gamma correction with camera readback."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory

from .controls import SWITCHES
from .entity import CameraControl


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraSwitch(entry.runtime_data, key) for key in SWITCHES)


class CameraSwitch(CameraControl, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key

    @property
    def is_on(self):
        return bool(self.coordinator.data["values"].get(self.key))

    async def async_turn_on(self, **kwargs):
        await self.async_write(1)

    async def async_turn_off(self, **kwargs):
        await self.async_write(0)
