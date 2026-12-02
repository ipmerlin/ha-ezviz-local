"""Local, read-only camera configuration through Hikvision's SDK."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import CameraAuthenticationError, CameraClient, CameraUnavailable, SdkUnavailable
from .const import CONF_SDK_PATH, DEFAULT_SCAN_INTERVAL, DOMAIN, PLATFORMS

_LOGGER = logging.getLogger(__name__)


class CameraCoordinator(DataUpdateCoordinator):
    """Single poll for all entities; native calls never block HA's event loop."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: CameraClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL))
        self.client = client

    async def _async_update_data(self):
        try:
            return await self.client.async_read()
        except CameraAuthenticationError as err:
            raise ConfigEntryAuthFailed("Camera authentication failed") from err
        except (CameraUnavailable, SdkUnavailable) as err:
            raise UpdateFailed(str(err)) from err


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a camera, closing native resources on failed setup."""
    client = CameraClient(entry.data[CONF_HOST], entry.data[CONF_PORT],
                          entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD], entry.data[CONF_SDK_PATH])
    coordinator = CameraCoordinator(hass, entry, client)
    try:
        await coordinator.async_config_entry_first_refresh()
        if coordinator.data["device_id"] != entry.unique_id:
            raise ConfigEntryNotReady("A different camera is using this address")
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await client.async_close()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.client.async_close()
        return True
    return False
