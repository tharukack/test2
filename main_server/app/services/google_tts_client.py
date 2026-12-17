"""Google Cloud speech synthesis for the mobile PCM playback protocol."""

import base64
import io
import logging
import wave

import httpx


log = logging.getLogger(__name__)
GOOGLE_TTS_URL = "https://texttospeech.googleapis.com"
GOOGLE_TTS_VOICE = "en-AU-Chirp3-HD-Gacrux"
SAMPLE_RATE = 24_000
FRAME_BYTES = 3840  # 80 ms of 24 kHz mono PCM16


class GoogleSynthesisError(RuntimeError):
    pass


class GoogleTTSClient:
    def __init__(self, http: httpx.AsyncClient, api_key: str):
        self.http = http
        self.api_key = api_key

    async def synthesize(self, text, play):
        response = await self.http.post(
            "/v1beta1/text:synthesize",
            headers={"x-goog-api-key": self.api_key},
            json={
                "input": {"text": text},
                "voice": {"languageCode": "en-AU", "name": GOOGLE_TTS_VOICE},
                "audioConfig": {
                    "audioEncoding": "LINEAR16",
                    "sampleRateHertz": SAMPLE_RATE,
                    "effectsProfileId": ["handset-class-device"],
                    "pitch": 0.0,
                    "speakingRate": 1.0,
                },
            },
        )
        if not response.is_success:
            log.warning("Google TTS request failed status=%d", response.status_code)
            raise GoogleSynthesisError("Google TTS request failed")

        try:
            wav = base64.b64decode(response.json()["audioContent"], validate=True)
            with wave.open(io.BytesIO(wav)) as audio:
                if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, SAMPLE_RATE):
                    raise GoogleSynthesisError("Google TTS returned an unexpected audio format")
                frame_count = audio.getnframes()
                pcm = audio.readframes(frame_count)
                if not pcm or len(pcm) != frame_count * 2:
                    raise GoogleSynthesisError("Google TTS returned incomplete audio")
        except (EOFError, KeyError, TypeError, ValueError, wave.Error) as error:
            raise GoogleSynthesisError("Google TTS returned invalid audio") from error

        for offset in range(0, len(pcm), FRAME_BYTES):
            await play(pcm[offset:offset + FRAME_BYTES])
