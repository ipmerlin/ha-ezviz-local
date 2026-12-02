"""Local event entities share the existing physical camera device."""

import asyncio

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .event_state import ALARM_NAMES


class LocalEventEntity(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, camera, key):
        super().__init__(camera.events)
        self.key = key
        self._attr_translation_key = key
        data = camera.data
        self._attr_unique_id = f"{data['device_id']}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, data["device_id"])})

    @property
    def available(self):
        return self.coordinator.enabled

    @property
    def extra_state_attributes(self):
        return {"source": "local_sdk", "subscription_status": self.coordinator.data.status,
                "sdk_error": self.coordinator.data.sdk_error}


class LocalEventConnection(LocalEventEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, camera):
        super().__init__(camera, "local_event_connection")

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.data.connected


class LocalRecentMotion(LocalEventEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.MOTION
    _attr_entity_category = None

    def __init__(self, camera):
        super().__init__(camera, "local_motion_recent")

    @property
    def available(self):
        return self.coordinator.enabled and self.coordinator.data.connected

    @property
    def is_on(self):
        return self.coordinator.data.motion_recent(asyncio.get_running_loop().time())

    @property
    def extra_state_attributes(self):
        return {**super().extra_state_attributes, "receipt_window_seconds": 30}


class LocalAlarmSensor(LocalEventEntity, SensorEntity):
    def __init__(self, camera, key):
        super().__init__(camera, key)
        if key == "local_alarm_time":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key == "local_alarm_name":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [*ALARM_NAMES.values(), "other_alarm"]
        self._attr_icon = "mdi:alarm-light-outline"

    @property
    def native_value(self):
        field = {"local_alarm_code": "last_event_code", "local_alarm_name": "last_event_name",
                 "local_alarm_time": "last_event_at"}[self.key]
        return getattr(self.coordinator.data, field)
