"""Verified image controls; expose actual readback, never optimistic values."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory

from .controls import NUMBERS
from .entity import CameraControl


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraNumber(entry.runtime_data, key) for key in NUMBERS)


class CameraNumber(CameraControl, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_step = 1

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        _, self._attr_native_min_value, self._attr_native_max_value = NUMBERS[key]
        if key == "exposure_limit":
            self._attr_native_unit_of_measurement = "µs"

    @property
    def native_value(self):
        return self.coordinator.data["values"].get(self.key)

    async def async_set_native_value(self, value):
        await self.async_write(value)
