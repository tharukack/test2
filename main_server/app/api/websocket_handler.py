from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.models.message_model import *
from app.services.classifier_service import classifier
from app.services.router_service import IntentRouter
from app.services.session.session_service import SessionManager
from app.services.session.bugsy_session import BugsySession
from app.services.llm_service_open_ai import LLMService
from app.utils.text_utils import (
    clean_and_split_text,
    normalize_fillers,
    parse_llm_json,
    canonicalize_tokens,
    _format_reminder_period,
    _map_sync_role,
    _to_iso8601_z,
)
from app.services.kb_service_hybrid import KnowledgeBaseService
from app.types.enum_types import MainIntentGroup, QuestionIntent, SmallTalkQSub, InformIntent, CommandIntent, BugsyControlCmdSub, SocialIntent, BugsyControlQSub, ContactMobileCmdSub
from app.types.output_llm_type import OpenAICleanResponse, OpenAIWebSearchResponse, OpenAIAgreementDecision
from app.services.chat_history_manager import ChatHistoryManager
from app.services.db_write_event_service import DbWriteEventPublisher
from app.utils.intent_utils import *
from app.services.query_logger_service import QueryLoggerService
from app.utils.text_templates import SHORT_FILLER, WEB_SEARCH_FILLER_LONG
from app.services.query_manager import QueryManager
from app.services.auth_service import AuthService
from app.services.websocket_rate_limiter import WebSocketRateLimiter
from app.services.semantic_response_cache_service import (
    DETERMINISTIC_COMBINER_MODEL,
    SemanticCacheCandidate,
    SemanticResponseCacheService,
)
from app.services.small_talk_cache_service import SmallTalkCacheService
from app.services.performance_trace_service import PerformanceTraceService
from app.services.memory_service import (
    MemoryFact,
    MemoryRecall,
    deduplicate_facts,
    format_memory_context,
    memory_service,
    parse_enrollment_end_date,
    should_bypass_semantic_cache,
)
from app.core.config import Config
from app.utils.keyword_corrector import KeywordCorrector
from datetime import date
import random
import time
import uuid
import logging
from typing import Any, List, Dict, Tuple, Optional
import uuid, json, time
import asyncio


logger = logging.getLogger(__name__)
router = APIRouter()
config = Config()
session_manager = SessionManager()
intent_router = IntentRouter()
llm = LLMService()
kb_service = KnowledgeBaseService()
semantic_cache = SemanticResponseCacheService(kb_service.embed_query)
small_talk_cache = SmallTalkCacheService(kb_service.embed_query)
performance_traces = PerformanceTraceService(config)
chat_history = ChatHistoryManager()
logger_db = QueryLoggerService()
db_write_events = DbWriteEventPublisher(logger_db)
query_manager = QueryManager()
auth_service = AuthService()
websocket_rate_limiter = WebSocketRateLimiter(
    enabled=config.WS_PRE_AUTH_RATE_LIMIT_ENABLED,
    max_per_minute=config.WS_PRE_AUTH_RATE_LIMIT_PER_MINUTE,
)
keywordCorrector = KeywordCorrector( max_k_safe=1, max_k_agg=2)
session_manager.set_drop_hook(chat_history.drop)
chat_history.set_message_logger(db_write_events)


def _extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None

    scheme, _, credentials = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None

    return credentials.strip()


def _get_websocket_client_ip(ws: WebSocket) -> str:
    cf_ip = ws.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()

    real_ip = ws.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()

    forwarded_for = ws.headers.get("x-forwarded-for")
    if forwarded_for:
        return forwarded_for.split(",", 1)[0].strip()

    if ws.client is not None and ws.client.host:
        return ws.client.host

    return "unknown"


def _get_app_redis_from_websocket(ws: WebSocket):
    app = ws.scope.get("app")
    state = getattr(app, "state", None)
    return getattr(state, "app_redis", None)


