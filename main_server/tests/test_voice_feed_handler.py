import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.api import voice_feed_handler  # noqa: E402


class _FakeRegistry:
    def __init__(self, transcription="captured voice line"):
        self.transcription = transcription
        self.final_indexes = []
        self.awaited = []

    async def set_final_index(self, session_id, request_id, chunk_index):
        self.final_indexes.append((session_id, request_id, chunk_index))

    async def await_final(self, session_id, request_id, timeout_s):
        self.awaited.append((session_id, request_id, timeout_s))
        return self.transcription


class _FakeAsrClient:
    def __init__(self):
        self.chunks = []

    async def push_chunk(self, **kwargs):
        self.chunks.append(kwargs)


class _FakeVoiceFeedService:
    def __init__(self):
        self.entries = []

    async def upsert_entry(self, **kwargs):
        self.entries.append(kwargs)


class _FakeWebSocket:
    def __init__(self, token, frames):
        self.headers = {"authorization": f"Bearer {token}"} if token is not None else {}
        self._frames = iter(frames)
        self.accepted = False
        self.closed = None
        self.sent = []
        self.app = SimpleNamespace(
            state=SimpleNamespace(
                asr_registry=_FakeRegistry(),
                asr_client=_FakeAsrClient(),
            )
        )

    async def accept(self):
        self.accepted = True

    async def close(self, code, reason):
        self.closed = (code, reason)

    async def receive(self):
        return next(self._frames)

    async def send_json(self, payload):
        self.sent.append(payload)


def _metadata(*, is_final=True):
    return {
        "type": "websocket.receive",
        "text": json.dumps(
            {
                "type": "process_voice_feed",
                "requestId": "line-1",
                "voiceFeedId": "feed-1",
                "timestamp": 1785196800000,
                "data": {
                    "chunkIndex": 2,
                    "isFinal": is_final,
                },
            }
        ),
    }


class VoiceFeedHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_bypass_token(self):
        ws = _FakeWebSocket("wrong", [])

        with patch.object(voice_feed_handler.config, "AUTH_TEST_BYPASS_TOKEN", "secret"):
            await voice_feed_handler.voice_feed_websocket_endpoint(ws)

        self.assertFalse(ws.accepted)
        self.assertEqual(ws.closed, (4401, "Unauthorized"))
        self.assertEqual(ws.sent, [])

    async def test_final_voice_line_is_transcribed_and_logged_without_response(self):
        ws = _FakeWebSocket(
            "secret",
            [
                _metadata(is_final=True),
                {"type": "websocket.receive", "bytes": b"audio"},
                {"type": "websocket.disconnect"},
            ],
        )
        service = _FakeVoiceFeedService()

        with (
            patch.object(voice_feed_handler.config, "AUTH_TEST_BYPASS_TOKEN", "secret"),
            patch.object(voice_feed_handler, "voice_feed_service", service),
        ):
            await voice_feed_handler.voice_feed_websocket_endpoint(ws)

        self.assertTrue(ws.accepted)
        self.assertIsNone(ws.closed)
        self.assertEqual(ws.sent, [])
        self.assertEqual(
            ws.app.state.asr_registry.final_indexes,
            [("voice-feed:feed-1", "line-1", 2)],
        )
        self.assertEqual(len(ws.app.state.asr_client.chunks), 1)
        self.assertEqual(ws.app.state.asr_client.chunks[0]["session_id"], "voice-feed:feed-1")
        self.assertEqual(len(service.entries), 1)
        self.assertEqual(service.entries[0]["voice_feed_id"], "feed-1")
        self.assertEqual(service.entries[0]["request_id"], "line-1")
        self.assertEqual(service.entries[0]["transcription"], "captured voice line")
        self.assertEqual(service.entries[0]["client_timestamp_ms"], 1785196800000)

    async def test_non_final_chunk_does_not_create_database_entry(self):
        ws = _FakeWebSocket(
            "secret",
            [
                _metadata(is_final=False),
                {"type": "websocket.receive", "bytes": b"audio"},
                {"type": "websocket.disconnect"},
            ],
        )
        service = _FakeVoiceFeedService()

        with (
            patch.object(voice_feed_handler.config, "AUTH_TEST_BYPASS_TOKEN", "secret"),
            patch.object(voice_feed_handler, "voice_feed_service", service),
        ):
            await voice_feed_handler.voice_feed_websocket_endpoint(ws)

        self.assertEqual(len(ws.app.state.asr_client.chunks), 1)
        self.assertEqual(ws.app.state.asr_registry.final_indexes, [])
        self.assertEqual(service.entries, [])
        self.assertEqual(ws.sent, [])

    async def test_binary_frame_without_metadata_is_dropped_silently(self):
        ws = _FakeWebSocket(
            "secret",
            [
                {"type": "websocket.receive", "bytes": b"audio"},
                {"type": "websocket.disconnect"},
            ],
        )
        service = _FakeVoiceFeedService()

        with (
            patch.object(voice_feed_handler.config, "AUTH_TEST_BYPASS_TOKEN", "secret"),
            patch.object(voice_feed_handler, "voice_feed_service", service),
        ):
            await voice_feed_handler.voice_feed_websocket_endpoint(ws)

        self.assertEqual(ws.app.state.asr_client.chunks, [])
        self.assertEqual(service.entries, [])
        self.assertEqual(ws.sent, [])


if __name__ == "__main__":
    unittest.main()
