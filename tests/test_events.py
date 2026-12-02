"""Local events: identity, payload filtering, receipt time and process cleanup."""

import asyncio
from datetime import datetime, timezone
import importlib
import json
import unittest
from unittest.mock import AsyncMock, patch

import test_client

state_module = importlib.import_module("ezviz_sdk_test.event_state")
event_module = importlib.import_module("ezviz_sdk_test.event_client")
IDENTITY = "a" * 24


def packet(value):
    return b"EZVIZ_EVENT " + json.dumps(value).encode() + b"\n"


class EventStateTests(unittest.TestCase):
    def test_motion_window_and_history_survive_disconnect(self):
        state = state_module.EventState()
        now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
        state.apply({"kind": "ready"}, now, 100)
        state.apply({"kind": "alarm", "alarm_type": 3}, now, 101)
        self.assertTrue(state.motion_recent(130.9))
        self.assertFalse(state.motion_recent(131))
        self.assertEqual(state.last_event_name, "motion")
        self.assertEqual(state.last_event_at, now)
        state.apply({"kind": "status", "status": "disconnected"}, now, 105)
        self.assertFalse(state.motion_recent(106))
        self.assertEqual(state.last_event_at, now)
        state.apply({"kind": "ready"}, now, 110)
        self.assertFalse(state.motion_recent(110))

    def test_never_accepts_foreign_identity_or_arbitrary_alarm_data(self):
        with self.assertRaises(ValueError):
            state_module.parse_event(packet({"kind": "ready", "device_id": "b"*24}), IDENTITY)
        value = state_module.parse_event(packet({"kind": "alarm", "command": 16384, "alarm_type": 3,
            "password": "private", "device_timestamp": "2099-01-01"}), IDENTITY)
        self.assertEqual(value, {"kind": "alarm", "alarm_type": 3})
        for code in (-1, 31, True, "3"):
            with self.assertRaises(ValueError):
                state_module.parse_event(packet({"kind": "alarm", "command": 16384, "alarm_type": code}), IDENTITY)
        with self.assertRaises(ValueError):
            state_module.parse_event(b"x"*4097, IDENTITY)
        self.assertIsNone(state_module.parse_event(b"vendor-private-text", IDENTITY))

    def test_events_before_ready_are_not_a_motion_claim(self):
        state = state_module.EventState()
        state.apply({"kind": "alarm", "alarm_type": 3}, datetime.now(timezone.utc), 0)
        self.assertIsNone(state.last_event_code)
        self.assertFalse(state.motion_recent(1))


class Input:
    def __init__(self):
        self.data = b""
        self.closed = False
    def write(self, data):
        self.data += data
    async def drain(self):
        pass
    def close(self):
        self.closed = True


class Process:
    def __init__(self):
        self.stdin = Input()
        self.stdout = asyncio.StreamReader()
        self.returncode = None
        self.terminated = self.killed = False
    def terminate(self):
        self.terminated = True
        self.returncode = 0
    def kill(self):
        self.killed = True
        self.returncode = -9
    async def wait(self):
        return self.returncode


class EventClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_cancels_listener_and_credentials_only_use_stdin(self):
        events = []
        ready = asyncio.Event()
        def callback(event):
            events.append(event)
            if event["kind"] == "ready":
                ready.set()
        process = Process()
        process.stdout.feed_data(packet({"kind": "ready", "device_id": IDENTITY}))
        client = event_module.EventClient("192.0.2.1",8000,"user","test-secret","/sdk/lib",IDENTITY,callback)
        with patch.object(event_module, "reader_command", return_value=["/reader","/sdk/lib"]), patch.object(
                event_module.asyncio,"create_subprocess_exec",new=AsyncMock(return_value=process)) as spawn:
            client.start(lambda coro,name: asyncio.create_task(coro,name=name))
            await asyncio.wait_for(ready.wait(),1)
            await client.close()
        self.assertTrue(process.terminated)
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdin.data.startswith(b"EZV3"))
        self.assertTrue(process.stdin.data.endswith(IDENTITY.encode()))
        self.assertIn(b"test-secret",process.stdin.data)
        self.assertNotIn("test-secret",str(spawn.call_args))
        self.assertEqual(client._connection,("",0,"",""))
        self.assertEqual(events[-1],{"kind":"status","status":"stopped"})
        await client.close()

    async def test_unsupported_subscription_is_terminal_without_retry(self):
        events=[]
        process=Process()
        process.stdout.feed_data(b'EZVIZ_RESULT {"fatal":"events_unsupported","sdk_error":23}\n')
        client=event_module.EventClient("192.0.2.1",8000,"user","test-secret","/sdk/lib",IDENTITY,events.append)
        with patch.object(event_module,"reader_command",return_value=["/reader","/sdk/lib"]), patch.object(
                event_module.asyncio,"create_subprocess_exec",new=AsyncMock(return_value=process)) as spawn:
            await asyncio.wait_for(client._run(),1)
        self.assertEqual(spawn.await_count,1)
        self.assertEqual(events[-1],{"kind":"status","status":"events_unsupported","sdk_error":23})
        self.assertTrue(process.terminated)
        await client.close()
