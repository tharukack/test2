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
from app.utils.intent_utils import *
from app.services.query_logger_service import QueryLoggerService
from app.utils.text_templates import SHORT_FILLER, WEB_SEARCH_FILLER_LONG
from app.services.query_manager import QueryManager
from app.services.auth_service import AuthService
from app.services.semantic_response_cache_service import (
    SemanticCacheCandidate,
    SemanticResponseCacheService,
)
from app.services.small_talk_cache_service import SmallTalkCacheService
from app.services.local_qwen_combiner_service import (
    CachedAnswerForCombiner,
    LocalQwenCombinerService,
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
local_combiner = LocalQwenCombinerService()
local_combiner_semaphore = asyncio.Semaphore(max(1, config.LOCAL_COMBINER_MAX_CONCURRENCY))
chat_history = ChatHistoryManager()
logger_db = QueryLoggerService()
query_manager = QueryManager()
auth_service = AuthService()
keywordCorrector = KeywordCorrector( max_k_safe=1, max_k_agg=2)
session_manager.set_drop_hook(chat_history.drop)
chat_history.set_message_logger(logger_db)


def _extract_bearer_token(authorization_header: str | None) -> str | None:
    if not authorization_header:
        return None

    scheme, _, credentials = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not credentials.strip():
        return None

    return credentials.strip()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    pending_audio_meta = None
    session: BugsySession | None = None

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
                        if session.isPreviousRespSpoken:
                            await chat_history.add_to_history_from_temp(session)

                        session.isPreviousRespSpoken = False
                        await chat_history.clear_temp_history(session.patientId)
                        await session_manager.update_fields(session.patientId, {
                            "isPreviousRespSpoken": session.isPreviousRespSpoken,
                        })

                        transcription = msg.data.transcription
                        
                        async def process_current_query():
                            await handleProcessQuery(msg=msg, ws=ws, session= session, transcription=transcription)

                        await query_manager.submit(
                            device_id=session.patientId,
                            query_text=transcription,
                            process_fn=process_current_query,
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
                            msg.data.remainingMonitoringPeriod = (date.fromisoformat(msg.data.enrollmentEndDate) - today_date).days
                            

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
                        await logger_db.finish_turn(
                            turn_id=turn_id,
                            llm_response=assistant_message,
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
            print(f"Device disconnected: {session.patientId}")


async def await_final_and_process(ws: WebSocket, session: BugsySession, msg: WSMessage):
    try:
        full_text = await ws.app.state.asr_registry.await_final(
            session.patientId,
            msg.requestId,
            timeout_s=config.ASR_TIMEOUT_S
        )
        logger.info(f"✅ ASR: {full_text}")

        full_text = normalize_fillers(full_text)

        if msg.type == MessageType.PROCESS_AUDIO_AGREEMENT:
            llmAgreementResp: OpenAIAgreementDecision = await llm.classify_agreement(user_reply= full_text, assistant_question= msg.data.questionAsked)

            assistant_question = msg.data.questionAsked.strip()
            user_reply = full_text.strip()
            await chat_history.add_to_history_from_temp(session)
            await chat_history.clear_temp_history(session.patientId)
            turn_seed = assistant_question
            turn_id = await logger_db.start_turn(
                session_id=uuid.UUID(session.sessionId),
                request_id=msg.requestId or str(uuid.uuid4()),
                patient_id=session.patientId,
                raw_query=turn_seed,
            )
            if assistant_question:
                await chat_history.add_assistant_message(session, assistant_question, turn_id=turn_id)
            if user_reply:
                await chat_history.add_user_message(session, user_reply, turn_id=turn_id)

            logger.debug(f"Agreement resp: {llmAgreementResp.decision}")
            await logger_db.finish_turn(
                turn_id=turn_id,
                llm_response=llmAgreementResp.decision,
            )

            response_msg = WSResponse(
                type= MessageType.PROCESS_AGREEMENT,
                requestId=msg.requestId,
                data= AgreementData(
                    message= llmAgreementResp.decision
                )
            )

            await ws.send_json(response_msg.model_dump())
            return

        
        #If transcrption is empty return
        elif not full_text or not full_text.strip():
            response_msg = WSResponse(
                type= MessageType.PROCESS_FALSE_SPEECH,
                requestId=msg.requestId,
            )

            await ws.send_json(response_msg.model_dump())
            return

        full_text = keywordCorrector.correct(full_text)
        logger.info(f"✅ Corrected ASR: {full_text}")

        session.currentTranscription += full_text + " "
        await session_manager.update_fields(session.patientId, {
            "currentTranscription": session.currentTranscription,
        })

        # now run the same pipeline as PROCESS_QUERY
        await handle_process_query_submit(msg, ws, session, transcription=session.currentTranscription)

    except Exception as e:
        logger.exception(f"❌ await_final/process failed: {e}")

async def handle_process_query_submit(msg, ws, session, transcription: str = None):
    if session.isPreviousRespSpoken:
        await chat_history.add_to_history_from_temp(session)

    session.isPreviousRespSpoken = False
    await chat_history.clear_temp_history(session.patientId)
    await session_manager.update_fields(session.patientId, {
        "isPreviousRespSpoken": session.isPreviousRespSpoken,
    })

    # transcription = transcription or msg.data.transcription

    async def process_current_query():
        await handleProcessQuery(msg=msg, ws=ws, session=session, transcription=transcription)

    await query_manager.submit(
        device_id=session.patientId,
        query_text=transcription,
        process_fn=process_current_query,
    )

async def handleProcessQuery(msg: WSMessage, ws: WebSocket, session:BugsySession, transcription:str):
    
    logger.debug("Start handling query")

    kb_item_ids: list[str] = []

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
            small_talk_cache_score: Optional[float] = None):
        await logger_db.finish_turn(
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

        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        # await chat_history.add_assistant_message_temp(session, f"I started manual recording for you.", turn_id=turn_id)
        await finalize_turn("Going to start manual reocording.")
        return
    
    async def startStickerOrder():
        response_msg = WSResponse(
            type= MessageType.PROCESS_STICKER_ORDER,
            requestId=msg.requestId,
        )

        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        # await chat_history.add_assistant_message_temp(session, f"I started sticker order flow!", turn_id=turn_id)
        await finalize_turn("Going to start sticker order flow.")
        return
    
    async def startShowHeart():
        response_msg = WSResponse(
            type= MessageType.PROCESS_SHOW_HEART,
            requestId=msg.requestId,
        )

        await ws.send_json(response_msg.model_dump())
        await finalize_turn("Going to show heart trace on screen.")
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
                responseText=response_text
            )
        )

        await ws.send_json(response_msg.model_dump())
        await chat_history.add_assistant_message_temp(session, response_text, turn_id=turn_id)
        await finalize_turn(response_text)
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

        await ws.send_json(response_msg.model_dump())
        await finalize_turn("Going to open dialer on screen.")
        return
    
    async def connectToHumanCount(finalize:bool =False):
        response_msg = WSResponse(
            type= MessageType.PROCESS_CONNECT_HUMAN,
            requestId=msg.requestId,
            data= ConnectToHumanData(
                isCommand= finalize
            )
        )

        await ws.send_json(response_msg.model_dump())
        if(finalize):
            await finalize_turn("Asked for human assistance")
        return
    
    async def processEndTalk():
        response_msg = WSResponse(
            type= MessageType.PROCESS_END_TALK,
            requestId=msg.requestId,
        )
        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        await chat_history.add_assistant_message_temp(session, f"I stopped talking.", turn_id=turn_id)
        await finalize_turn("I stopped talking.")
        return
    

    ## DB update 1
    turn_id = await logger_db.start_turn(
        session_id=uuid.UUID(session.sessionId),
        request_id=msg.requestId,
        patient_id=session.patientId,
        raw_query=transcription,
        )

    ##trimming it because it is too long
    transcription = " ".join(transcription.split()[-250:])

    small_talk_cache_result, small_talk_cache_status = await small_talk_cache.lookup(transcription)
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
        await ws.send_json(response_msg.model_dump())
        await ws.send_json(WSResponseStreamFinal(requestId=msg.requestId).model_dump())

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
        )
        return

    llmCleanResponse: OpenAICleanResponse = await llm.clean_transcription(
        raw_text=transcription,
        chat_history=await chat_history.get_history(session.patientId),
    )
    
    ### History update 1: user query
    await chat_history.add_user_message_temp(session, transcription, turn_id=turn_id)
    logger.info(llmCleanResponse)

    ## DB update 2
    norm_pairs = await logger_db.save_cleaning_and_classification(
        turn_id = turn_id,
        cleaned_list = llmCleanResponse.clean_text,
        normalized_list = llmCleanResponse.normalized_text,
        is_small_talk = llmCleanResponse.is_small_talk,
        calming_response = llmCleanResponse.calming_response,
        small_talk_response = llmCleanResponse.small_talk_response,
        classification = llmCleanResponse.classification,
        needs_web_search = llmCleanResponse.needs_web_search
    )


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
                    await ws.send_json(response_msg.model_dump())
                    await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

                    ### History update 2:
                    await chat_history.add_assistant_message_temp(session, llmCleanResponse.calming_response, turn_id=turn_id)
                    await session_manager.update_fields(session.patientId, {
                        "symptomList": session.symptomList,
                    })
                    await finalize_turn(llmCleanResponse.calming_response)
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
                                        chunk= f"Sure mate, here’s what I mentioned earlier: {lastMessage}" ,
                                        isFinal=False
                                    )
                                )
                                await ws.send_json(response_msg.model_dump())
                                await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

                                ### History update 2:
                                await chat_history.add_assistant_message_temp(session, lastMessage, turn_id=turn_id)
                                await finalize_turn(lastMessage)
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
                            questionCommandResp = "Sure mate, I can do that. Do you want me to show it again now?"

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
                        await ws.send_json(response_msg.model_dump())
                        await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

                        ### History update 2:
                        await chat_history.add_assistant_message_temp(session, questionCommandResp, turn_id=turn_id)
                        await finalize_turn(questionCommandResp)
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
                    await ws.send_json(response_msg.model_dump())
                    await ws.send_json(WSResponseStreamFinal(requestId=msg.requestId).model_dump())

                    await chat_history.add_assistant_message_temp(session, reconnectReminderResp, turn_id=turn_id)
                    await finalize_turn(reconnectReminderResp)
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
        await ws.send_json(response_msg.model_dump())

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

        return

    # checking classification only on cancel a commamd
    if(check_only_cancel_command(llmCleanResponse.classification)):
        resp = "All good mate, I won't go ahead. I'm here if you need anything else."
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk= resp ,
                isFinal=False
            )
        )
        await ws.send_json(response_msg.model_dump())
        await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

        ### History update 2:
        await chat_history.add_assistant_message_temp(session, resp, turn_id=turn_id)
        await finalize_turn(resp)
        return
                        
    
    ### Check user don't need to talk anymore                
    if(check_stop_conversation(llmCleanResponse.classification)):
        await processEndTalk()
        return

    # check of only general small talk
    isGeneralSmallTalk = check_only_general_small_talk(llmCleanResponse.classification)
    isPureSmallTalk, _ = small_talk_cache.is_pure_small_talk(llmCleanResponse)

    if((isGeneralSmallTalk or isPureSmallTalk) and llmCleanResponse.is_small_talk):
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk= llmCleanResponse.small_talk_response,
                isFinal=False
            )
        )
        await ws.send_json(response_msg.model_dump())
        await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

        ### History update 2:
        await chat_history.add_assistant_message_temp(session, llmCleanResponse.small_talk_response, turn_id=turn_id)
        await small_talk_cache.save_from_openai(transcription, llmCleanResponse)
        await finalize_turn(llmCleanResponse.small_talk_response)
        return

    multi_cache_result, _, multi_cache_status = await semantic_cache.lookup_many(
        llmCleanResponse,
        mark_hits=False,
    )
    logger.info("Multi semantic cache status: %s", multi_cache_status)

    if multi_cache_result is not None:
        cached_answers = [
            CachedAnswerForCombiner(
                query=hit.candidate.normalized_query if hit.candidate is not None else "",
                response_text=hit.response_text,
                cache_id=str(hit.cache_id),
                score=hit.score,
            )
            for hit in multi_cache_result.hits
        ]
        async with local_combiner_semaphore:
            combined_response, combiner_status = await local_combiner.combine_cached_answers(
                raw_text=transcription,
                cached_answers=cached_answers,
            )
        logger.info("Local Qwen combiner status: %s", combiner_status)

        if combined_response is not None:
            await semantic_cache.mark_cache_hits(multi_cache_result.cache_ids)

            response_msg = WSResponseStream(
                requestId=msg.requestId,
                data=StreamData(
                    chunk=combined_response,
                    isFinal=False
                )
            )
            await ws.send_json(response_msg.model_dump())
            await ws.send_json(WSResponseStreamFinal(requestId=msg.requestId).model_dump())

            kb_item_ids = multi_cache_result.kb_item_ids
            await chat_history.add_assistant_message_temp(session, combined_response, turn_id=turn_id)
            await finalize_turn(
                combined_response,
                semantic_cache_hit=True,
                semantic_cache_score=multi_cache_result.min_score,
                semantic_cache_mode="multi_combined",
                semantic_cache_ids=multi_cache_result.cache_ids,
                semantic_cache_combiner_model=config.LOCAL_COMBINER_MODEL,
            )
            return

    cache_result, cache_candidate, cache_status = await semantic_cache.lookup(llmCleanResponse)
    logger.info("Semantic cache status: %s", cache_status)

    if cache_result is not None:
        response_msg = WSResponseStream(
            requestId=msg.requestId,
            data=StreamData(
                chunk=cache_result.response_text,
                isFinal=False
            )
        )
        await ws.send_json(response_msg.model_dump())
        await ws.send_json(WSResponseStreamFinal(requestId=msg.requestId).model_dump())

        await chat_history.add_assistant_message_temp(session, cache_result.response_text, turn_id=turn_id)
        await logger_db.finish_turn(
            turn_id=turn_id,
            llm_response=cache_result.response_text,
            kb_item_ids=cache_result.kb_item_ids,
            semantic_cache_hit=True,
            semantic_cache_id=cache_result.cache_id,
            semantic_cache_score=cache_result.score,
            semantic_cache_mode="single",
            semantic_cache_ids=[cache_result.cache_id],
        )
        return

    ### Anythig not under priority list or small talk
    await handleGeneralIntent(
        requestId= msg.requestId,
        ws=ws,
        raw_text=transcription,
        llmOutput=llmCleanResponse,
        norm_pairs=norm_pairs,
        turn_id=turn_id,
        session=session,
        semantic_cache_candidate=cache_candidate,
    )
            
    
