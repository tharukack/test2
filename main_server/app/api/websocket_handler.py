"""Authenticated HeartBug mobile voice and transcript sync over /ws."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
import logging
import re
from secrets import token_urlsafe
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.exceptions import RedisError
from websockets.exceptions import WebSocketException

from app.core.config import Config
from app.services.auth_service import PATIENT_ID, AuthService
from app.services.dashboard_voice_ticket import PROTOCOL, redeem_dashboard_voice_ticket
from app.services.google_tts_client import GOOGLE_TTS_URL, GOOGLE_TTS_VOICE, GoogleTTSClient
from app.services.pocket_client import PocketClient
from app.services.query_logger_service import QueryLoggerService
from app.services.realtime_provider import RealtimeError, RealtimeSession
from app.services.realtime_tools import PATIENT_APP_FIELDS
from app.services.speech_vad import SileroStream, SpeechEndpoint
from app.services.voice_session import VoiceSession, control
from app.services.websocket_rate_limiter import WebSocketRateLimiter
from app.utils.text_utils import _map_sync_role, _to_iso8601_z


log = logging.getLogger(__name__)
config = Config()
router = APIRouter()
auth = AuthService()
logger_db = QueryLoggerService()
rate_limit = WebSocketRateLimiter(
    enabled=config.WS_PRE_AUTH_RATE_LIMIT_ENABLED,
    max_per_minute=config.WS_PRE_AUTH_RATE_LIMIT_PER_MINUTE,
)
ACTIVE: dict[str, UUID] = {}
LIVE_RECORDED_SESSIONS: set[UUID] = set()
# The colon keeps these identifiers outside the namespace of authenticated HeartBug patients.
DASHBOARD_TEST_PATIENT = "test:dashboard"
DEBUG_TEST_PATIENT = "test:debug-bearer"
DEMO_RESUME_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def _extract_bearer_token(header: str | None) -> str | None:
    scheme, _, token = (header or "").partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and 0 < len(token) <= 8192 else None


def _client_ip(ws: WebSocket):
    return (
        ws.headers.get("cf-connecting-ip") or ws.headers.get("x-real-ip")
        or ws.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        or (ws.client.host if ws.client else None)
    )


async def sync_history(ws, patient):
    rows = await logger_db.get_unsynced_messages(patient, limit=100) if patient is not None else []
    allowed_ids = {str(row["message_id"]) for row in rows}
    await ws.send_json({"type": "history.messages", "messages": [
        {"id": str(row["message_id"]), "role": _map_sync_role(row["role"]), "text": row["text"],
         "timestamp": _to_iso8601_z(row["created_at"])}
        for row in rows
    ]})
    receipt = control(await asyncio.wait_for(ws.receive_text(), 10))
    if receipt["type"] == "history.received" and isinstance(receipt.get("ids"), list):
        accepted = {item for item in receipt["ids"] if isinstance(item, str)} & allowed_ids
        if accepted:
            await logger_db.mark_messages_synced([UUID(item) for item in accepted])


async def request_patient_info(ws):
    request_id = uuid4().hex
    await ws.send_json({"type": "request_patient_info", "requestId": request_id})
    report = control(await asyncio.wait_for(ws.receive_text(), 4))
    if (
        report["type"] != "process_patient_info" or report.get("requestId") != request_id
        or not isinstance(report.get("data"), dict)
    ):
        raise ValueError("Expected a patient info response")
    return report["data"]


async def run_voice(
    ws, realtime, session_id, context, save_turn, save_local, *,
    dashboard_test=False, lookup_patient=None, pause_barge_in=False, demo_resume_token=None,
):
    state = ws.app.state
    use_google = config.TTS_BACKEND == "google"
    base_url = GOOGLE_TTS_URL if use_google else config.POCKET_TTS_URL
    async with httpx.AsyncClient(base_url=base_url, timeout=8, trust_env=False) as http:
        if use_google:
            tts = GoogleTTSClient(http, config.GOOGLE_TTS_API_KEY)
            tts_label = f"Google TTS · {GOOGLE_TTS_VOICE}"
        else:
            tts = PocketClient(http)
            tts_label = "Pocket TTS"
            if config.TTS_BACKEND == "kokoro":
                tts_label = f"Kokoro · {config.KOKORO_TTS_VOICE}"

        await VoiceSession(
            ws, realtime, tts, SpeechEndpoint(SileroStream(state.silero)),
            state, session_id, context, save_turn, save_local,
            dashboard_test=dashboard_test, lookup_patient=lookup_patient, tts_label=tts_label,
            pause_barge_in=pause_barge_in, demo_resume_token=demo_resume_token,
            classify_agreement=getattr(state, "classify_agreement", None) if not dashboard_test else None,
        ).run()


@asynccontextmanager
async def record_voice_session(session_id, patient_id):
    async def save_turn(turn):
        await logger_db.save_realtime_turn(session_id, patient_id, turn)

    async def save_local(text):
        await logger_db.add_messages([{
            "session_id": session_id, "patient_id": patient_id, "role": "assistant", "text": text,
        }])

    await logger_db.start_session(session_id, patient_id)
    LIVE_RECORDED_SESSIONS.add(session_id)
    try:
        yield save_turn, save_local
    finally:
        try:
            await logger_db.finish_session(session_id)
        finally:
            LIVE_RECORDED_SESSIONS.discard(session_id)


async def report_voice_error(ws, error, *, dashboard_test=False):
    code = error.code if isinstance(error, RealtimeError) else None
    log.warning("Realtime voice session ended kind=%s provider_code=%s", type(error).__name__, code)
    message = "Please restart Bugsy and try again."
    if dashboard_test and code == "invalid_api_key":
        message = "OpenAI rejected the server's OPEN_AI_KEY. Update it before starting a voice test."
    try:
        await ws.send_json({"type": "error", "code": "voice_error", "message": message})
        await ws.close(1011)
    except (OSError, RuntimeError, WebSocketDisconnect):
        pass


async def dashboard_voice(ws, redis):
    origin = ws.headers.get("origin")
    secret = config.AUTH_TEST_BYPASS_TOKEN.strip()
    if not origin or len(secret) < 32 or redis is None:
        await ws.close(4403)
        return

    await ws.accept(subprotocol=PROTOCOL)
    try:
        start = control(await asyncio.wait_for(ws.receive_text(), 6))
        if (
            start["type"] != "session.start" or start.get("version") != 2
            or start.get("mode", "voice") != "voice"
            or not await redeem_dashboard_voice_ticket(start.get("ticket"), origin, secret, redis)
        ):
            await ws.close(4403)
            return

        session_id = uuid4()
        async with RealtimeSession.open(
            config.OPEN_AI_KEY, config.OPEN_AI_REALTIME_MODEL, log_test_content=True,
        ) as realtime:
            async with record_voice_session(session_id, DASHBOARD_TEST_PATIENT) as (save_turn, save_local):
                await run_voice(
                    ws, realtime, session_id, {"preferred_name": "Alex"}, save_turn, save_local,
                    dashboard_test=True, pause_barge_in=start.get("pauseBargeIn") is True,
                )
        await ws.close()
    except WebSocketDisconnect:
        return
    except (ValueError, KeyError, TypeError):
        await ws.close(4400, "Invalid voice protocol message")
    except (RealtimeError, TimeoutError, WebSocketException, OSError, RedisError) as error:
        await report_voice_error(ws, error, dashboard_test=True)


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    redis = getattr(ws.app.state, "app_redis", None)
    decision = await rate_limit.check(redis, _client_ip(ws))
    if not decision.allowed:
        await ws.close(4408, "Too many connection attempts")
        return
    if PROTOCOL in ws.scope.get("subprotocols", ()):
        await dashboard_voice(ws, redis)
        return
    token = _extract_bearer_token(ws.headers.get("authorization"))
    if token is None:
        await ws.close(4401, "HeartBug sign-in required")
        return

    test_session = auth.is_test_bypass_token(token)
    session_id = patient = None
    await ws.accept()
    try:
        start = control(await asyncio.wait_for(ws.receive_text(), 6))
        if start["type"] != "session.start" or start.get("version") != 2 or start.get("mode") not in ("voice", "sync"):
            await ws.close(4400, "Update HeartBug to use the current voice protocol")
            return
        patient = start.get("patientId")
        context = {} if test_session else await auth.authorized_patient_context(token, patient)
        if context is None:
            await ws.close(4401, "Patient access could not be verified")
            return
        if start["mode"] == "sync":
            await sync_history(ws, None if test_session else patient)
            await ws.close()
            return
        if not test_session and patient in ACTIVE:
            await ws.send_json({"type": "error", "code": "server_full", "message": "Bugsy is already active."})
            await ws.close(1013)
            return

        session_id = uuid4()
        if test_session:
            log.info("Starting voice session with the configured debug bearer token")
        else:
            ACTIVE[patient] = session_id

        async def lookup_patient():
            return await auth.authorized_patient_context(token, patient)

        demo_resume_token = None
        reuse_key = keep_key = None if test_session else patient
        if (
            test_session and "demoResumeToken" in start
            and isinstance(patient, str) and PATIENT_ID.fullmatch(patient)
        ):
            # The shared test bearer and demo patient ID do not identify an individual phone.
            demo_resume_token = token_urlsafe(32)
            prefix = f"{DEBUG_TEST_PATIENT}:{patient}:"
            keep_key = prefix + demo_resume_token
            old_token = start["demoResumeToken"]
            if isinstance(old_token, str) and DEMO_RESUME_TOKEN.fullmatch(old_token):
                reuse_key = prefix + old_token

        cached = await ws.app.state.realtime_sessions.take(reuse_key) if reuse_key is not None else None
        async with (cached.resources if cached is not None else AsyncExitStack()) as resources:
            if cached is not None:
                realtime, app_fields = cached.realtime, cached.app_fields
                log.info("Resuming an idle OpenAI Realtime session")
            else:
                app_data = await request_patient_info(ws) if start.get("patientInfo") is True else {}
                patient_info = {key: app_data[key] for key in PATIENT_APP_FIELDS.values() if key in app_data}
                app_fields = {
                    field: patient_info[key] for field, key in PATIENT_APP_FIELDS.items()
                    if patient_info.get(key) not in (None, "")
                }
                realtime = await resources.enter_async_context(
                    RealtimeSession.open(config.OPEN_AI_KEY, config.OPEN_AI_REALTIME_MODEL)
                )
                if patient_info:
                    # Keep app-provided field values separate from system instructions.
                    await realtime.add_text(
                        "user", "APP_PATIENT_CONTEXT\n" + json.dumps(patient_info, separators=(",", ":")),
                    )
                    log.info("Realtime patient context sent fields=%s", sorted(patient_info))
            recorded_patient = DEBUG_TEST_PATIENT if test_session else patient
            async with record_voice_session(session_id, recorded_patient) as (save_turn, save_local):
                await run_voice(
                    ws, realtime, session_id, {**context, **app_fields}, save_turn, save_local,
                    lookup_patient=None if test_session else lookup_patient,
                    pause_barge_in=start.get("pauseBargeIn") is True, demo_resume_token=demo_resume_token,
                )
            if keep_key is not None and realtime.reusable:
                ws.app.state.realtime_sessions.keep(keep_key, realtime, resources.pop_all(), app_fields)
    except WebSocketDisconnect:
        return
    except (ValueError, KeyError, TypeError):
        await ws.close(4400, "Invalid voice protocol message")
        return
    except (RealtimeError, TimeoutError, WebSocketException, OSError) as error:
        await report_voice_error(ws, error)
        return
    finally:
        if session_id is not None and not test_session:
            ACTIVE.pop(patient, None)

    try:
        await ws.close()
    except WebSocketDisconnect:
        pass
