"""Exercise write validation and native failure handling, without camera writes."""

import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import test_client as client_tests
client_module = client_tests.client_module
FakeProcess = client_tests.FakeProcess
from test_protocol import snapshot

controls = sys.modules["ezviz_sdk_test.controls"]


def write_result():
    payload = snapshot()
    device = bytearray(base64.b64decode(payload["configs"]["device"]))
    device[140:164] = b"CS-CV216-A0-31WFR".ljust(24, b"\0")
    payload["configs"]["device"] = base64.b64encode(device).decode()
    payload["write"] = {"verified": True, "changed": True}
    return payload


class ValidationTests(unittest.TestCase):
    def test_rejects_bad_values_and_non_allowlisted_operations(self):
        for key, value in (("brightness", 100.1), ("brightness", float("nan")),
                           ("brightness", 101), ("exposure_limit", 0), ("wifi", 1),
                           ("power_frequency", 55), ("white_balance", 3),
                           ("white_balance", 2), ("gamma_mode", 1), ("wdr_mode", 2)):
            with self.assertRaises(ValueError):
                controls.write_payload("a"*24, key, value)

    @unittest.skipUnless(shutil.which("cc") and sys.platform == "linux", "Linux native compiler required")
    def test_native_preserves_other_fields_and_rejects_failed_verification(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            binary = str(Path(directory)/"native-test")
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(root/"tests/native_write_test.c"), "-ldl", "-o", binary], check=True)
            subprocess.run([binary], check=True, timeout=5)


class WriteTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = client_tests.ProcessTests.asyncSetUp

    async def test_consecutive_writes_wait_for_firmware_settle(self):
        identity = hashlib.sha256(b"TEST01").hexdigest()[:24]
        processes = [FakeProcess(write_result()), FakeProcess(write_result())]
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(side_effect=processes)), patch.object(client_module.asyncio, "sleep", new=AsyncMock()) as sleep:
            await self.client.async_write(identity,"brightness",48)
            await self.client.async_write(identity,"brightness",48)
        sleep.assert_awaited_once()
        self.assertGreater(sleep.await_args.args[0],0)
        self.assertLessEqual(sleep.await_args.args[0],5)

    async def test_disable_during_cooldown_does_not_send_a_queued_write(self):
        self.client._last_write_finished = client_module.asyncio.get_running_loop().time()
        async def disable(_): self.client._closed = True
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock()) as spawn, patch.object(client_module.asyncio, "sleep", new=disable):
            with self.assertRaises(client_module.CameraUnavailable):
                await self.client.async_write("a"*24,"brightness",48)
        spawn.assert_not_awaited()

    async def test_background_read_never_scans_wifi(self):
        process = FakeProcess(snapshot())
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)):
            await self.client.async_read()
        self.assertEqual(process.request[6], 0)

    async def test_write_request_is_stdin_only_and_has_verified_readback(self):
        process = FakeProcess(write_result())
        identity = hashlib.sha256(b"TEST01").hexdigest()[:24]
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
            result = await self.client.async_write(identity, "brightness", 48)
        self.assertEqual(result["values"]["brightness"], 48)
        self.assertEqual(process.request[:4], b"EZV2")
        self.assertEqual(process.request[6], 0)  # no AP scan during writes
        self.assertIn(b"test-secret", process.request)
        self.assertNotIn("test-secret", str(spawn.call_args))

    async def test_clamped_value_is_not_reported_as_success(self):
        process = FakeProcess(write_result())
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaises(client_module.CameraWriteError):
                await self.client.async_write(hashlib.sha256(b"TEST01").hexdigest()[:24], "brightness", 49)

    async def test_missing_native_verification_is_rejected(self):
        process = FakeProcess(snapshot())
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaises(client_module.CameraWriteError):
                await self.client.async_write("a"*24, "brightness", 48)

    async def test_unknown_setting_does_not_spawn_worker(self):
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock()) as spawn:
            with self.assertRaises(ValueError):
                await self.client.async_write("a"*24, "network", 1)
            spawn.assert_not_awaited()

    async def test_set_failure_is_not_reported_as_success(self):
        process = FakeProcess({"protocol": 1, "fatal": "write_set", "sdk_error": 23})
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaises(client_module.CameraWriteError):
                await self.client.async_write("a"*24, "brightness", 48)
