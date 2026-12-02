"""Run the native SDK reader in an isolated process, never inside HA."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import platform
import stat
import struct
from typing import Any

from .protocol import ProtocolError, decode_snapshot
from .controls import SUPPORTED_MODELS, write_payload

MARKER = b"EZVIZ_RESULT "


class SdkUnavailable(Exception):
    """The official SDK/runtime has not been installed or is incompatible."""


class CameraUnavailable(Exception):
    """Camera communication failed."""


class CameraAuthenticationError(CameraUnavailable):
    """The camera rejected the supplied credentials."""


class CameraWriteError(CameraUnavailable):
    """Write was rejected or could not be verified; refresh actual state."""


def build_request(host: str, port: int, username: str, password: str, scan: bool) -> bytes:
    """Binary stdin request: credentials never appear in argv or environment."""
    if not 1 <= port <= 65535:
        raise ValueError("Invalid SDK port")
    fields = [host.encode(), username.encode(), password.encode()]
    if any(not field or b"\0" in field for field in fields):
        raise ValueError("Empty or invalid connection field")
    if len(fields[0]) >= 129 or any(len(field) >= 64 for field in fields[1:]):
        raise ValueError("SDK connection field too long")
    return b"EZV1" + struct.pack("<HB", port, scan) + b"".join(
        struct.pack("<H", len(field)) + field for field in fields
    )


def reader_command(sdk_path: Path, helper_path: Path) -> list[str]:
    """Use a private glibc runtime on HAOS/musl, without system modifications."""
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise SdkUnavailable("This development build requires Linux x86-64")
    sdk_path = sdk_path.resolve()
    if not (sdk_path / "libhcnetsdk.so").is_file() or not helper_path.is_file():
        raise SdkUnavailable("Official SDK or compiled reader is missing")
    # ZIP extraction may drop the executable bit even when Git recorded it.
    if not os.access(helper_path, os.X_OK):
        helper_path.chmod(helper_path.stat().st_mode | stat.S_IXUSR)
    runtime = sdk_path.parent / "runtime"
    loader = runtime / "ld-linux-x86-64.so.2"
    if loader.is_file():
        libraries = os.pathsep.join((str(runtime), str(sdk_path), str(sdk_path / "HCNetSDKCom")))
        return [str(loader), "--library-path", libraries, str(helper_path), str(sdk_path)]
    if platform.libc_ver()[0] != "glibc":
        raise SdkUnavailable("Private glibc runtime is required on Home Assistant OS")
    return [str(helper_path), str(sdk_path)]


class CameraClient:
    """One camera; calls are serialized and bounded by a hard process timeout."""

    def __init__(self, host: str, port: int, username: str, password: str, sdk_path: str) -> None:
        self.host, self.port = host, port
        self._username, self._password = username, password
        self._sdk_path = Path(sdk_path)
        self._helper_path = Path(__file__).parent / "bin" / "ezviz-sdk-reader"
        self._lock = asyncio.Lock()
        self._process: asyncio.subprocess.Process | None = None
        self._closed = False
        self._ap_cache: str | None = None
        self._last_scan = 0.0
        self._ssid: str | None = None
        self._last_write_finished = 0.0

    async def async_read(self) -> dict[str, Any]:
        return await self._async_exchange()

    async def async_write(self, device_id: str, key: str, value: int) -> dict[str, Any]:
        payload = write_payload(device_id, key, value)
        fresh = await self._async_exchange(payload)
        if fresh["device_id"] != device_id or fresh["model"] not in SUPPORTED_MODELS or fresh["values"].get(key) != value:
            raise CameraWriteError("Camera write readback did not match; actual settings may have changed")
        return fresh

    async def _async_exchange(self, write: bytes | None = None) -> dict[str, Any]:
        async with self._lock:
            if self._closed:
                raise CameraUnavailable("Reader is closed")
            loop = asyncio.get_running_loop()
            if write is not None and self._last_write_finished:
                # Old camera firmware can stall its A/V services under bursts.
                # Keep the event loop responsive while serializing user actions.
                delay = self._last_write_finished + 5 - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                if self._closed:
                    raise CameraUnavailable("Reader is closed")
            # stat, resolve and libc detection can touch disk; keep them off HA's loop.
            command = await loop.run_in_executor(None, reader_command, self._sdk_path, self._helper_path)
            # GET 305 actively scans Wi-Fi and may disrupt old camera firmware.
            # Background polling and image writes must never initiate a scan.
            scan = False
            request = build_request(self.host, self.port, self._username, self._password, scan)
            if write is not None:
                request = b"EZV2" + request[4:] + write
            environment = os.environ.copy()
            # Avoid process-wide linker changes to Home Assistant.
            environment["LD_LIBRARY_PATH"] = os.pathsep.join((str(self._sdk_path), str(self._sdk_path / "HCNetSDKCom")))
            try:
                self._process = await asyncio.create_subprocess_exec(
                    *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env=environment,
                )
                output, _ = await asyncio.wait_for(self._process.communicate(request), timeout=45)
            except asyncio.TimeoutError as err:
                raise CameraUnavailable("SDK operation timed out; refresh camera state") from err
            except OSError as err:
                raise SdkUnavailable("SDK reader could not start") from err
            finally:
                request = b""
                if self._process is not None:
                    if self._process.returncode is None:
                        try:
                            self._process.kill()
                        except ProcessLookupError:
                            pass
                        await self._process.wait()
                    self._process = None
                if write is not None:
                    self._last_write_finished = loop.time()
            # SDK stdout is not logged: vendor components may emit unsolicited text.
            lines = [line[len(MARKER):] for line in output.splitlines() if line.startswith(MARKER)]
            if not lines or len(lines[-1]) > 20000:
                raise SdkUnavailable("SDK reader returned no valid result")
            try:
                payload = json.loads(lines[-1])
                if not isinstance(payload, dict):
                    raise ProtocolError("Invalid reader response")
                if payload.get("fatal"):
                    code = payload.get("sdk_error")
                    if code in (1, 26):
                        raise CameraAuthenticationError("Camera authentication failed")
                    if payload["fatal"] in ("load", "symbols", "init"):
                        raise SdkUnavailable("SDK initialization failed")
                    if write is not None:
                        raise CameraWriteError(f"Camera write failed ({payload['fatal']}, SDK {code}); refresh actual settings")
                    raise CameraUnavailable("Camera read failed")
                if write is not None and payload.get("write", {}).get("verified") is not True:
                    raise CameraWriteError("Camera write was not verified")
                configs = payload.get("configs", {})
                fresh = decode_snapshot(payload)
                if fresh.get("ssid") != self._ssid:
                    self._ap_cache = None
                    self._ssid = fresh.get("ssid")
                if "wifi_aps" in configs:
                    self._ap_cache = configs["wifi_aps"]
                    self._last_scan = loop.time()
                elif self._ap_cache:
                    configs["wifi_aps"] = self._ap_cache
                    fresh = decode_snapshot(payload)
                return fresh
            except (ValueError, KeyError, TypeError) as err:
                raise CameraUnavailable("Invalid camera response") from err

    async def async_close(self) -> None:
        self._closed = True
        if self._process is not None and self._process.returncode is None:
            try:
                self._process.kill()
            except ProcessLookupError:
                pass
        async with self._lock:
            self._password = ""
