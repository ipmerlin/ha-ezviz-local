"""Bounded SDK event parsing and receipt-time state, independent of HA."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json

ALARM_NAMES = {0: "alarm_input", 1: "disk_full", 2: "video_lost", 3: "motion",
               4: "disk_unformatted", 5: "disk_error", 6: "tampering",
               7: "video_standard", 8: "illegal_operation", 9: "video_exception",
               10: "record_exception", 19: "audio_lost", 29: "battery_low", 30: "sd_missing"}


def parse_event(line: bytes, identity: str) -> dict | None:
    if len(line) > 4096:
        raise ValueError("Oversized event")
    if line.startswith(b"EZVIZ_RESULT "):
        value = json.loads(line[13:])
        if not isinstance(value, dict):
            raise ValueError("Invalid SDK result")
        error = value.get("sdk_error", 0)
        if type(error) is not int:
            raise ValueError("Invalid SDK error")
        # Never pass arbitrary strings or vendor payloads into HA diagnostics.
        reason = value.get("fatal")
        return {"kind": "fatal", "sdk_error": error,
                "reason": reason if reason in ("login", "events_identity", "events_unsupported", "load", "symbols", "init") else "reader_failed"}
    if not line.startswith(b"EZVIZ_EVENT "):
        return None
    value = json.loads(line[12:])
    if not isinstance(value, dict):
        raise ValueError("Invalid event")
    kind = value.get("kind")
    if kind == "ready":
        if value.get("device_id") != identity:
            raise ValueError("Camera identity mismatch")
        return {"kind": "ready"}
    if kind == "heartbeat":
        return {"kind": kind}
    if kind == "disconnected":
        code = value.get("sdk_error", 0)
        if type(code) is not int:
            raise ValueError("Invalid disconnect code")
        return {"kind": kind, "sdk_error": code}
    if kind == "alarm":
        code = value.get("alarm_type")
        if value.get("command") != 16384 or type(code) is not int or not 0 <= code <= 30:
            raise ValueError("Invalid alarm")
        return {"kind": kind, "alarm_type": code}
    raise ValueError("Unknown event")


@dataclass
class EventState:
    connected: bool = False
    status: str = "disabled"
    sdk_error: int | None = None
    last_event_code: int | None = None
    last_event_name: str | None = None
    last_event_at: datetime | None = None
    motion_deadline: float = 0.0

    def apply(self, event: dict, now: datetime, monotonic: float) -> None:
        kind = event["kind"]
        if kind == "ready":
            self.connected, self.status, self.sdk_error = True, "connected", None
        elif kind == "status":
            self.connected, self.status = False, event["status"]
            self.sdk_error = event.get("sdk_error")
            self.motion_deadline = 0
        elif kind == "alarm" and self.connected:
            code = event["alarm_type"]
            self.last_event_code = code
            self.last_event_name = ALARM_NAMES.get(code, "other_alarm")
            self.last_event_at = now
            if code == 3:
                self.motion_deadline = monotonic + 30

    def motion_recent(self, monotonic: float) -> bool:
        return self.connected and monotonic < self.motion_deadline