async def handleGeneralIntent(
        requestId: str, ws: WebSocket, raw_text:str, 
        llmOutput: OpenAICleanResponse, norm_pairs: List[Tuple[Any, str]], 
        turn_id:Any, session: BugsySession, connectivityData: ConnectivityData = None,
        semantic_cache_candidate: Optional[SemanticCacheCandidate] = None):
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
        
    
    llmResponse = ""

    if(check_need_to_search_web(llmOutput)):
        logger.info("🌏 General Web Search Path")
        webFiller = random.choice(WEB_SEARCH_FILLER_LONG)
        await chat_history.add_assistant_message_temp(session, webFiller, turn_id=turn_id)

        previousChat = await chat_history.get_history(session.patientId) + await chat_history.get_history_temp(session.patientId)

        #send filler until search
        response_msg = WSResponse(
            type= MessageType.PROCESS_WEB_FILLER,
            requestId=requestId,
            data= WebSearchFiller(
                message= webFiller
            )
        )
        await ws.send_json(response_msg.model_dump())

        logger.error("STARTED WEB SEARCH")
        
        async for phrase in llm.web_search_response(chat_history= previousChat):
            llmResponse += phrase
            response_msg = WSResponseStream(
                requestId=requestId,
                data=StreamData(
                    chunk= phrase,
                    isFinal=False,
                )
            )
            await ws.send_json(response_msg.model_dump())
    else:
        logger.info("📂 General NON-Web Search Path")
        previousChat = await chat_history.get_history(session.patientId) + await chat_history.get_history_temp(session.patientId)
        context = build_additional_context(classifications= llmOutput.classification, session=session)

        context.extend(kbContext)

        async for phrase in llm.stream_response_phrases(chat_history= previousChat, context=context):
            llmResponse += phrase
            response_msg = WSResponseStream(
                requestId=requestId,
                data=StreamData(
                    chunk= phrase,
                    isFinal=False
                )
            )
            await ws.send_json(response_msg.model_dump())


        await ws.send_json(WSResponseStreamFinal(
            requestId= requestId).model_dump())

    ### History update 2:
    await chat_history.add_assistant_message_temp(session, llmResponse, turn_id=turn_id)

    ## DB update 3
    await logger_db.finish_turn(
        turn_id=turn_id,
        llm_response=llmResponse,
        kb_item_ids=kb_item_ids or None,
    )

    await semantic_cache.save(
        candidate=semantic_cache_candidate,
        response_text=llmResponse,
        kb_item_ids=kb_item_ids or None,
    )
    return
