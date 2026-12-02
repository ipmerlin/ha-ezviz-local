"""Repair the pre-v2 serial offset while retaining entity IDs and history."""


def migrate_identity(hass, entry, new_id, entities, devices):
    """Update registry identities in place; retries after interruption are safe."""
    old_id = entry.unique_id
    if any(other.entry_id != entry.entry_id and other.unique_id == new_id
           for other in hass.config_entries.async_entries(entry.domain)):
        raise ValueError("Correct camera identity is already registered")
    if old_id != new_id:
        prefix = old_id + "_"
        for entity in list(entities.entities.values()):
            if entity.config_entry_id == entry.entry_id and entity.unique_id.startswith(prefix):
                # Entity ID (and therefore recorder history) stays unchanged.
                entities.async_update_entity(entity.entity_id,
                    new_unique_id=new_id + entity.unique_id[len(old_id):])
        for device in list(devices.devices.values()):
            if entry.entry_id in device.config_entries and (entry.domain, old_id) in device.identifiers:
                identifiers = (device.identifiers - {(entry.domain, old_id)}) | {(entry.domain, new_id)}
                devices.async_update_device(device.id, new_identifiers=identifiers)
    hass.config_entries.async_update_entry(entry, unique_id=new_id, version=2)
