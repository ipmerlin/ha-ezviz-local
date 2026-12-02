"""Local camera configuration through an isolated Hikvision SDK worker."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .client import CameraAuthenticationError, CameraClient, CameraUnavailable, SdkUnavailable
from .const import CONF_SDK_PATH, DEFAULT_SCAN_INTERVAL, DOMAIN, PLATFORMS
from .controls import SUPPORTED_MODELS, UNSUPPORTED_ENTITY_KEYS
from .migration import migrate_identity
from .events import LocalEventCoordinator

_LOGGER = logging.getLogger(__name__)


class CameraCoordinator(DataUpdateCoordinator):
    """Single poll for all entities; native calls never block HA's event loop."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CameraClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL))
        self.client = client
        self._operation_lock = asyncio.Lock()
        self._device_id = entry.unique_id
        self.last_attempt = None
        self.last_success = None
        self.last_error = None
        self.events = None

    async def _async_update_data(self):
        try:
            async with self._operation_lock:
                self.last_attempt = datetime.now(timezone.utc)
                data = await self.client.async_read()
                if data["device_id"] != self._device_id:
                    raise CameraUnavailable("A different camera is using this address")
                self.last_success = datetime.now(timezone.utc)
                self.last_error = None
                return data
        except CameraAuthenticationError as err:
            self.last_error = "authentication_failed"
            raise ConfigEntryAuthFailed("Camera authentication failed") from err
        except (CameraUnavailable, SdkUnavailable) as err:
            self.last_error = "camera_unavailable" if isinstance(err, CameraUnavailable) else "sdk_unavailable"
            raise UpdateFailed(str(err)) from err

    async def async_write_setting(self, key, value):
        if self.data["model"] not in SUPPORTED_MODELS:
            raise HomeAssistantError("Writing is supported only for validated CV216/CV206 models")
        try:
            async with self._operation_lock:
                self.last_attempt = datetime.now(timezone.utc)
                data = await self.client.async_write(self._device_id, key, value)
                self.last_success = datetime.now(timezone.utc)
                self.last_error = None
                self.async_set_updated_data(data)
        except (CameraUnavailable, SdkUnavailable, ValueError) as err:
            # Never keep an optimistic state after timeout or partial success.
            await self.async_request_refresh()
            raise HomeAssistantError(f"{key}={value}: {err}") from err


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a camera, closing native resources on failed setup."""
    client = CameraClient(entry.data[CONF_HOST], entry.data[CONF_PORT],
                          entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD], entry.data[CONF_SDK_PATH])
    coordinator = CameraCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
        if coordinator.data["device_id"] != entry.unique_id:
            raise ConfigEntryNotReady("A different camera is using this address")
        registry = er.async_get(hass)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if any(entity.domain == domain and entity.unique_id.endswith("_" + key)
                   for domain, key in UNSUPPORTED_ENTITY_KEYS):
                # Keep IDs/history of prototype controls; don't expose false switches.
                if entity.disabled_by is None:
                    registry.async_update_entity(entity.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        entry.runtime_data = coordinator
        coordinator.events = LocalEventCoordinator(hass, entry, coordinator.data)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    except BaseException:
        if coordinator.events:
            await coordinator.events.close()
        await client.async_close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.events.close()
        await entry.runtime_data.client.async_close()
        return True
    return False


async def _async_options_updated(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.version > 2:
        return False
    if entry.version == 2:
        return True
    client = CameraClient(entry.data[CONF_HOST], entry.data[CONF_PORT],
        entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD], entry.data[CONF_SDK_PATH])
    try:
        snapshot = await client.async_read()
        migrate_identity(hass, entry, snapshot["device_id"], er.async_get(hass), dr.async_get(hass))
    except (CameraUnavailable, SdkUnavailable, ValueError):
        _LOGGER.error("Could not migrate camera identity; check camera connectivity and reload integration")
        return False
    finally:
        await client.async_close()
    return True
