"""Identity repair must preserve HA entity IDs, device ID and unrelated entries."""

import importlib
from types import SimpleNamespace as NS
import unittest

import test_client
migration = importlib.import_module("ezviz_sdk_test.migration")


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.entry = NS(entry_id="camera-entry", domain="ezviz_local_sdk", unique_id="old", version=1)
        self.other = NS(entry_id="other-entry", unique_id="unrelated")
        self.entity = NS(entity_id="number.vorota_brightness", config_entry_id="camera-entry", unique_id="old_brightness")
        self.unrelated = NS(entity_id="sensor.other", config_entry_id="other-entry", unique_id="old_brightness")
        self.device = NS(id="keep-device-id", config_entries={"camera-entry"}, identifiers={('ezviz_local_sdk', 'old'), ('another', 'keep')})
        def update_entry(entry, **kwargs):
            for key, value in kwargs.items(): setattr(entry,key,value)
        def update_entity(entity_id, new_unique_id):
            self.assertEqual(entity_id, self.entity.entity_id)
            self.entity.unique_id = new_unique_id
        def update_device(device_id, new_identifiers):
            self.assertEqual(device_id, self.device.id)
            self.device.identifiers = new_identifiers
        self.hass = NS(config_entries=NS(async_entries=lambda _: [self.entry,self.other], async_update_entry=update_entry))
        self.entities = NS(entities={'one':self.entity,'other':self.unrelated}, async_update_entity=update_entity)
        self.devices = NS(devices={'one':self.device}, async_update_device=update_device)

    def test_retains_entity_id_history_device_id_and_other_identifiers(self):
        migration.migrate_identity(self.hass,self.entry,'correct',self.entities,self.devices)
        self.assertEqual(self.entity.unique_id,'correct_brightness')
        self.assertEqual(self.entity.entity_id,'number.vorota_brightness')
        self.assertEqual(self.device.id,'keep-device-id')
        self.assertEqual(self.device.identifiers,{('ezviz_local_sdk','correct'),('another','keep')})
        self.assertEqual(self.unrelated.unique_id,'old_brightness')
        self.assertEqual((self.entry.unique_id,self.entry.version),('correct',2))

    def test_retry_after_partial_registry_migration_is_idempotent(self):
        self.entity.unique_id='correct_brightness'
        self.device.identifiers={('ezviz_local_sdk','correct')}
        migration.migrate_identity(self.hass,self.entry,'correct',self.entities,self.devices)
        self.assertEqual(self.entity.unique_id,'correct_brightness')
        self.assertEqual(self.entry.version,2)

    def test_collision_does_not_mutate_any_registry(self):
        self.other.unique_id='correct'
        with self.assertRaises(ValueError):
            migration.migrate_identity(self.hass,self.entry,'correct',self.entities,self.devices)
        self.assertEqual(self.entry.version,1)
        self.assertEqual(self.entity.unique_id,'old_brightness')
