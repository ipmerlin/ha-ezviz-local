"""Diagnostics never include credentials, serials, Wi-Fi names, or SDK blobs."""


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    data = coordinator.data or {}
    return {"model": data.get("model"), "firmware": data.get("firmware"),
            "last_update_success": coordinator.last_update_success,
            "sdk_errors": data.get("errors", {}), "values": data.get("values", {}),
            "local_events": {"enabled": coordinator.events.enabled,
                             "status": coordinator.events.state.status,
                             "sdk_error": coordinator.events.state.sdk_error,
                             "last_alarm_code": coordinator.events.state.last_event_code}}
