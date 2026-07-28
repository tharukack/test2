import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import secrets

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import Config
from app.models.voice_feed_model import VoiceFeedMessage
from app.services.voice_feed_service import VoiceFeedService


logger = logging.getLogger(__name__)
router = APIRouter()
config = Config()
voice_feed_service = VoiceFeedService()


@dataclass(frozen=True)
class PendingVoiceFeedAudio:
    message: VoiceFeedMessage
    received_at: datetime


def _extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None

    scheme, _, credentials = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None
    return credentials.strip()


def _has_valid_bypass_token(ws: WebSocket) -> bool:
    expected = (config.AUTH_TEST_BYPASS_TOKEN or "").strip()
    supplied = _extract_bearer_token(ws.headers.get("authorization"))
    return bool(expected and supplied and secrets.compare_digest(supplied, expected))


def _asr_session_id(voice_feed_id: str) -> str:
    return f"voice-feed:{voice_feed_id}"


async def _transcribe_and_log(
    *,
    app,
    pending: PendingVoiceFeedAudio,
) -> None:
    message = pending.message
    voice_feed_id = message.voiceFeedId.strip()
    request_id = message.requestId.strip()
    asr_session_id = _asr_session_id(voice_feed_id)

    try:
        transcription = await app.state.asr_registry.await_final(
            asr_session_id,
            request_id,
            timeout_s=config.ASR_TIMEOUT_S,
        )
        await voice_feed_service.upsert_entry(
            voice_feed_id=voice_feed_id,
            request_id=request_id,
            transcription=transcription,
            client_timestamp_ms=message.timestamp,
            received_at=pending.received_at,
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "Voice feed transcription or persistence failed voice_feed_id=%s request_id=%s",
            voice_feed_id,
            request_id,
        )


@router.websocket("/ws/voice-feed")
async def voice_feed_websocket_endpoint(ws: WebSocket):
    if not _has_valid_bypass_token(ws):
        await ws.close(code=4401, reason="Unauthorized")
        return

    await ws.accept()

    pending_audio: PendingVoiceFeedAudio | None = None
    processing_tasks: set[asyncio.Task] = set()

    try:
        while True:
            frame = await ws.receive()

            if frame.get("type") == "websocket.disconnect":
                break

            text = frame.get("text")
            if text is not None:
                try:
                    payload = json.loads(text)
                    message = VoiceFeedMessage(**payload)
                    message.voiceFeedId = message.voiceFeedId.strip()
                    message.requestId = message.requestId.strip()
                    if not message.voiceFeedId or not message.requestId:
                        raise ValueError("voiceFeedId and requestId must not be blank")
                except Exception:
                    logger.warning("Dropping invalid process_voice_feed metadata", exc_info=True)
                    pending_audio = None
                    continue

                if pending_audio is not None:
                    logger.warning(
                        "Replacing voice feed metadata before its binary frame voice_feed_id=%s request_id=%s",
                        pending_audio.message.voiceFeedId,
                        pending_audio.message.requestId,
                    )
                pending_audio = PendingVoiceFeedAudio(
                    message=message,
                    received_at=datetime.now(timezone.utc),
                )
                continue

            audio_bytes = frame.get("bytes")
            if audio_bytes is not None:
                if pending_audio is None:
                    logger.warning("Dropping voice feed audio bytes without metadata")
                    continue

                current = pending_audio
                pending_audio = None
                message = current.message
                asr_session_id = _asr_session_id(message.voiceFeedId)

                if message.data.isFinal:
                    await ws.app.state.asr_registry.set_final_index(
                        asr_session_id,
                        message.requestId,
                        message.data.chunkIndex,
                    )

                await ws.app.state.asr_client.push_chunk(
                    session_id=asr_session_id,
                    utterance_id=message.requestId,
                    chunk_index=message.data.chunkIndex,
                    is_final=message.data.isFinal,
                    audio_bytes_wav_or_pcm=audio_bytes,
                )

                if message.data.isFinal:
                    task = asyncio.create_task(
                        _transcribe_and_log(app=ws.app, pending=current)
                    )
                    processing_tasks.add(task)
                    task.add_done_callback(processing_tasks.discard)
                continue

            logger.warning("Dropping unknown voice feed websocket frame")
    except WebSocketDisconnect:
        pass
    finally:
        if processing_tasks:
            await asyncio.gather(*processing_tasks, return_exceptions=True)

