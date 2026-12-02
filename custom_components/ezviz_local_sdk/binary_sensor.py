"""Wi-Fi connectivity and Smart IR readback."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import CameraEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraStatus(entry.runtime_data, key) for key in ("wifi_connected", "smart_ir"))


class CameraStatus(CameraEntity, BinarySensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        if key == "wifi_connected":
            self._attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
        else:
            self._attr_icon = "mdi:brightness-auto"

    @property
    def is_on(self):
        return self.coordinator.data["values"].get(self.key)
