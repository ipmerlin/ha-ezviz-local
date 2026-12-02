"""Conservative write allowlist for the hardware-verified CV216 layout."""

import math
import struct

SUPPORTED_MODELS = ("CS-CV216-A0-31WFR", "CS-CV206-B0-31WFR")
# id, minimum, maximum. Native code independently enforces this allowlist.
NUMBERS = {
    "brightness": (1, 0, 100),
    "contrast": (2, 0, 100),
    "sharpness": (3, 0, 100),
    "saturation": (4, 0, 100),
    "gain": (5, 0, 100),
    "exposure_limit": (6, 20, 1000000),
}
SELECTS = {
    "day_night_mode": (7, {"day": 0, "night": 1, "auto": 2}),
    "mirror": (8, {"off": 0, "horizontal": 1, "vertical": 2, "both": 3}),
    "power_frequency": (9, {"50_hz": 50, "60_hz": 60}),
    "wdr_mode": (11, {"off": 0, "on": 1}),
}
SWITCHES = {"smart_ir": 12}
# Hardware tests: both firmwares reject WB changes and silently ignore gamma.
UNSUPPORTED_ENTITY_KEYS = {("select", "white_balance"), ("switch", "gamma_mode")}


def write_payload(device_id: str, key: str, value: int) -> bytes:
    """Reject truncation, unknown fields and cross-device writes before spawning."""
    if len(device_id) != 24 or any(c not in "0123456789abcdef" for c in device_id):
        raise ValueError("Invalid device identity")
    if isinstance(value, bool):
        value = int(value)
    if not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value:
        raise ValueError("Setting requires an integer")
    value = int(value)
    if key in NUMBERS:
        identifier, minimum, maximum = NUMBERS[key]
        valid = minimum <= value <= maximum
    elif key in SELECTS:
        identifier, options = SELECTS[key]
        valid = value in options.values()
    elif key in SWITCHES:
        identifier = SWITCHES[key]
        valid = value in (0, 1)
    else:
        raise ValueError("Setting is not writable")
    if not valid:
        raise ValueError("Setting is outside the supported range")
    return device_id.encode("ascii") + struct.pack("<BI", identifier, value)
