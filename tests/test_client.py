"""Exercise the process boundary without loading HA or vendor native libraries."""

import asyncio
import base64
import importlib
import json
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from test_protocol import snapshot

package = types.ModuleType("ezviz_sdk_test")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "custom_components/ezviz_local_sdk")]
sys.modules[package.__name__] = package
client_module = importlib.import_module("ezviz_sdk_test.client")


class FakeProcess:
    def __init__(self, payload, returncode=0):
        self.payload = payload
        self.returncode = returncode
        self.request = None
        self.killed = False

    async def communicate(self, request):
        self.request = request
        return b"EZVIZ_RESULT " + json.dumps(self.payload).encode() + b"\n", None

    def kill(self):
        self.killed = True
        self.returncode = -9

    async def wait(self):
        return self.returncode


class RequestTests(unittest.TestCase):
    def test_credentials_are_length_delimited_utf8(self):
        request = client_module.build_request("192.0.2.1", 8000, "admin", "a b\"c", True)
        self.assertEqual(request[:4], b"EZV1")
        self.assertEqual(struct.unpack_from("<HB", request, 4), (8000, 1))
        offset, fields = 7, []
        for _ in range(3):
            length = struct.unpack_from("<H", request, offset)[0]
            offset += 2
            fields.append(request[offset:offset+length].decode())
            offset += length
        self.assertEqual(fields, ["192.0.2.1", "admin", "a b\"c"])

    def test_rejects_fields_that_sdk_would_truncate(self):
        for password in ("", "a"*64, "a\0b"):
            with self.assertRaises(ValueError):
                client_module.build_request("192.0.2.1", 8000, "admin", password, False)


class ProcessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = client_module.CameraClient("192.0.2.1", 8000, "test-user", "test-secret", "/sdk/lib")
        self.command_patch = patch.object(client_module, "reader_command", return_value=["/reader", "/sdk/lib"])
        self.command_patch.start()
        self.addCleanup(self.command_patch.stop)
        self.addAsyncCleanup(self.client.async_close)

    async def test_password_only_enters_stdin(self):
        process = FakeProcess(snapshot())
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
            result = await self.client.async_read()
        self.assertEqual(result["values"]["main_gop_seconds"], 1)
        self.assertIn(b"test-secret", process.request)
        self.assertNotIn("test-secret", str(spawn.call_args))

    async def test_bad_password_requests_reauth(self):
        process = FakeProcess({"protocol": 1, "fatal": "login", "sdk_error": 1}, returncode=1)
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaises(client_module.CameraAuthenticationError):
                await self.client.async_read()

    async def test_timeout_kills_reader(self):
        process = FakeProcess(snapshot(), returncode=None)
        async def timeout(communicate, timeout):
            communicate.close()
            raise asyncio.TimeoutError
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(return_value=process)), patch.object(client_module.asyncio, "wait_for", new=timeout):
            with self.assertRaises(client_module.CameraUnavailable):
                await self.client.async_read()
        self.assertTrue(process.killed)

    async def test_wifi_cache_is_not_reused_for_another_ssid(self):
        first = FakeProcess(snapshot())
        second_data = snapshot()
        del second_data["configs"]["wifi_aps"]
        wifi = bytearray(base64.b64decode(second_data["configs"]["wifi"]))
        wifi[108:112] = b"next"
        second_data["configs"]["wifi"] = base64.b64encode(wifi).decode()
        second = FakeProcess(second_data)
        with patch.object(client_module.asyncio, "create_subprocess_exec", new=AsyncMock(side_effect=[first, second])):
            await self.client.async_read()
            result = await self.client.async_read()
        self.assertNotIn("wifi_best_visible_signal", result["values"])


if __name__ == "__main__":
    unittest.main()