async def _send_json_response(ws: WebSocket, payload: dict, perf_trace, response_type: str, *, final: bool = False):
    if perf_trace is not None and getattr(perf_trace, "enabled", False):
        perf_trace.record_first_response(response_type)
        if final:
            perf_trace.record_final_response(response_type)
        with perf_trace.span("websocket_send", response_type=response_type, final=final):
            await ws.send_json(payload)
        return

    await ws.send_json(payload)


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    pending_audio_meta = None
    session: BugsySession | None = None

    client_ip = _get_websocket_client_ip(ws)
    rate_limit = await websocket_rate_limiter.check(
        _get_app_redis_from_websocket(ws),
        client_ip,
    )
    if not rate_limit.allowed:
        logger.warning(
            "WebSocket pre-auth rate limit exceeded ip=%s count=%s limit=%s retry_after_s=%s",
            client_ip,
            rate_limit.count,
            config.WS_PRE_AUTH_RATE_LIMIT_PER_MINUTE,
            rate_limit.retry_after_seconds,
        )
        await ws.close(
            code=4408,
            reason=f"Too many connection attempts. Retry in {rate_limit.retry_after_seconds}s",
        )
        return

    access_token = _extract_bearer_token(ws.headers.get("authorization"))
    if not access_token:
        await ws.close(code=4401, reason="Missing or invalid Authorization header")
        return

    is_authenticated = await auth_service.validate_access_token(access_token)
    if not is_authenticated:
        await ws.close(code=4401, reason="Unauthorized")
        return

    await ws.accept()


    welcome_message = WSResponse(
        type=MessageType.STATUS,
        requestId="initial_msg",
        data= WelcomeData(message="Welcome to Bugsy Server")
    )

    await ws.send_json(welcome_message.model_dump())

    request_data_message = WSResponse(
        type=MessageType.REQUEST_PATIENT_INFO,
        requestId="request_patient_info_msg",
    )
    await ws.send_json(request_data_message.model_dump())

    try:
        while True:
            message = await ws.receive()

            if message.get("type") == "websocket.disconnect":
                code = message.get("code", 1000)
                reason = message.get("reason", "")
                logger.info("WebSocket disconnected for a client (code=%s reason=%s)", code, reason)
                break

            if "text" in message and message["text"] is not None:
                try:
                    raw = json.loads(message["text"])
                    msg = WSMessage(**raw)
                except Exception as e:
                    logger.error(f"❌ Invalid JSON message: {message['text']}")
                    logger.exception(e)
                    continue

                session = await session_manager.register(
                    patient_id=msg.patientId,
                    ws=ws,
                )
                if session.sessionId is None:
                    session.sessionId = str(uuid.uuid4())
                    await session_manager.update_fields(session.patientId, {
                        "sessionId": session.sessionId,
                    })
                    await logger_db.start_session(
                        session_id=uuid.UUID(session.sessionId),
                        patient_id=session.patientId,
                        device_id=msg.deviceId,
                    )

                logger.debug("WebSocket JSON message: %s", raw)

                match msg.type:
                    case MessageType.PROCESS_QUERY:
                        transcription = msg.data.transcription
                        perf_trace = performance_traces.create(
                            request_id=msg.requestId,
                            patient_id=session.patientId,
                            device_id=msg.deviceId,
                            source="text",
                        )
                        perf_trace.set_query(transcription)
                        await handle_process_query_submit(
                            msg,
                            ws,
                            session,
                            transcription=transcription,
                            perf_trace=perf_trace,
                        )
                    
                    case MessageType.PROCESS_AUDIO:
                        logger.info("Receiving audio bytes")

                        pending_audio_meta = msg
                        continue

                    case MessageType.PROCESS_AUDIO_AGREEMENT:
                        logger.info("Receiving audio bytes")

                        pending_audio_meta = msg
                        continue

                    case MessageType.ACK_USER_SPEAKING:
                        logger.info("Bugsy Lisening")

                    case MessageType.ACK_BUGSY_SPEAKING:
                        logger.info("Bugsy Speaking")
                        session.isPreviousRespSpoken = True
                        session.currentTranscription = ""

                        if session.isCalmingRespSopken:
                            session.isCalmingRespSopken = False
                            session.symptomList = []

                        if session.symptomList:
                            session.isCalmingRespSopken = True
                        await session_manager.update_fields(session.patientId, {
                            "isPreviousRespSpoken": session.isPreviousRespSpoken,
                            "currentTranscription": session.currentTranscription,
                            "isCalmingRespSopken": session.isCalmingRespSopken,
                            "symptomList": session.symptomList,
                        })

                    case MessageType.ACK_BUGSY_STOPPED:
                        logger.info("Bugsy Stopped")
                        session.currentTranscription = ""
                        await session_manager.update_fields(session.patientId, {
                            "currentTranscription": session.currentTranscription,
                        })

                    case MessageType.PROCESS_PATIENT_INFO:
                        today_date = date.today()

                        msg.data.todaysDate = today_date.isoformat()
                        if msg.data.enrollmentEndDate:
                            enrollment_end = parse_enrollment_end_date(msg.data.enrollmentEndDate)
                            if enrollment_end is not None:
                                msg.data.remainingMonitoringPeriod = (enrollment_end - today_date).days
                            else:
                                logger.warning(
                                    "Patient memory disabled because enrollmentEndDate is invalid"
                                )
                            

                        session.patientInfo = msg.data
                        await session_manager.update_fields(session.patientId, {
                            "patientInfo": session.patientInfo.model_dump(),
                        })
                        await logger_db.upsert_user_data(
                            patient_id=session.patientId,
                            first_name=session.patientInfo.firstName,
                            last_name=session.patientInfo.lastName,
                            enrollment_end_date=session.patientInfo.enrollmentEndDate,
                            mobile_os=session.patientInfo.mobileOs,
                            app_version=session.patientInfo.appVersion,
                            mobile_os_version=session.patientInfo.mobileOsVersion,
                        )

                    case MessageType.PROCESS_CONNECTIVITY_DATA:
                        session.connectivityData = msg.data
                        await session_manager.update_fields(session.patientId, {
                            "connectivityData": session.connectivityData.model_dump(),
                        })

                        if (
                            session.lastLlmOutput is None
                            or session.lastTranscription is None
                            or session.lastNormPairs is None
                            or session.lastTurnId is None
                        ):
                            logger.warning(
                                "Skipping orphaned connectivity update for patient_id=%s request_id=%s",
                                session.patientId,
                                msg.requestId,
                            )
                            continue

                        await handleGeneralIntent(
                            requestId= msg.requestId, ws=ws, 
                            raw_text=session.lastTranscription, 
                            llmOutput=session.lastLlmOutput, 
                            norm_pairs=session.lastNormPairs, 
                            turn_id=session.lastTurnId, 
                            session=session
                            )

                        continue

                    case MessageType.ADD_TO_HISTORY:
                        assistant_message = msg.data.message.strip()
                        logger.info(f"Received add to history: {assistant_message}")
                        if not assistant_message:
                            continue

                        await chat_history.add_to_history_from_temp(session)
                        await chat_history.clear_temp_history(session.patientId)

                        turn_id = await logger_db.start_turn(
                            session_id=uuid.UUID(session.sessionId),
                            request_id=msg.requestId or str(uuid.uuid4()),
                            patient_id=session.patientId,
                            raw_query=assistant_message,
                        )

                        await chat_history.add_assistant_message(session, assistant_message, turn_id=turn_id)
                        await db_write_events.finish_turn(
                            turn_id=turn_id,
                            llm_response=assistant_message,
                            response_source="mobile",
                        )

                    case MessageType.SYNC_TRANSCRIPTION:
                        unsynced_messages = await logger_db.get_unsynced_messages(session.patientId)
                        response_messages = [
                            SyncTranscriptionMessage(
                                id=str(item["message_id"]),
                                role=_map_sync_role(item["role"]),
                                text=item["text"],
                                timestamp=_to_iso8601_z(item["created_at"]),
                            )
                            for item in unsynced_messages
                        ]

                        response_msg = WSResponse(
                            type=MessageType.PROCESS_SYNC_TRANSCRIPTION,
                            requestId=msg.requestId or str(uuid.uuid4()),
                            data=SyncTranscriptionData(messages=response_messages),
                        )
                        await ws.send_json(response_msg.model_dump())
                        await logger_db.mark_messages_synced([
                            item["message_id"] for item in unsynced_messages
                        ])

                    case _:
                        # Handle unknown or error message types
                        response_msg = WSMessage(
                            type=MessageType.ERROR,
                            requestId=msg.requestId or str(uuid.uuid4()),
                            patientId=session.patientId,
                            data={"message": f"Unhandled message type: {msg.type}"}
                        )
                        await ws.send_json(response_msg.model_dump())

            ## raw audio bytes
            elif "bytes" in message and message["bytes"] is not None:
                audio_bytes = message["bytes"]

                if pending_audio_meta is None:
                    logger.warning("⚠️ Got audio bytes but no PROCESS_AUDIO meta yet. Dropping.")
                    continue

                msg = pending_audio_meta
                pending_audio_meta = None  # consume it

                session = await session_manager.register(patient_id=msg.patientId, ws=ws)

                await ws.app.state.asr_client.push_chunk(
                    session_id=session.patientId,
                    utterance_id=msg.requestId,
                    chunk_index=msg.data.chunkIndex,
                    is_final=msg.data.isFinal,
                    audio_bytes_wav_or_pcm=audio_bytes
                )

                # ✅ If final: don't block the receive loop; spawn a task
                if bool(msg.data.isFinal):
                    asyncio.create_task(
                        await_final_and_process(ws, session, msg)
                    )

                continue

            else:
                logger.warning(f"⚠️ Unknown websocket payload: {message}")

    except WebSocketDisconnect:
        logger.info("WebSocketDisconnect raised for patient: %s", session.patientId if session else None)
    finally:
        if session is not None and session_manager.is_current_socket(session.patientId, ws):
            await chat_history.add_to_history_from_temp(session)
            await chat_history.clear_temp_history(session.patientId)
            if session.sessionId is not None:
                await logger_db.finish_session(uuid.UUID(session.sessionId))
            await session_manager.unregister(session.patientId, ws)
            logger.info("Device disconnected: %s", session.patientId)


