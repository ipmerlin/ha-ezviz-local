"""Named choices for the documented image modes."""

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory

from .controls import SELECTS
from .entity import CameraControl


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraSelect(entry.runtime_data, key) for key in SELECTS)


class CameraSelect(CameraControl, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._options = SELECTS[key][1]
        self._attr_options = list(self._options)

    @property
    def current_option(self):
        value = self.coordinator.data["values"].get(self.key)
        return next((option for option, code in self._options.items() if code == value), None)

    async def async_select_option(self, option):
        await self.async_write(self._options[option])
