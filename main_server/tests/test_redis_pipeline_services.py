import json
import sys
import types
import unittest
import uuid
from collections import defaultdict
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda: None)

try:
    import fastapi  # noqa: F401
except ModuleNotFoundError:
    sys.modules["fastapi"] = types.SimpleNamespace(WebSocket=object)

try:
    import starlette.websockets  # noqa: F401
except ModuleNotFoundError:
    sys.modules.setdefault("starlette", types.ModuleType("starlette"))
    sys.modules["starlette.websockets"] = types.SimpleNamespace(
        WebSocketState=types.SimpleNamespace(DISCONNECTED="DISCONNECTED")
    )

from app.services.chat_history_manager import ChatHistoryManager  # noqa: E402
from app.services.session.bugsy_session import BugsySession  # noqa: E402
from app.services.session.session_service import SESSION_TIMEOUT_SECONDS, SessionManager  # noqa: E402


class _FakePipeline:
    def __init__(self, redis):
        self.redis = redis
        self.commands = []

    def rpush(self, key, *values):
        self.commands.append(("rpush", key, values))
        return self

    def ltrim(self, key, start, end):
        self.commands.append(("ltrim", key, start, end))
        return self

    def expire(self, key, seconds):
        self.commands.append(("expire", key, seconds))
        return self

    def delete(self, key):
        self.commands.append(("delete", key))
        return self

    def hset(self, key, mapping):
        self.commands.append(("hset", key, mapping))
        return self

    def hdel(self, key, *fields):
        self.commands.append(("hdel", key, fields))
        return self

    async def execute(self):
        self.redis.pipeline_calls.append(list(self.commands))
        for command in self.commands:
            op = command[0]
            if op == "rpush":
                _, key, values = command
                self.redis.lists[key].extend(values)
            elif op == "ltrim":
                _, key, start, end = command
                items = self.redis.lists[key]
                stop = None if end == -1 else end + 1
                self.redis.lists[key] = items[start:stop]
            elif op == "expire":
                _, key, seconds = command
                self.redis.expirations.append((key, seconds))
            elif op == "delete":
                _, key = command
                self.redis.lists.pop(key, None)
                self.redis.hashes.pop(key, None)
            elif op == "hset":
                _, key, mapping = command
                self.redis.hashes[key].update(mapping)
            elif op == "hdel":
                _, key, fields = command
                for field in fields:
                    self.redis.hashes[key].pop(field, None)
        return []


class _FakeRedis:
    def __init__(self):
        self.lists = defaultdict(list)
        self.hashes = defaultdict(dict)
        self.expirations = []
        self.pipeline_calls = []
        self.pipeline_transactions = []

    def pipeline(self, *, transaction=True):
        self.pipeline_transactions.append(transaction)
        return _FakePipeline(self)

    async def lrange(self, key, start, end):
        items = self.lists[key]
        stop = None if end == -1 else end + 1
        return items[start:stop]

    async def scan(self, cursor=0, match=None, count=None):
        keys = list(self.hashes.keys())
        if match and match.endswith("*"):
            prefix = match[:-1]
            keys = [key for key in keys if key.startswith(prefix)]
        return 0, keys

    async def hget(self, key, field):
        return self.hashes[key].get(field)


class ChatHistoryPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_temp_append_uses_single_pipeline(self):
        redis = _FakeRedis()
        manager = ChatHistoryManager(max_history=2, ttl_seconds=30)
        manager.set_client(redis)
        session = BugsySession(patientId="patient-1", sessionId=str(uuid.uuid4()))

        await manager.add_user_message_temp(session, "hello")

        temp_key = "bugsy:history_temp:patient-1"
        self.assertEqual(redis.pipeline_transactions, [False])
        self.assertEqual(len(redis.pipeline_calls), 1)
        commands = redis.pipeline_calls[0]
        self.assertEqual([command[0] for command in commands], ["rpush", "expire"])
        self.assertEqual(commands[0][1], temp_key)
        self.assertEqual(commands[1], ("expire", temp_key, 30))

    async def test_committed_append_uses_pipeline_with_trim(self):
        redis = _FakeRedis()
        manager = ChatHistoryManager(max_history=2, ttl_seconds=30)
        manager.set_client(redis)
        session = BugsySession(patientId="patient-1", sessionId=str(uuid.uuid4()))

        await manager.add_assistant_message(session, "reply")

        history_key = "bugsy:history:patient-1"
        self.assertEqual(len(redis.pipeline_calls), 1)
        commands = redis.pipeline_calls[0]
        self.assertEqual([command[0] for command in commands], ["rpush", "ltrim", "expire"])
        self.assertEqual(commands[0][1], history_key)
        self.assertEqual(commands[1], ("ltrim", history_key, -2, -1))
        self.assertEqual(commands[2], ("expire", history_key, 30))

    async def test_add_to_history_from_temp_pipelines_commit_and_delete(self):
        redis = _FakeRedis()
        manager = ChatHistoryManager(max_history=2, ttl_seconds=30)
        manager.set_client(redis)
        session = BugsySession(patientId="patient-1", sessionId=str(uuid.uuid4()))
        temp_key = "bugsy:history_temp:patient-1"
        history_key = "bugsy:history:patient-1"
        payload = json.dumps({
            "message_id": str(uuid.uuid4()),
            "session_id": session.sessionId,
            "turn_id": None,
            "role": "user",
            "content": "hello",
            "synced_with_hb": False,
        })
        redis.lists[temp_key].append(payload)

        await manager.add_to_history_from_temp(session)

        self.assertEqual(len(redis.pipeline_calls), 1)
        commands = redis.pipeline_calls[0]
        self.assertEqual([command[0] for command in commands], ["rpush", "ltrim", "expire", "delete"])
        self.assertEqual(commands[0], ("rpush", history_key, (payload,)))
        self.assertEqual(commands[1], ("ltrim", history_key, -2, -1))
        self.assertEqual(commands[2], ("expire", history_key, 30))
        self.assertEqual(commands[3], ("delete", temp_key))
        self.assertEqual(redis.lists[history_key], [payload])
        self.assertNotIn(temp_key, redis.lists)


class SessionPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_session_uses_single_pipeline(self):
        redis = _FakeRedis()
        manager = SessionManager()
        manager.set_client(redis)
        session = BugsySession(patientId="patient-1", sessionId=str(uuid.uuid4()))

        await manager.save_session(session)

        key = "bugsy:session:patient-1"
        self.assertEqual(redis.pipeline_transactions, [False])
        self.assertEqual(len(redis.pipeline_calls), 1)
        commands = redis.pipeline_calls[0]
        self.assertEqual([command[0] for command in commands], ["hset", "expire"])
        self.assertEqual(commands[0][1], key)
        self.assertIn("patientId", commands[0][2])
        self.assertEqual(commands[1], ("expire", key, SESSION_TIMEOUT_SECONDS))

    async def test_update_fields_uses_single_pipeline_with_delete_and_expire(self):
        redis = _FakeRedis()
        manager = SessionManager()
        manager.set_client(redis)

        await manager.update_fields(
            "patient-1",
            {
                "lastTranscription": "hello",
                "lastRequestId": None,
            },
        )

        key = "bugsy:session:patient-1"
        self.assertEqual(len(redis.pipeline_calls), 1)
        commands = redis.pipeline_calls[0]
        self.assertEqual([command[0] for command in commands], ["hset", "hdel", "expire"])
        self.assertEqual(commands[0][1], key)
        self.assertIn("lastTranscription", commands[0][2])
        self.assertIn("lastActive", commands[0][2])
        self.assertEqual(commands[1], ("hdel", key, ("lastRequestId",)))
        self.assertEqual(commands[2], ("expire", key, SESSION_TIMEOUT_SECONDS))

    async def test_active_session_ids_reads_session_hashes(self):
        redis = _FakeRedis()
        manager = SessionManager()
        manager.set_client(redis)
        session_id = str(uuid.uuid4())
        redis.hashes["bugsy:session:patient-1"]["sessionId"] = session_id
        redis.hashes["other:key"]["sessionId"] = str(uuid.uuid4())

        self.assertEqual(await manager.active_session_ids(), {session_id})


if __name__ == "__main__":
    unittest.main()