async def await_final_and_process(ws: WebSocket, session: BugsySession, msg: WSMessage):
    perf_trace = performance_traces.create(
        request_id=msg.requestId,
        patient_id=session.patientId,
        device_id=msg.deviceId,
        source="audio",
    )
    perf_trace.set_metadata(message_type=msg.type)
    submitted_for_processing = False
    try:
        with perf_trace.span("asr_await_final"):
            full_text = await ws.app.state.asr_registry.await_final(
                session.patientId,
                msg.requestId,
                timeout_s=config.ASR_TIMEOUT_S
            )
        logger.info(f"✅ ASR: {full_text}")

        with perf_trace.span("normalize_fillers"):
            full_text = normalize_fillers(full_text)
        perf_trace.set_query(full_text)

        if msg.type == MessageType.PROCESS_AUDIO_AGREEMENT:
            with perf_trace.span("agreement_classification"):
                llmAgreementResp: OpenAIAgreementDecision = await llm.classify_agreement(
                    user_reply=full_text,
                    assistant_question=msg.data.questionAsked,
                    perf_trace=perf_trace,
                )

            assistant_question = msg.data.questionAsked.strip()
            user_reply = full_text.strip()
            with perf_trace.span("chat_history_commit_temp"):
                await chat_history.add_to_history_from_temp(session)
                await chat_history.clear_temp_history(session.patientId)
            turn_seed = assistant_question
            with perf_trace.span("db_start_turn"):
                turn_id = await logger_db.start_turn(
                    session_id=uuid.UUID(session.sessionId),
                    request_id=msg.requestId or str(uuid.uuid4()),
                    patient_id=session.patientId,
                    raw_query=turn_seed,
                    perf_trace=perf_trace,
                )
            perf_trace.set_metadata(turn_id=turn_id)
            if assistant_question:
                with perf_trace.span("chat_history_add_assistant"):
                    await chat_history.add_assistant_message(session, assistant_question, turn_id=turn_id)
            if user_reply:
                with perf_trace.span("chat_history_add_user"):
                    await chat_history.add_user_message(session, user_reply, turn_id=turn_id)

            logger.debug(f"Agreement resp: {llmAgreementResp.decision}")
            await db_write_events.finish_turn(
                turn_id=turn_id,
                llm_response=llmAgreementResp.decision,
                response_source="agreement_response",
                perf_trace=perf_trace,
            )

            response_msg = WSResponse(
                type= MessageType.PROCESS_AGREEMENT,
                requestId=msg.requestId,
                data= AgreementData(
                    message= llmAgreementResp.decision
                )
            )

            await _send_json_response(
                ws,
                response_msg.model_dump(),
                perf_trace,
                "agreement",
                final=True,
            )
            perf_trace.set_route("agreement")
            return

        
        #If transcrption is empty return
        elif not full_text or not full_text.strip():
            response_msg = WSResponse(
                type= MessageType.PROCESS_FALSE_SPEECH,
                requestId=msg.requestId,
            )

            await _send_json_response(
                ws,
                response_msg.model_dump(),
                perf_trace,
                "false_speech",
                final=True,
            )
            perf_trace.set_route("false_speech")
            return

        with perf_trace.span("keyword_correction"):
            full_text = keywordCorrector.correct(full_text)
        perf_trace.set_query(full_text)
        logger.info(f"✅ Corrected ASR: {full_text}")

        session.currentTranscription += full_text + " "
        with perf_trace.span("session_update_transcription"):
            await session_manager.update_fields(session.patientId, {
                "currentTranscription": session.currentTranscription,
            })

        # now run the same pipeline as PROCESS_QUERY
        await handle_process_query_submit(
            msg,
            ws,
            session,
            transcription=session.currentTranscription,
            perf_trace=perf_trace,
        )
        submitted_for_processing = True

    except asyncio.CancelledError:
        perf_trace.set_status("cancelled")
        raise
    except Exception as e:
        perf_trace.set_status("error")
        perf_trace.set_metadata(error=repr(e))
        logger.exception(f"❌ await_final/process failed: {e}")
    finally:
        if not submitted_for_processing:
            await perf_trace.write_once()

async def handle_process_query_submit(msg, ws, session, transcription: str = None, perf_trace=None):
    perf_trace = perf_trace or performance_traces.create(
        request_id=msg.requestId,
        patient_id=session.patientId,
        device_id=msg.deviceId,
        source="unknown",
    )
    perf_trace.set_query(transcription)
    with perf_trace.span("query_submit_prepare"):
        if session.isPreviousRespSpoken:
            with perf_trace.span("chat_history_commit_previous_temp"):
                await chat_history.add_to_history_from_temp(session)

        session.isPreviousRespSpoken = False
        with perf_trace.span("chat_history_clear_temp"):
            await chat_history.clear_temp_history(session.patientId)
        with perf_trace.span("session_update_previous_response"):
            await session_manager.update_fields(session.patientId, {
                "isPreviousRespSpoken": session.isPreviousRespSpoken,
            })

    # transcription = transcription or msg.data.transcription
    submitted_at_ms = perf_trace.elapsed_ms() if perf_trace.enabled else None

    async def process_current_query():
        if perf_trace.enabled and submitted_at_ms is not None:
            perf_trace.record_duration_ms(
                "query_manager_queue_wait",
                max(0.0, perf_trace.elapsed_ms() - submitted_at_ms),
            )
        await handleProcessQuery(
            msg=msg,
            ws=ws,
            session=session,
            transcription=transcription,
            perf_trace=perf_trace,
        )

    with perf_trace.span("query_manager_submit"):
        await query_manager.submit(
            device_id=session.patientId,
            query_text=transcription,
            process_fn=process_current_query,
        )

async def handleProcessQuery(msg: WSMessage, ws: WebSocket, session: BugsySession, transcription: str, perf_trace=None):
    perf_trace = perf_trace or performance_traces.create(
        request_id=msg.requestId,
        patient_id=session.patientId,
        device_id=msg.deviceId,
        source="unknown",
    )
    perf_trace.set_query(transcription)
    try:
        return await _handleProcessQuery_impl(
            msg=msg,
            ws=ws,
            session=session,
            transcription=transcription,
            perf_trace=perf_trace,
        )
    except asyncio.CancelledError:
        perf_trace.set_status("cancelled")
        raise
    except Exception as exc:
        perf_trace.set_status("error")
        perf_trace.set_metadata(error=repr(exc))
        raise
    finally:
        await perf_trace.write_once()

