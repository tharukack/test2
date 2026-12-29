import asyncio
import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
import wave

import httpx
import pytest

from app.api import websocket_handler
from app.services.google_tts_client import GOOGLE_TTS_URL, GoogleSynthesisError, GoogleTTSClient
from app.services.pocket_client import PocketClient


def wav_response(pcm, sample_rate=24_000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        audio.writeframes(pcm)
    return httpx.Response(200, json={"audioContent": base64.b64encode(buffer.getvalue()).decode()})


def test_google_synthesizes_with_the_app_voice_and_sends_pcm_chunks():
    pcm = b"\x01\x02" * 2500
    played = []

    def synthesize(request):
        assert str(request.url) == f"{GOOGLE_TTS_URL}/v1beta1/text:synthesize"
        assert request.method == "POST"
        assert request.headers["x-goog-api-key"] == "test-key"
        assert json.loads(request.content) == {
            "input": {"text": "Hello there."},
            "voice": {"languageCode": "en-AU", "name": "en-AU-Chirp3-HD-Gacrux"},
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": 24_000,
                "effectsProfileId": ["handset-class-device"],
                "pitch": 0.0,
                "speakingRate": 1.0,
            },
        }
        return wav_response(pcm)

    async def play(chunk):
        played.append(chunk)

    async def run():
        async with httpx.AsyncClient(base_url=GOOGLE_TTS_URL, transport=httpx.MockTransport(synthesize)) as http:
            await GoogleTTSClient(http, "test-key").synthesize("Hello there.", play)

    asyncio.run(run())
    assert [len(chunk) for chunk in played] == [3840, 1160]
    assert b"".join(played) == pcm


@pytest.mark.parametrize("synthesize", [
    lambda _: wav_response(b"\x00\x00", sample_rate=16_000),
    lambda _: httpx.Response(200, json={"audioContent": "not base64!"}),
    lambda _: httpx.Response(403, json={"error": {"message": "API key rejected"}}),
])
def test_google_does_not_play_invalid_or_failed_responses(synthesize):
    play = AsyncMock()

    async def run():
        async with httpx.AsyncClient(base_url=GOOGLE_TTS_URL, transport=httpx.MockTransport(synthesize)) as http:
            with pytest.raises(GoogleSynthesisError):
                await GoogleTTSClient(http, "test-key").synthesize("Hello there.", play)

    asyncio.run(run())
    play.assert_not_awaited()


@pytest.mark.parametrize(("backend", "provider", "base_url", "label"), [
    ("pocket", PocketClient, "http://pocket.test:8090", "Pocket TTS"),
    ("kokoro", PocketClient, "http://pocket.test:8090", "Kokoro · af_heart"),
    ("google", GoogleTTSClient, GOOGLE_TTS_URL, "Google TTS · en-AU-Chirp3-HD-Gacrux"),
])
def test_voice_session_uses_configured_tts(monkeypatch, backend, provider, base_url, label):
    monkeypatch.setattr(websocket_handler.config, "TTS_BACKEND", backend)
    monkeypatch.setattr(websocket_handler.config, "KOKORO_TTS_VOICE", "af_heart")
    monkeypatch.setattr(websocket_handler.config, "POCKET_TTS_URL", "http://pocket.test:8090")
    monkeypatch.setattr(websocket_handler.config, "GOOGLE_TTS_API_KEY", "test-key")
    run = AsyncMock()

    def voice_session(ws, realtime, tts, *args, tts_label, **kwargs):
        assert type(tts) is provider
        assert str(tts.http.base_url).rstrip("/") == base_url
        assert tts_label == label
        if isinstance(tts, GoogleTTSClient):
            assert tts.api_key == "test-key"
        return SimpleNamespace(run=run)

    monkeypatch.setattr(websocket_handler, "VoiceSession", voice_session)
    ws = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(silero=None)))

    asyncio.run(websocket_handler.run_voice(ws, None, None, {}, None, None, dashboard_test=True))

    run.assert_awaited_once()
