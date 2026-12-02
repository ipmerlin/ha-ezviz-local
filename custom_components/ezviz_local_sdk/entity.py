"""Shared device identity and coordinated availability."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class CameraEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, key):
        super().__init__(coordinator)
        self.key = key
        data = coordinator.data
        self._attr_unique_id = f"{data['device_id']}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data["device_id"])}, manufacturer="EZVIZ",
            name=data["name"], model=data["model"], sw_version=data["firmware"],
        )

    @property
    def available(self):
        return super().available and self.coordinator.data["values"].get(self.key) is not None