async def _handleProcessQuery_impl(msg: WSMessage, ws: WebSocket, session: BugsySession, transcription: str, perf_trace):
    trace = perf_trace
    
    logger.debug("Start handling query")

    kb_item_ids: list[str] = []
    direct_routing_started_ms: Optional[float] = None
    direct_routing_recorded = False
    semantic_cache_pipeline_started_ms: Optional[float] = None
    semantic_cache_pipeline_recorded = False
    pre_memory_recall = MemoryRecall(status="not_run")
    post_memory_recall = MemoryRecall(status="not_run")

    def record_direct_routing_pipeline() -> None:
        nonlocal direct_routing_recorded
        if not trace.enabled or direct_routing_started_ms is None or direct_routing_recorded:
            return
        trace.record_duration_ms(
            "direct_routing_pipeline",
            max(0.0, trace.elapsed_ms() - direct_routing_started_ms),
        )
        direct_routing_recorded = True

    def record_semantic_cache_pipeline() -> None:
        nonlocal semantic_cache_pipeline_recorded
        if (
            not trace.enabled
            or semantic_cache_pipeline_started_ms is None
            or semantic_cache_pipeline_recorded
        ):
            return
        trace.record_duration_ms(
            "semantic_cache_pipeline",
            max(0.0, trace.elapsed_ms() - semantic_cache_pipeline_started_ms),
        )
        semantic_cache_pipeline_recorded = True

    ### Command set #####
    async def finalize_turn(
            response_text: str,
            status: str = "completed",
            semantic_cache_hit: bool = False,
            semantic_cache_id: Optional[uuid.UUID] = None,
            semantic_cache_score: Optional[float] = None,
            semantic_cache_mode: Optional[str] = None,
            semantic_cache_ids: Optional[List[uuid.UUID]] = None,
            semantic_cache_combiner_model: Optional[str] = None,
            small_talk_cache_hit: bool = False,
            small_talk_cache_id: Optional[uuid.UUID] = None,
            small_talk_cache_score: Optional[float] = None,
            route: Optional[str] = None):
        record_direct_routing_pipeline()
        trace.set_route(route or trace.route or "direct_return")
        trace.set_metadata(
            turn_status=status,
            response_chars=len(response_text or ""),
            response_source=route or trace.route or "direct_return",
            semantic_cache_hit=semantic_cache_hit,
            semantic_cache_mode=semantic_cache_mode,
            small_talk_cache_hit=small_talk_cache_hit,
        )
        await db_write_events.finish_turn(
            turn_id=turn_id,
            llm_response=response_text,
            kb_item_ids=kb_item_ids or None,
            status=status,
            semantic_cache_hit=semantic_cache_hit,
            semantic_cache_id=semantic_cache_id,
            semantic_cache_score=semantic_cache_score,
            semantic_cache_mode=semantic_cache_mode,
            semantic_cache_ids=semantic_cache_ids,
            semantic_cache_combiner_model=semantic_cache_combiner_model,
            small_talk_cache_hit=small_talk_cache_hit,
            small_talk_cache_id=small_talk_cache_id,
            small_talk_cache_score=small_talk_cache_score,
            response_source=route or trace.route or "direct_return",
            perf_trace=trace,
        )

    async def startManualRecording():
        # symptomList = extract_symptoms(llmCleanResponse.classification)
        response_msg = WSResponse(
            type= MessageType.PROCESS_MANUAL_REC,
            requestId=msg.requestId,
            data= ManualRecordingData(
                message= "",
                symptoms= session.symptomList
            )
        )

        await _send_json_response(ws, response_msg.model_dump(), trace, "manual_recording", final=True)

        ### History update 2:
        # await chat_history.add_assistant_message_temp(session, f"I started manual recording for you.", turn_id=turn_id)
        await finalize_turn("Going to start manual reocording.", route="manual_recording_action")
        return
    
    async def startStickerOrder():
        response_msg = WSResponse(
            type= MessageType.PROCESS_STICKER_ORDER,
            requestId=msg.requestId,
        )

        await _send_json_response(ws, response_msg.model_dump(), trace, "sticker_order", final=True)

        ### History update 2:
        # await chat_history.add_assistant_message_temp(session, f"I started sticker order flow!", turn_id=turn_id)
        await finalize_turn("Going to start sticker order flow.", route="sticker_order_action")
        return
    
    async def startShowHeart():
        response_msg = WSResponse(
            type= MessageType.PROCESS_SHOW_HEART,
            requestId=msg.requestId,
        )

        await _send_json_response(ws, response_msg.model_dump(), trace, "show_heart", final=True)
        await finalize_turn("Going to show heart trace on screen.", route="show_heart_action")
        return

    def getReconnectReminderPeriod() -> tuple[str, str]:
        remind_period = llmCleanResponse.remindPeriod or "60"
        reminder_period_text = _format_reminder_period(remind_period)
        if reminder_period_text is None:
            remind_period = "60"
            reminder_period_text = "1 hour"
        return remind_period, reminder_period_text

    async def startReconnectReminder():
        remind_period, reminder_period_text = getReconnectReminderPeriod()
        response_text = f"Great, I'll remind you to reconnect the Bug in {reminder_period_text}."

        response_msg = WSResponse(
            type= MessageType.PROCESS_RECONNECT_REMINDER,
            requestId=msg.requestId,
            data= ReconnectReminderData(
                remindPeriod=remind_period,
                responseText=response_text,
                cancel=False,
            )
        )

        await _send_json_response(ws, response_msg.model_dump(), trace, "reconnect_reminder", final=True)
        await chat_history.add_assistant_message_temp(session, response_text, turn_id=turn_id)
        await finalize_turn(response_text, route="reconnect_reminder_action")
        return

    async def cancelReconnectReminder():
        response_msg = WSResponse(
            type=MessageType.PROCESS_RECONNECT_REMINDER,
            requestId=msg.requestId,
            data=ReconnectReminderData(
                cancel=True,
            )
        )

        await _send_json_response(
            ws,
            response_msg.model_dump(),
            trace,
            "reconnect_reminder_cancel",
            final=True,
        )
        await finalize_turn("", route="reconnect_reminder_cancel_action")
        return
    
    async def openDialerMobile(dialerType: ContactMobileCmdSub):
        
        message = ""
        match dialerType:
            case ContactMobileCmdSub.CONTACT_HEARTBUG:
                message = "hb"
            case ContactMobileCmdSub.CONTACT_CLINIC:
                message = "clinic"
            case ContactMobileCmdSub.CONTACT_EMERGENCY:
                message = "emergency"

        response_msg = WSResponse(
            type= MessageType.PROCESS_OPEN_DIALER,
            requestId=msg.requestId,
            data= DialerTypeData(
                message= message
            )
        )

        await _send_json_response(ws, response_msg.model_dump(), trace, "open_dialer", final=True)
        await finalize_turn("Going to open dialer on screen.", route="contact_mobile_action")
        return
    
    async def connectToHumanCount(finalize:bool =False):
        response_msg = WSResponse(
            type= MessageType.PROCESS_CONNECT_HUMAN,
            requestId=msg.requestId,
            data= ConnectToHumanData(
                isCommand= finalize
            )
        )

        await _send_json_response(
            ws,
            response_msg.model_dump(),
            trace,
            "connect_human",
            final=finalize,
        )
        if(finalize):
            await finalize_turn("Asked for human assistance", route="asking_human_action")
        return
    
    async def processEndTalk():
        response_msg = WSResponse(
            type= MessageType.PROCESS_END_TALK,
            requestId=msg.requestId,
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "end_talk", final=True)

        ### History update 2:
        await chat_history.add_assistant_message_temp(session, f"I stopped talking.", turn_id=turn_id)
        await finalize_turn("I stopped talking.", route="end_talk_action")
        return
    

    with trace.span("turn_setup_pipeline"):
        ## DB update 1
        with trace.span("db_start_turn"):
            turn_id = await logger_db.start_turn(
                session_id=uuid.UUID(session.sessionId),
                request_id=msg.requestId,
                patient_id=session.patientId,
                raw_query=transcription,
                perf_trace=trace,
                )
        trace.set_metadata(turn_id=turn_id)

        ##trimming it because it is too long
        transcription = " ".join(transcription.split()[-250:])
        trace.set_query(transcription)

        with trace.span("small_talk_cache_lookup"):
            small_talk_cache_result, small_talk_cache_status = await small_talk_cache.lookup(transcription)
    trace.set_metadata(
        small_talk_cache_lookup_status=small_talk_cache_status,
        small_talk_cache_lookup_hit=small_talk_cache_result is not None,
    )
    logger.info("Small-talk cache status: %s", small_talk_cache_status)
    if small_talk_cache_result is not None:
        await chat_history.add_user_message_temp(session, transcription, turn_id=turn_id)

        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk=small_talk_cache_result.response_text,
                isFinal=False
            )
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "small_talk_cache_chunk")
        await _send_json_response(
            ws,
            WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
            trace,
            "small_talk_cache_final",
            final=True,
        )
        if small_talk_cache_result.cache_id is not None:
            await db_write_events.mark_small_talk_cache_hits(
                [small_talk_cache_result.cache_id],
                fallback=lambda: small_talk_cache.mark_cache_hits([small_talk_cache_result.cache_id]),
                perf_trace=trace,
            )

        with trace.span("chat_history_add_assistant_temp"):
            await chat_history.add_assistant_message_temp(
                session,
                small_talk_cache_result.response_text,
                turn_id=turn_id,
            )
        await finalize_turn(
            small_talk_cache_result.response_text,
            small_talk_cache_hit=True,
            small_talk_cache_id=small_talk_cache_result.cache_id,
            small_talk_cache_score=small_talk_cache_result.score,
            route="small_talk_cache_hit",
        )
        return

    with trace.span("classification_pipeline"):
        with trace.span("chat_history_get_history"):
            history = await chat_history.get_history(session.patientId)
        latest_user = next(
            (item.get("content", "") for item in reversed(history) if item.get("role") == "user"),
            "",
        )
        pre_query = "\n".join(
            part for part in (transcription, f"Latest prior user turn: {latest_user}" if latest_user else "")
            if part
        )
        with trace.span("memory_recall_pre_classification"):
            pre_memory_recall = await memory_service.recall(
                patient_id=session.patientId,
                query=pre_query,
                budget="low",
                top_k=3,
                max_tokens=400,
                timeout_s=config.MEMORY_PRE_RECALL_TIMEOUT_S,
            )
        trace.set_metadata(
            memory_pre_status=pre_memory_recall.status,
            memory_pre_result_count=len(pre_memory_recall.facts),
            memory_pre_latency_ms=round(pre_memory_recall.latency_ms, 2),
        )
        pre_memory_context = (
            format_memory_context(pre_memory_recall.facts, 400)
            if config.MEMORY_PROMPT_INJECTION_ENABLED
            else ""
        )
        with trace.span("clean_classification"):
            clean_result = await llm.clean_transcription(
                raw_text=transcription,
                chat_history=history,
                memory_context=pre_memory_context,
                perf_trace=trace,
            )
            llmCleanResponse: Optional[OpenAICleanResponse] = clean_result.response
            clean_retry = clean_result.clean_retry
            clean_repaired = clean_result.clean_repaired

        ### History update 1: user query
        with trace.span("chat_history_add_user_temp"):
            await chat_history.add_user_message_temp(session, transcription, turn_id=turn_id)

        if llmCleanResponse is None:
            fallback_response = "Sorry, I didn't catch that properly. Could you say that again?"
            logger.warning(
                "Clean/classification failed after retry for patient_id=%s request_id=%s",
                session.patientId,
                msg.requestId,
            )
            trace.set_route("classification_failed")
            trace.set_status("classification_failed")
            trace.set_metadata(
                clean_retry=clean_retry,
                clean_repaired=clean_repaired,
                clean_reask=True,
            )

            await db_write_events.save_cleaning_and_classification(
                turn_id=turn_id,
                cleaned_list=[],
                normalized_list=[],
                is_small_talk=False,
                calming_response="",
                small_talk_response="",
                classification=[],
                needs_web_search=False,
                clean_retry=clean_retry,
                clean_repaired=clean_repaired,
                clean_reask=True,
                perf_trace=trace,
            )

            response_msg = WSResponseStream(
                requestId=msg.requestId,
                data=StreamData(
                    chunk=fallback_response,
                    isFinal=False,
                )
            )
            await _send_json_response(ws, response_msg.model_dump(), trace, "classification_failed_chunk")
            await _send_json_response(
                ws,
                WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                trace,
                "classification_failed_final",
                final=True,
            )
            with trace.span("chat_history_add_assistant_temp"):
                await chat_history.add_assistant_message_temp(session, fallback_response, turn_id=turn_id)
            await finalize_turn(fallback_response, status="failed", route="classification_failed")
            return

        logger.info(llmCleanResponse)

        ## DB update 2 is queued after start_turn; fallback writes synchronously if Redis fails.
        norm_pairs = await db_write_events.save_cleaning_and_classification(
            turn_id=turn_id,
            cleaned_list=llmCleanResponse.clean_text,
            normalized_list=llmCleanResponse.normalized_text,
            is_small_talk=llmCleanResponse.is_small_talk,
            calming_response=llmCleanResponse.calming_response,
            small_talk_response=llmCleanResponse.small_talk_response,
            classification=llmCleanResponse.classification,
            needs_web_search=llmCleanResponse.needs_web_search,
            clean_retry=clean_retry,
            clean_repaired=clean_repaired,
            clean_reask=False,
            perf_trace=trace,
        )
        trace.set_metadata(
            clean_items=len(llmCleanResponse.clean_text or []),
            classification_items=len(llmCleanResponse.classification or []),
            needs_web_search=llmCleanResponse.needs_web_search,
            is_small_talk=llmCleanResponse.is_small_talk,
            clean_retry=clean_retry,
            clean_repaired=clean_repaired,
            clean_reask=False,
        )

    direct_routing_started_ms = trace.elapsed_ms() if trace.enabled else None
    with trace.span("direct_return_checks"):
        mainClassification = get_priority_intent(llmCleanResponse.classification, session=session)

    if mainClassification:
        match mainClassification.intent:
            case MainIntentGroup.INFORM_INTENT:
                if(mainClassification.category == InformIntent.SYMPTOM_INFORM):
                    session.symptomList = extract_symptoms(llmCleanResponse.classification)

                    response_msg = WSResponseStream(
                        requestId=msg.requestId,
                        data=StreamData(
                            chunk= llmCleanResponse.calming_response ,
                            isFinal=False
                        )
                    )
                    await _send_json_response(ws, response_msg.model_dump(), trace, "symptom_calming_chunk")
                    await _send_json_response(
                        ws,
                        WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                        trace,
                        "symptom_calming_final",
                        final=True,
                    )

                    ### History update 2:
                    with trace.span("chat_history_add_assistant_temp"):
                        await chat_history.add_assistant_message_temp(session, llmCleanResponse.calming_response, turn_id=turn_id)
                    await session_manager.update_fields(session.patientId, {
                        "symptomList": session.symptomList,
                    })
                    await finalize_turn(llmCleanResponse.calming_response, route="symptom_calming")
                    return
                
            case MainIntentGroup.COMMAND_INTENT:

                match mainClassification.category:

                    case CommandIntent.MANUAL_RECORDING_CMD:
                        await startManualRecording()
                        return
                    
                    case CommandIntent.STICKER_ORDER_CMD:
                        await startStickerOrder()
                        return
                    
                    case CommandIntent.SHOW_HEART_TRACE_CMD:
                        await startShowHeart()
                        return

                    case CommandIntent.REMIND_RECONNECT_BUG_CMD:
                        await startReconnectReminder()
                        return

                    case CommandIntent.BUGSY_CONTROL_CMD:
                        match mainClassification.subcategory:
                            case BugsyControlCmdSub.REPEAT_TALK:
                                lastMessage = await chat_history.get_last_assistant_message(session.patientId)
                                response_msg = WSResponseStream(
                                    requestId=msg.requestId,
                                    data=StreamData(
                                        chunk= f"Sure, here’s what I mentioned earlier: {lastMessage}" ,
                                        isFinal=False
                                    )
                                )
                                await _send_json_response(ws, response_msg.model_dump(), trace, "repeat_talk_chunk")
                                await _send_json_response(
                                    ws,
                                    WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                                    trace,
                                    "repeat_talk_final",
                                    final=True,
                                )

                                ### History update 2:
                                with trace.span("chat_history_add_assistant_temp"):
                                    await chat_history.add_assistant_message_temp(session, lastMessage, turn_id=turn_id)
                                await finalize_turn(lastMessage, route="repeat_talk")
                                return

                            case BugsyControlCmdSub.REPEAT_MANUAL_RECORDING:
                                await startManualRecording()
                                return

                            case BugsyControlCmdSub.REPEAT_SHOW_HEART_TRACE:
                                await startShowHeart()
                                return

                            case BugsyControlCmdSub.REPEAT_STICKER_ORDER:
                                await startStickerOrder()
                                return
                            
                    case CommandIntent.CONTACT_MOBILE_CMD:
                        await openDialerMobile(mainClassification.subcategory)
                        return 

                    case CommandIntent.ASKING_HUMAN_CMD:
                        await connectToHumanCount(True)
                        return
                            
                    
            case MainIntentGroup.QUESTION_INTENT:
                if(mainClassification.category == QuestionIntent.BUGSY_CONTROL_Q):
                    questionCommandResp = ""
                    match mainClassification.subcategory:
                        case BugsyControlQSub.REPEAT_MANUAL_RECORDING:
                            questionCommandResp = "Sure thing. Do you want me to start a manual recording now?"

                        case BugsyControlQSub.REPEAT_SHOW_HEART_TRACE:
                            questionCommandResp = "Sure, I can do that. Do you want me to show it again now?"

                        case BugsyControlQSub.REPEAT_STICKER_ORDER:
                            questionCommandResp = "No worries at all. Should I begin the sticker order again?"

                    if(questionCommandResp != ""):
                        response_msg = WSResponseStream(
                                requestId=msg.requestId,
                                data=StreamData(
                                    chunk= questionCommandResp ,
                                    isFinal=False
                                )
                            )
                        await _send_json_response(ws, response_msg.model_dump(), trace, "bugsy_control_question_chunk")
                        await _send_json_response(
                            ws,
                            WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                            trace,
                            "bugsy_control_question_final",
                            final=True,
                        )

                        ### History update 2:
                        with trace.span("chat_history_add_assistant_temp"):
                            await chat_history.add_assistant_message_temp(session, questionCommandResp, turn_id=turn_id)
                        await finalize_turn(questionCommandResp, route="bugsy_control_question")
                        return
                elif(mainClassification.category == QuestionIntent.ASKING_HUMAN_Q):
                    await connectToHumanCount()
                elif(mainClassification.category == QuestionIntent.REMIND_RECONNECT_BUG_Q):
                    _, reminder_period_text = getReconnectReminderPeriod()
                    reconnectReminderResp = f"Sure, would you like me to remind you to reconnect the Bug in {reminder_period_text}?"

                    response_msg = WSResponseStream(
                        requestId=msg.requestId,
                        data=StreamData(
                            chunk=reconnectReminderResp,
                            isFinal=False
                        )
                    )
                    await _send_json_response(ws, response_msg.model_dump(), trace, "reconnect_question_chunk")
                    await _send_json_response(
                        ws,
                        WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                        trace,
                        "reconnect_question_final",
                        final=True,
                    )

                    with trace.span("chat_history_add_assistant_temp"):
                        await chat_history.add_assistant_message_temp(session, reconnectReminderResp, turn_id=turn_id)
                    await finalize_turn(reconnectReminderResp, route="reconnect_reminder_question")
                    return

    # checking the connectivity data
    if(check_connectivity_data_needed(llmCleanResponse.classification)):

        #send filler until search
        response_msg = WSResponse(
            type= MessageType.PROCESS_CONNECTIVITY_FILLER,
            requestId=msg.requestId,
            data= ConnectivityFiller(
                message= ""
            )
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "connectivity_filler")

        #Only set in this path because we are expecting another message from device
        session.lastRequestId = msg.requestId
        session.lastLlmOutput = llmCleanResponse
        session.lastTranscription = transcription
        session.lastNormPairs = norm_pairs
        session.lastTurnId = turn_id
        await session_manager.update_fields(session.patientId, {
            "lastRequestId": session.lastRequestId,
            "lastLlmOutput": session.lastLlmOutput.model_dump(),
            "lastTranscription": session.lastTranscription,
            "lastNormPairs": [list(pair) for pair in session.lastNormPairs],
            "lastTurnId": session.lastTurnId,
        })

        record_direct_routing_pipeline()
        trace.set_route("connectivity_wait")
        trace.set_status("waiting_connectivity")
        return

    # checking classification only on cancel a commamd
    if(check_only_cancel_reconnect_reminder_command(llmCleanResponse.classification)):
        await cancelReconnectReminder()
        return

    if(check_only_cancel_command(llmCleanResponse.classification)):
        resp = "All good, I won't go ahead. I'm here if you need anything else."
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk= resp ,
                isFinal=False
            )
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "cancel_command_chunk")
        await _send_json_response(
            ws,
            WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
            trace,
            "cancel_command_final",
            final=True,
        )

        ### History update 2:
        with trace.span("chat_history_add_assistant_temp"):
            await chat_history.add_assistant_message_temp(session, resp, turn_id=turn_id)
        await finalize_turn(resp, route="cancel_command")
        return
                        
    
    ### Check user don't need to talk anymore                
    if(check_stop_conversation(llmCleanResponse.classification)):
        await processEndTalk()
        return

    # check of only general small talk
    isGeneralSmallTalk = check_only_general_small_talk(llmCleanResponse.classification)

    if(isGeneralSmallTalk and llmCleanResponse.is_small_talk):
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk= llmCleanResponse.small_talk_response,
                isFinal=False
            )
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "small_talk_openai_chunk")
        await _send_json_response(
            ws,
            WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
            trace,
            "small_talk_openai_final",
            final=True,
        )

        ### History update 2:
        with trace.span("chat_history_add_assistant_temp"):
            await chat_history.add_assistant_message_temp(session, llmCleanResponse.small_talk_response, turn_id=turn_id)
        if not (
            config.MEMORY_PROMPT_INJECTION_ENABLED
            and llmCleanResponse.memory_relevance in ("helpful", "required")
        ):
            with trace.span("small_talk_cache_save"):
                small_talk_entries = small_talk_cache.build_entries_from_openai(
                    transcription,
                    llmCleanResponse,
                )
                small_talk_cache_queued = await db_write_events.save_small_talk_cache_entries(
                    small_talk_entries,
                    fallback=lambda: small_talk_cache.save_entries_to_db(small_talk_entries),
                    perf_trace=trace,
                )
                if small_talk_cache_queued:
                    try:
                        await small_talk_cache.upsert_entries(small_talk_entries)
                    except Exception:
                        logger.exception("Small-talk cache memory update failed after queue")
        await finalize_turn(llmCleanResponse.small_talk_response, route="small_talk_openai")
        return

    record_direct_routing_pipeline()
    semantic_cache_pipeline_started_ms = trace.elapsed_ms() if trace.enabled else None
    memory_cache_bypass = should_bypass_semantic_cache(
        llmCleanResponse.memory_relevance,
        config.MEMORY_PROMPT_INJECTION_ENABLED,
    )
    trace.set_metadata(
        memory_relevance=llmCleanResponse.memory_relevance,
        cache_bypass_reason=(
            f"memory_{llmCleanResponse.memory_relevance}" if memory_cache_bypass else None
        ),
    )

    async def recall_after_classification() -> MemoryRecall:
        classification_labels = ", ".join(
            f"{item.intent}/{item.category}/{item.subcategory or '-'}"
            for item in llmCleanResponse.classification
        )
        query = (
            f"Raw user text: {transcription}\n"
            f"Normalized: {'; '.join(llmCleanResponse.normalized_text)}\n"
            f"Classifications: {classification_labels}"
        )
        with trace.span("memory_recall_post_classification"):
            result = await memory_service.recall(
                patient_id=session.patientId,
                query=query,
                budget="mid",
                top_k=6,
                max_tokens=800,
                timeout_s=config.MEMORY_POST_RECALL_TIMEOUT_S,
            )
        result.facts = deduplicate_facts(
            result.facts,
            seen_ids=(
                [fact.memory_id for fact in pre_memory_recall.facts]
                if llmCleanResponse.memory_relevance in ("helpful", "required")
                else []
            ),
        )
        trace.set_metadata(
            memory_post_status=result.status,
            memory_post_result_count=len(result.facts),
            memory_post_latency_ms=round(result.latency_ms, 2),
        )
        return result

    if memory_cache_bypass:
        post_memory_recall = await recall_after_classification()

    multi_cache_result = None
    if memory_cache_bypass:
        can_multi_lookup, multi_cache_status = False, "bypassed_patient_memory"
    else:
        can_multi_lookup, multi_cache_status = semantic_cache.can_lookup_many(llmCleanResponse)
    if can_multi_lookup:
        with trace.span("semantic_cache_lookup_multi"):
            multi_cache_result, _, multi_cache_status = await semantic_cache.lookup_many(
                llmCleanResponse,
                mark_hits=False,
                perf_trace=trace,
            )
    trace.set_metadata(
        multi_semantic_cache_status=multi_cache_status,
        multi_semantic_cache_hit=multi_cache_result is not None,
    )
    logger.info("Multi semantic cache status: %s", multi_cache_status)

    if multi_cache_result is not None:
        combined_response, combiner_status, selected_count, skipped_similar_count = (
            semantic_cache.combine_many_deterministically(
                multi_cache_result,
                perf_trace=trace,
            )
        )
        trace.set_metadata(
            deterministic_combiner_status=combiner_status,
            deterministic_combiner_selected_count=selected_count,
            deterministic_combiner_skipped_similar_count=skipped_similar_count,
        )
        logger.info("Deterministic cache combiner status: %s", combiner_status)

        if combined_response is not None:
            with trace.span("semantic_cache_mark_multi_hits"):
                await db_write_events.mark_semantic_cache_hits(
                    multi_cache_result.cache_ids,
                    fallback=lambda: semantic_cache.mark_cache_hits(multi_cache_result.cache_ids, perf_trace=trace),
                    perf_trace=trace,
                )

            response_msg = WSResponseStream(
                requestId=msg.requestId,
                data=StreamData(
                    chunk=combined_response,
                    isFinal=False
                )
            )
            with trace.span("semantic_cache_multi_response_send"):
                await _send_json_response(ws, response_msg.model_dump(), trace, "semantic_cache_multi_chunk")
                await _send_json_response(
                    ws,
                    WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                    trace,
                    "semantic_cache_multi_final",
                    final=True,
                )

            kb_item_ids = multi_cache_result.kb_item_ids
            with trace.span("chat_history_add_assistant_temp"):
                await chat_history.add_assistant_message_temp(session, combined_response, turn_id=turn_id)
            record_semantic_cache_pipeline()
            await finalize_turn(
                combined_response,
                semantic_cache_hit=True,
                semantic_cache_score=multi_cache_result.min_score,
                semantic_cache_mode="multi_deterministic_combined",
                semantic_cache_ids=multi_cache_result.cache_ids,
                semantic_cache_combiner_model=DETERMINISTIC_COMBINER_MODEL,
                route="semantic_cache_multi_deterministic_combined",
            )
            return

    if memory_cache_bypass:
        cache_result, cache_candidate, cache_status = None, None, "bypassed_patient_memory"
    else:
        with trace.span("semantic_cache_lookup_single"):
            cache_result, cache_candidate, cache_status = await semantic_cache.lookup(
                llmCleanResponse,
                mark_hits=False,
                perf_trace=trace,
            )
    trace.set_metadata(
        semantic_cache_status=cache_status,
        semantic_cache_hit=cache_result is not None,
    )
    logger.info("Semantic cache status: %s", cache_status)

    if cache_result is not None:
        await db_write_events.mark_semantic_cache_hits(
            [cache_result.cache_id],
            fallback=lambda: semantic_cache.mark_cache_hits([cache_result.cache_id], perf_trace=trace),
            perf_trace=trace,
        )
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk=cache_result.response_text,
                isFinal=False
            )
        )
        with trace.span("semantic_cache_single_response_send"):
            await _send_json_response(ws, response_msg.model_dump(), trace, "semantic_cache_single_chunk")
            await _send_json_response(
                ws,
                WSResponseStreamFinal(requestId=msg.requestId).model_dump(),
                trace,
                "semantic_cache_single_final",
                final=True,
            )

        with trace.span("chat_history_add_assistant_temp"):
            await chat_history.add_assistant_message_temp(session, cache_result.response_text, turn_id=turn_id)
        kb_item_ids = cache_result.kb_item_ids or []
        record_semantic_cache_pipeline()
        await finalize_turn(
            cache_result.response_text,
            semantic_cache_hit=True,
            semantic_cache_id=cache_result.cache_id,
            semantic_cache_score=cache_result.score,
            semantic_cache_mode="single",
            semantic_cache_ids=[cache_result.cache_id],
            route="semantic_cache_single",
        )
        return

    ### Anythig not under priority list or small talk
    record_semantic_cache_pipeline()
    if post_memory_recall.status == "not_run":
        post_memory_recall = await recall_after_classification()
    pre_facts_for_response = (
        pre_memory_recall.facts
        if llmCleanResponse.memory_relevance in ("helpful", "required")
        else []
    )
    final_memory_facts = deduplicate_facts(
        [*pre_facts_for_response, *post_memory_recall.facts]
    )
    with trace.span("handle_general_intent"):
        await handleGeneralIntent(
            requestId= msg.requestId,
            ws=ws,
            raw_text=transcription,
            llmOutput=llmCleanResponse,
            norm_pairs=norm_pairs,
            turn_id=turn_id,
            session=session,
            semantic_cache_candidate=cache_candidate,
            memory_facts=final_memory_facts,
            perf_trace=trace,
        )
            
    
