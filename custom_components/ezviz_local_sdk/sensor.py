"""Read-only camera settings and explicitly labelled Wi-Fi scan diagnostics."""

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import EntityCategory

from .entity import CameraEntity
from .event_entity import LocalAlarmSensor

SENSORS = {
    "brightness": ("mdi:brightness-6", None),
    "contrast": ("mdi:contrast", None),
    "sharpness": ("mdi:image-filter-center-focus", None),
    "saturation": ("mdi:palette", None),
    "gain": ("mdi:brightness-7", None),
    "white_balance": ("mdi:white-balance-auto", None),
    "exposure_mode": ("mdi:camera-iris", None),
    "exposure_limit": ("mdi:camera-timer", "µs"),
    "gamma_mode": ("mdi:gamma", None),
    "wdr_mode": ("mdi:brightness-auto", None),
    "wdr_level": ("mdi:brightness-5", None),
    "day_night_mode": ("mdi:theme-light-dark", None),
    "backlight_mode": ("mdi:weather-sunny", None),
    "noise_mode": ("mdi:image-filter-hdr", None),
    "noise_level": ("mdi:image-filter-hdr", None),
    "power_frequency": ("mdi:sine-wave", "Hz"),
    "mirror": ("mdi:flip-horizontal", None),
    "main_fps": ("mdi:filmstrip", "fps"),
    "sub_fps": ("mdi:filmstrip", "fps"),
    "main_gop_seconds": ("mdi:timer-outline", "s"),
    "sub_gop_seconds": ("mdi:timer-outline", "s"),
    "wifi_best_visible_signal": ("mdi:wifi", "%"),
    "firmware": ("mdi:chip", None),
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CameraSettingSensor(entry.runtime_data, key) for key in SENSORS)
    async_add_entities(CameraMetadataSensor(entry.runtime_data, key) for key in ("local_address", "last_sdk_success"))
    async_add_entities(LocalAlarmSensor(entry.runtime_data, key) for key in
                       ("local_alarm_code", "local_alarm_name", "local_alarm_time"))


class CameraSettingSensor(CameraEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_icon, self._attr_native_unit_of_measurement = SENSORS[key]

    @property
    def native_value(self):
        return self.coordinator.data["values"].get(self.key)

    @property
    def extra_state_attributes(self):
        if self.key == "wifi_best_visible_signal":
            return {"matching_access_points": self.coordinator.data.get("wifi_candidates", []),
                    "measurement": "Strongest visible AP with configured SSID; associated AP not identified"}
        return None


class CameraMetadataSensor(CameraEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key):
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        if key == "last_sdk_success":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        else:
            self._attr_icon = "mdi:ip-network"

    @property
    def available(self):
        return True

    @property
    def native_value(self):
        return self.coordinator.client.host if self.key == "local_address" else self.coordinator.last_success
