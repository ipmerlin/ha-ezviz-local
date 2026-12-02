"""Diagnostics never include credentials, serials, Wi-Fi names, or SDK blobs."""


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    data = coordinator.data or {}
    return {"model": data.get("model"), "firmware": data.get("firmware"),
            "last_update_success": coordinator.last_update_success,
            "sdk_errors": data.get("errors", {}), "values": data.get("values", {})}