async def handleGeneralIntent(
        requestId: str, ws: WebSocket, raw_text:str, 
        llmOutput: OpenAICleanResponse, norm_pairs: List[Tuple[Any, str]], 
        turn_id:Any, session: BugsySession, connectivityData: ConnectivityData = None,
        semantic_cache_candidate: Optional[SemanticCacheCandidate] = None,
        memory_facts: Optional[List[MemoryFact]] = None,
        perf_trace=None):
    trace = perf_trace or performance_traces.noop()
    ##classification and normalization most of the time correlated. but not all the time.
    ##cannot risk the prompt with another clssification for normlized text
    ##so searching all queries in faiss

    ##Build KB Context if needed
    logger.debug("Handling general intent")
    if llmOutput is None:
        logger.warning(
            "Skipping general intent because llmOutput is missing for patient_id=%s request_id=%s",
            session.patientId,
            requestId,
        )
        return

    if norm_pairs is None:
        logger.warning(
            "Skipping general intent because norm_pairs are missing for patient_id=%s request_id=%s",
            session.patientId,
            requestId,
        )
        return

    kbContext = []
    kb_item_ids = []
    if(check_need_to_search_kb(llmOutput.classification)):
        with trace.span("kb_search", normalized_query_count=len(norm_pairs or [])):
            answers = []
            seenId = set()

            for norm_id, normalizedText in norm_pairs:
                results = kb_service.search_best_answer(normalizedText.lower())
                logger.debug("====== KB RESULTS =====")
                for result in results:
                    logger.info(result["id"][:30]+ " | question: " + result["question"][:30]+ " | answer: "+ result["short_answer"][:50]+" | score: "+ str(result["score"]))
                    if result["id"] not in seenId:
                        seenId.add(result["id"])
                        answers.append(result["short_answer"])
                logger.debug("====== KB RESULTS END =====")

        kbContext.extend(answers)
        kb_item_ids = sorted(seenId)
        trace.set_metadata(kb_item_count=len(kb_item_ids), kb_context_count=len(kbContext))
        
    
    llmResponse = ""
    response_source = "general_llm"
    memory_context = ""
    if config.MEMORY_PROMPT_INJECTION_ENABLED:
        memory_context = format_memory_context(memory_facts or [], 800)
    memory_influenced = bool(memory_context)
    trace.set_metadata(
        memory_prompt_injected=memory_influenced,
        memory_prompt_result_count=len(memory_facts or []) if memory_influenced else 0,
    )

    if(check_need_to_search_web(llmOutput)):
        response_source = "general_web_search"
        trace.set_route("general_web_search")
        logger.info("🌏 General Web Search Path")
        webFiller = random.choice(WEB_SEARCH_FILLER_LONG)
        with trace.span("chat_history_add_web_filler_temp"):
            await chat_history.add_assistant_message_temp(session, webFiller, turn_id=turn_id)

        with trace.span("chat_history_get_full"):
            previousChat = await chat_history.get_history(session.patientId) + await chat_history.get_history_temp(session.patientId)

        #send filler until search
        response_msg = WSResponse(
            type= MessageType.PROCESS_WEB_FILLER,
            requestId=requestId,
            data= WebSearchFiller(
                message= webFiller
            )
        )
        await _send_json_response(ws, response_msg.model_dump(), trace, "web_filler")

        logger.info("Started web search")
        
        with trace.span("openai_web_stream"):
            async for phrase in llm.web_search_response(
                chat_history=previousChat,
                memory_context=memory_context,
                perf_trace=trace,
            ):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=requestId,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False,
                    )
                )
                await _send_json_response(ws, response_msg.model_dump(), trace, "openai_web_chunk")
        if trace.enabled:
            trace.record_final_response("openai_web_stream_complete")
    else:
        response_source = "general_llm"
        trace.set_route("general_llm")
        logger.info("📂 General NON-Web Search Path")
        with trace.span("chat_history_get_full"):
            previousChat = await chat_history.get_history(session.patientId) + await chat_history.get_history_temp(session.patientId)
        context = build_additional_context(classifications= llmOutput.classification, session=session)

        context.extend(kbContext)

        with trace.span("openai_general_stream", context_items=len(context)):
            async for phrase in llm.stream_response_phrases(
                chat_history=previousChat,
                context=context,
                memory_context=memory_context,
                perf_trace=trace,
            ):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=requestId,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False
                    )
                )
                await _send_json_response(ws, response_msg.model_dump(), trace, "openai_general_chunk")


        await _send_json_response(
            ws,
            WSResponseStreamFinal(requestId=requestId).model_dump(),
            trace,
            "openai_general_final",
            final=True,
        )

    ### History update 2:
    with trace.span("chat_history_add_assistant_temp"):
        await chat_history.add_assistant_message_temp(session, llmResponse, turn_id=turn_id)

    ## DB update 3 is queued after start_turn; fallback writes synchronously if Redis fails.
    await db_write_events.finish_turn(
        turn_id=turn_id,
        llm_response=llmResponse,
        kb_item_ids=kb_item_ids or None,
        response_source=response_source,
        perf_trace=trace,
    )

    combinable_answer = None
    if semantic_cache_candidate is not None and not memory_influenced:
        combinable_answer, combinable_status = await llm.generate_combinable_answer(
            llmResponse,
            perf_trace=trace,
        )
        trace.set_metadata(combinable_answer_status=combinable_status)
    else:
        logger.info("Semantic cache save skipped before enqueue: candidate missing")

    if memory_influenced:
        cache_save_queued = False
        logger.info("Semantic cache save skipped because patient memory influenced response")
    else:
        cache_save_queued = await db_write_events.save_semantic_cache(
            candidate=semantic_cache_candidate,
            response_text=llmResponse,
            combinable_answer=combinable_answer,
            kb_item_ids=kb_item_ids or None,
            fallback=lambda: semantic_cache.save(
                candidate=semantic_cache_candidate,
                response_text=llmResponse,
                combinable_answer=combinable_answer,
                kb_item_ids=kb_item_ids or None,
                perf_trace=trace,
            ),
            perf_trace=trace,
        )
    if semantic_cache_candidate is not None:
        await db_write_events.update_openai_token_usage(turn_id=turn_id, perf_trace=trace)
    logger.info("Semantic cache save queue result: %s", cache_save_queued)
    trace.set_metadata(response_chars=len(llmResponse or ""))
    return
