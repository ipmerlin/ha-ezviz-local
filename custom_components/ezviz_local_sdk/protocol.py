"""Decode only documented, non-secret SDK configuration fields.

Kept independent of HA so SDK layouts and failure handling can be tested offline.
Wi-Fi keys are never returned by the native reader.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import struct
from typing import Any


class ProtocolError(ValueError):
    """The SDK reader returned an invalid response."""


def _text(data: bytes, offset: int, length: int) -> str:
    return data[offset : offset + length].split(b"\0", 1)[0].decode("utf-8", "replace")


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _blob(configs: dict[str, Any], key: str, minimum: int, maximum: int) -> bytes | None:
    item = configs.get(key)
    if item is None:
        return None
    if not isinstance(item, str) or len(item) > maximum * 2:
        raise ProtocolError("Invalid SDK configuration encoding")
    try:
        data = base64.b64decode(item, validate=True)
    except (ValueError, binascii.Error) as err:
        raise ProtocolError("Invalid SDK configuration encoding") from err
    if not minimum <= len(data) <= maximum:
        raise ProtocolError("Unexpected SDK configuration size")
    return data


FPS_CODES = {0: 25, 1: 0.0625, 2: 0.125, 3: 0.25, 4: 0.5, 5: 1,
             6: 2, 7: 4, 8: 8, 9: 16, 10: 10, 11: 12, 12: 6,
             13: 20, 14: 15, 15: 18, 16: 22, 17: 25, 18: 30, 26: 5}


def decode_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Decode known structures, retaining unsupported fields as unavailable."""
    configs = payload.get("configs")
    if not isinstance(configs, dict) or payload.get("protocol") != 1:
        raise ProtocolError("Unsupported SDK reader response")
    result: dict[str, Any] = {"values": {}, "errors": {}}
    values = result["values"]
    errors = payload.get("errors", {})
    if not isinstance(errors, dict):
        raise ProtocolError("Invalid SDK error map")
    result["errors"] = {str(k): int(v) for k, v in errors.items()}

    device = _blob(configs, "device", 164, 180)
    if device is None:
        raise ProtocolError("Device identity unavailable")
    # dwDVRID and dwRecycleRecord occupy bytes 36..43, before the serial.
    serial = device[44:92].split(b"\0", 1)[0]
    if not serial:
        raise ProtocolError("Device serial number unavailable")
    result["device_id"] = hashlib.sha256(serial).hexdigest()[:24]
    result["name"] = _text(device, 4, 32) or "EZVIZ Camera"
    result["model"] = _text(device, 140, 24)
    version = _u32(device, 92)
    result["firmware"] = f"{version >> 24}.{(version >> 16) & 255}.{version & 65535}"
    values["firmware"] = result["firmware"]

    image = _blob(configs, "image", 152, 152)
    if image is not None:
        for key, offset in {"brightness": 4, "contrast": 5, "sharpness": 6,
                            "saturation": 7, "gain": 12, "white_balance": 20,
                            "exposure_mode": 28, "gamma_mode": 44, "wdr_mode": 52,
                            "wdr_level": 53, "day_night_mode": 72,
                            "backlight_mode": 84, "noise_mode": 108,
                            "noise_level": 109, "mirror": 118}.items():
            values[key] = image[offset]
        values["exposure_limit"] = _u32(image, 32)
        values["power_frequency"] = {0: 50, 1: 60}.get(image[116])
        # Smart IR prevents IR overexposure; this does not report lamp on/off.
        values["smart_ir"] = bool(image[9] & 1)

    compression = _blob(configs, "compression", 116, 116)
    if compression is not None:
        for name, offset in (("main", 4), ("sub", 88)):
            code = _u32(compression, offset + 8)
            # Code 0 is full rate and depends on video standard. Don't assume 25.
            fps = FPS_CODES.get(code) if code else None
            iframe = struct.unpack_from("<H", compression, offset + 12)[0]
            values[f"{name}_fps"] = fps
            values[f"{name}_gop_frames"] = iframe
            values[f"{name}_gop_seconds"] = round(iframe / fps, 3) if fps else None

    wifi = _blob(configs, "wifi", 148, 148)
    if wifi is not None:
        result["ssid"] = _text(wifi, 108, 32)
    status = _blob(configs, "wifi_status", 256, 256)
    if status is not None:
        values["wifi_connected"] = {1: True, 2: False, 3: False}.get(status[4])

    aps = _blob(configs, "wifi_aps", 8, 1048)
    if aps is not None:
        count = _u32(aps, 4)
        if count > 20 or len(aps) < 8 + count * 52:
            raise ProtocolError("Invalid access point count")
        candidates = []
        for index in range(count):
            offset = 8 + index * 52
            if result.get("ssid") and _text(aps, offset, 32) == result["ssid"]:
                strength = _u32(aps, offset + 44)
                if 0 <= strength <= 100:
                    candidates.append({"channel": _u32(aps, offset + 40), "signal": strength})
        result["wifi_candidates"] = candidates
        # SDK list does not identify the associated BSSID. Never label this RSSI.
        values["wifi_best_visible_signal"] = max((x["signal"] for x in candidates), default=None)
    return result
