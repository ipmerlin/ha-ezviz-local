"""HA notification coordinator for the optional local SDK alarm channel."""

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timezone

from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .event_client import EventClient
from .event_state import EventState


class LocalEventCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, snapshot):
        super().__init__(hass, logging.getLogger(__name__),
                         config_entry=entry, name="ezviz_local_sdk_events")
        self.state = EventState()
        self.data = replace(self.state)
        self.enabled = entry.options.get("local_events", False)
        self._motion_cancel = None
        data = entry.data
        self._client = EventClient(data["host"], data["port"], data["username"],
                                   data["password"], data["sdk_path"], snapshot["device_id"], self._event)
        if self.enabled:
            self._client.start(lambda coro, name: entry.async_create_background_task(hass, coro, name))

    def _event(self, event):
        if event["kind"] == "heartbeat":
            return
        self.state.apply(event, datetime.now(timezone.utc), asyncio.get_running_loop().time())
        if event["kind"] == "alarm" and event["alarm_type"] == 3 and self.state.connected:
            if self._motion_cancel:
                self._motion_cancel()
            self._motion_cancel = async_call_later(self.hass, 30, self._clear_motion)
        self.async_set_updated_data(replace(self.state))

    def _clear_motion(self, _now):
        self._motion_cancel = None
        self.state.motion_deadline = 0
        self.async_set_updated_data(replace(self.state))

    async def close(self):
        if self._motion_cancel:
            self._motion_cancel()
            self._motion_cancel = None
        await self._client.close()
