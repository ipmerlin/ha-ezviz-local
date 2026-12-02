"""Meaningful SDK boundary tests: units, AP ambiguity, corruption, and secrets."""

import base64
import importlib.util
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sdk_protocol", ROOT / "custom_components/ezviz_local_sdk/protocol.py")
protocol = importlib.util.module_from_spec(spec)
spec.loader.exec_module(protocol)


def encoded(data):
    return base64.b64encode(data).decode()


def snapshot():
    device = bytearray(180)
    struct.pack_into("<II", device, 36, 1, 1)
    device[44:50] = b"TEST01"
    device[140:145] = b"CV216"
    struct.pack_into("<I", device, 92, 0x05010008)
    image = bytearray(152)
    image[4:8] = bytes([48, 48, 50, 48])
    image[28] = 1
    struct.pack_into("<I", image, 32, 40000)
    compression = bytearray(116)
    struct.pack_into("<I", compression, 12, 14)
    struct.pack_into("<H", compression, 16, 15)
    struct.pack_into("<I", compression, 96, 10)
    struct.pack_into("<H", compression, 100, 10)
    wifi = bytearray(148)
    wifi[108:112] = b"test"
    aps = bytearray(1048)
    struct.pack_into("<I", aps, 4, 3)
    for i, (ssid, channel, strength) in enumerate(((b"test", 3, 92), (b"test", 9, 32), (b"other", 11, 99))):
        offset = 8 + i * 52
        aps[offset:offset+len(ssid)] = ssid
        struct.pack_into("<II", aps, offset+40, channel, strength)
    status = bytearray(256)
    status[4] = 1
    return {"protocol": 1, "configs": {"device": encoded(device), "image": encoded(image),
        "compression": encoded(compression), "wifi": encoded(wifi), "wifi_status": encoded(status),
        "wifi_aps": encoded(aps)}, "errors": {}}


class DecoderTests(unittest.TestCase):
    def test_two_cameras_with_same_dvr_id_have_distinct_stable_identity(self):
        import hashlib
        first = snapshot()
        other = snapshot()
        device = bytearray(base64.b64decode(other["configs"]["device"]))
        device[44:50] = b"TEST02"
        other["configs"]["device"] = encoded(device)
        self.assertEqual(protocol.decode_snapshot(first)["device_id"], hashlib.sha256(b"TEST01").hexdigest()[:24])
        self.assertNotEqual(protocol.decode_snapshot(first)["device_id"], protocol.decode_snapshot(other)["device_id"])

    def test_known_camera_layout_and_units(self):
        data = protocol.decode_snapshot(snapshot())
        self.assertEqual(data["firmware"], "5.1.8")
        self.assertEqual(data["values"]["brightness"], 48)
        self.assertEqual(data["values"]["exposure_limit"], 40000)
        self.assertEqual(data["values"]["main_gop_seconds"], 1)
        self.assertEqual(data["values"]["sub_gop_seconds"], 1)
        self.assertTrue(data["values"]["wifi_connected"])

    def test_same_ssid_does_not_identify_associated_ap(self):
        data = protocol.decode_snapshot(snapshot())
        self.assertEqual(data["values"]["wifi_best_visible_signal"], 92)
        self.assertEqual(data["wifi_candidates"], [{"channel": 3, "signal": 92}, {"channel": 9, "signal": 32}])
        self.assertNotIn("wifi_rssi", data["values"])
        self.assertNotIn("associated_channel", data)

    def test_unsupported_image_remains_unavailable(self):
        data = snapshot()
        del data["configs"]["image"]
        data["errors"]["image"] = 23
        decoded = protocol.decode_snapshot(data)
        self.assertNotIn("brightness", decoded["values"])
        self.assertEqual(decoded["errors"]["image"], 23)

    def test_refuses_untrimmed_wifi_secret_region(self):
        data = snapshot()
        wifi = base64.b64decode(data["configs"]["wifi"]) + b"SECRET_WIFI_PASSWORD"
        data["configs"]["wifi"] = encoded(wifi)
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_snapshot(data)

    def test_corrupt_access_point_count(self):
        data = snapshot()
        aps = bytearray(base64.b64decode(data["configs"]["wifi_aps"]))
        struct.pack_into("<I", aps, 4, 21)
        data["configs"]["wifi_aps"] = encoded(aps)
        with self.assertRaises(protocol.ProtocolError):
            protocol.decode_snapshot(data)

    def test_corrupt_base64_and_short_buffer(self):
        for malformed in ("!!bad!!", encoded(b"short")):
            data = snapshot()
            data["configs"]["compression"] = malformed
            with self.assertRaises(protocol.ProtocolError):
                protocol.decode_snapshot(data)

    def test_no_serial_or_keys_in_decoded_state(self):
        data = protocol.decode_snapshot(snapshot())
        self.assertNotIn("TEST01", str(data))
        self.assertEqual(len(data["device_id"]), 24)

    def test_unknown_full_rate_is_not_assumed_pal(self):
        data = snapshot()
        compression = bytearray(base64.b64decode(data["configs"]["compression"]))
        struct.pack_into("<I", compression, 12, 0)
        data["configs"]["compression"] = encoded(compression)
        self.assertIsNone(protocol.decode_snapshot(data)["values"]["main_gop_seconds"])


if __name__ == "__main__":
    unittest.main()
