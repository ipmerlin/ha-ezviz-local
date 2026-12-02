"""Wi-Fi connectivity and Smart IR readback."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory

from .entity import CameraEntity
from .event_entity import LocalEventConnection, LocalRecentMotion


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraStatus(entry.runtime_data, key) for key in ("wifi_connected", "smart_ir"))
    async_add_entities([SdkConnection(entry.runtime_data), LocalEventConnection(entry.runtime_data),
                        LocalRecentMotion(entry.runtime_data)])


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


class SdkConnection(CameraEntity, BinarySensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator):
        super().__init__(coordinator, "sdk_connected")
        self._attr_translation_key = "sdk_connected"

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self):
        return {"last_attempt": self.coordinator.last_attempt, "last_success": self.coordinator.last_success,
                "error_category": self.coordinator.last_error, "measurement": "last_sdk_poll"}
