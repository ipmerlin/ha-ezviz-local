"""Isolated, optional SDK alarm receiver with bounded restart and shutdown."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from .client import build_request, reader_command
from .event_state import parse_event


class EventClient:
    def __init__(self, host, port, username, password, sdk_path, identity, callback):
        self._connection = (host, port, username, password)
        self._sdk_path = Path(sdk_path)
        self._identity, self._callback = identity, callback
        self._process = None
        self._closed = False
        self._task = None

    def start(self, create_task):
        self._task = create_task(self._run(), "EZVIZ local alarms")

    async def _stop_process(self):
        process, self._process = self._process, None
        if process is not None and process.returncode is None:
            try:
                process.terminate()
                await asyncio.wait_for(process.wait(), 10)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass

    async def _run(self):
        delay = 30
        try:
            while not self._closed:
                terminal = False
                self._callback({"kind": "status", "status": "connecting"})
                try:
                    loop = asyncio.get_running_loop()
                    helper = Path(__file__).parent / "bin" / "ezviz-sdk-reader"
                    command = await loop.run_in_executor(None, reader_command, self._sdk_path, helper)
                    environment = os.environ.copy()
                    environment["LD_LIBRARY_PATH"] = os.pathsep.join((str(self._sdk_path), str(self._sdk_path / "HCNetSDKCom")))
                    self._process = await asyncio.create_subprocess_exec(
                        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL, env=environment, limit=8192)
                    request = build_request(*self._connection, False)
                    request = b"EZV3" + request[4:] + self._identity.encode("ascii")
                    self._process.stdin.write(request)
                    await self._process.stdin.drain()
                    self._process.stdin.close()
                    request = b""
                    while not self._closed:
                        line = await asyncio.wait_for(self._process.stdout.readline(), 45)
                        if not line:
                            break
                        event = parse_event(line, self._identity)
                        if event is None:
                            continue
                        if event["kind"] == "fatal":
                            reason, code = event["reason"], event["sdk_error"]
                            terminal = reason in ("events_identity", "events_unsupported", "load", "symbols", "init") or code in (1, 26)
                            self._callback({"kind": "status", "status": reason, "sdk_error": code})
                            break
                        if event["kind"] == "disconnected":
                            self._callback({"kind": "status", "status": "disconnected", "sdk_error": event["sdk_error"]})
                            break
                        if event["kind"] == "ready":
                            delay = 30
                        self._callback(event)
                except asyncio.CancelledError:
                    raise
                except (ValueError, KeyError, TypeError):
                    terminal = True
                    self._callback({"kind": "status", "status": "invalid_event"})
                except Exception:
                    # Exception strings/SDK output may contain private vendor data.
                    self._callback({"kind": "status", "status": "reader_failed"})
                finally:
                    await self._stop_process()
                if self._closed or terminal:
                    break
                self._callback({"kind": "status", "status": "reconnecting"})
                await asyncio.sleep(delay)
                delay = min(delay * 2, 300)
        finally:
            await self._stop_process()

    async def close(self):
        self._closed = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._stop_process()
        self._connection = ("", 0, "", "")
        self._callback({"kind": "status", "status": "stopped"})
