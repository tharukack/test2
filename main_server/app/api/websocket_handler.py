from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.models.message_model import *
from app.services.classifier_service import classifier
from app.services.router_service import IntentRouter
from app.services.session.session_service import SessionManager
from app.services.session.bugsy_session import BugsySession
from app.services.llm_service_open_ai import LLMService
from app.utils.text_utils import clean_and_split_text
from app.utils.text_utils import parse_llm_json
from app.utils.text_utils import canonicalize_tokens
from app.services.kb_service_hybrid import KnowledgeBaseService
from app.types.enum_types import MainIntentGroup, QuestionIntent, SmallTalkQSub, InformIntent, CommandIntent, BugsyControlCmdSub, SocialIntent, BugsyControlQSub
from app.types.output_llm_type import OpenAICleanResponse, OpenAIWebSearchResponse
from app.services.chat_history_manager import ChatHistoryManager
from app.utils.intent_utils import get_priority_intent, extract_symptoms, check_need_to_search_kb, check_need_to_search_web, check_stop_conversation
from app.services.query_logger_service import QueryLoggerService
from app.utils.text_templates import WEB_SEARCH_FILLER, WEB_SEARCH_FILLER_LONG
from app.services.query_manager import QueryManager
from app.core.config import Config
import random
import time
import uuid
import logging
from typing import List, Dict, Tuple, Optional
import uuid, json, time


logger = logging.getLogger(__name__)
router = APIRouter()
session_manager = SessionManager()
intent_router = IntentRouter()
llm = LLMService()
kb_service = KnowledgeBaseService()
chat_history = ChatHistoryManager()
logger_db = QueryLoggerService()
query_manager = QueryManager()
config = Config()



@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()

    welcome_message = WSResponse(
        type=MessageType.STATUS,
        requestId="initial_msg",
        data= WelcomeData(message="Welcome to Bugsy Server")
    )

    await ws.send_json(welcome_message.model_dump())

    try:
        while True:
            message = await ws.receive()

            if "text" in message and message["text"] is not None:
                try:
                    raw = json.loads(message["text"])
                    msg = WSMessage(**raw)
                except Exception as e:
                    logger.error(f"❌ Invalid JSON message: {message['text']}")
                    logger.exception(e)
                    continue

                session = session_manager.register(
                    patient_id=msg.patientId,
                    ws=ws,
                )

                logger.debug("WebSocket JSON message: %s", raw)

                match msg.type:
                    case MessageType.PROCESS_QUERY:
                        if session.isPreviousRespSpoken:
                            chat_history.add_to_history_from_temp(session.patientId)

                        session.isPreviousRespSpoken = False
                        chat_history.clear_temp_history(session.patientId)

                        transcription = msg.data.transcription
                        
                        async def process_current_query():
                            await handleProcessQuery(msg=msg, ws=ws, session= session, transcription=transcription)

                        await query_manager.submit(
                            device_id=session.patientId,
                            query_text=transcription,
                            process_fn=process_current_query,
                        )
                    
                    case MessageType.PROCESS_AUDIO:
                        
                        logger.error("Receiving audio bytes")

                        audio_bytes = await ws.receive_bytes()
                        await ws.app.state.asr_client.push_chunk(
                            session_id=session.patientId,
                            utterance_id=msg.requestId,
                            chunk_index= msg.data.chunkIndex,
                            is_final=msg.data.isFinal,
                            audio_bytes_wav_or_pcm=audio_bytes
                        )

                        # if this was final, wait for full transcript and trigger your existing flow
                        if bool(msg.data.isFinal):
                            full_text = await ws.app.state.asr_registry.await_final(
                                session.patientId,
                                msg.requestId,
                                timeout_s=config.ASR_TIMEOUT_S
                            )
                            logger.error(f"Need to process query {full_text}")

                            
                            # ASR DONE Start process query
                            if session.isPreviousRespSpoken:
                                chat_history.add_to_history_from_temp(session.patientId)

                            session.isPreviousRespSpoken = False
                            chat_history.clear_temp_history(session.patientId)

                            transcription = full_text
                            
                            async def process_current_query():
                                await handleProcessQuery(msg=msg, ws=ws, session= session, transcription=transcription)

                            logger.error("BBBB")

                            await query_manager.submit(
                                device_id=session.patientId,
                                query_text=transcription,
                                process_fn=process_current_query,
                            )

                            logger.error("AAAA")


                    case MessageType.ACK_USER_SPEAKING:
                        logger.info("Bugsy Lisening")

                    case MessageType.ACK_BUGSY_SPEAKING:
                        logger.info("Bugsy Speaking")
                        session.isPreviousRespSpoken = True

                    case _:
                        # Handle unknown or error message types
                        response_msg = WSMessage(
                            type=MessageType.ERROR,
                            requestId=msg.requestId or str(uuid.uuid4()),
                            patientId=session.patientId,
                            data={"message": f"Unhandled message type: {msg.type}"}
                        )
                        await ws.send_json(response_msg.model_dump())

            else:
                logger.warning(f"⚠️ Unknown websocket payload: {message}")

    except WebSocketDisconnect:
        session_manager.unregister(session.patientId)
        print(f"Device disconnected: {session.patientId}")


async def handleProcessQuery(msg: WSMessage, ws: WebSocket, session:BugsySession, transcription:str):

    ### Command set #####
    async def startManualRecording():
        symptomList = extract_symptoms(llmCleanResponse.classification)
        response_msg = WSResponse(
            type= MessageType.PROCESS_MANUAL_REC,
            requestId=msg.requestId,
            data= ManualRecordingData(
                message= "",
                symptoms= symptomList
            )
        )

        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId,f"I started manual recording for you.")
        return
    
    async def startStickerOrder():
        response_msg = WSResponse(
            type= MessageType.PROCESS_STICKER_ORDER,
            requestId=msg.requestId,
        )

        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId,f"I started sticker order flow!")
        return
    
    async def startShowHeart():
        response_msg = WSResponse(
            type= MessageType.PROCESS_SHOW_HEART,
            requestId=msg.requestId,
        )

        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId,f"I started showing heart trace on screen.")
        return
    
    async def processEndTalk():
        response_msg = WSResponse(
            type= MessageType.PROCESS_END_TALK,
            requestId=msg.requestId,
        )
        await ws.send_json(response_msg.model_dump())

        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId,f"I stopped talking.")
        return
    

    ## DB update 1
    turn_id = await logger_db.start_turn(
        request_id=msg.requestId,
        patient_id=session.patientId,
        raw_query=transcription,
        )

    llmCleanResponse: OpenAICleanResponse = await llm.clean_transcription(raw_text=transcription, chat_history= chat_history.get_history(session.patientId))
    
    ### History update 1: user query
    chat_history.add_user_message_temp(session.patientId, transcription)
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

    

    mainClassification = get_priority_intent(llmCleanResponse.classification)

    if mainClassification:
        match mainClassification.intent:
            case MainIntentGroup.INFORM_INTENT:
                if(mainClassification.category == InformIntent.SYMPTOM_INFORM):
                    symptomList = extract_symptoms(llmCleanResponse.classification)

                    response_msg = WSResponse(
                        type= MessageType.PROCESS_MANUAL_REC,
                        requestId=msg.requestId,
                        data= ManualRecordingData(
                            message= llmCleanResponse.calming_response,
                            symptoms= symptomList
                        )
                    )
                    
                    await ws.send_json(response_msg.model_dump())

                    ### History update 2:
                    chat_history.add_assistant_message_temp(session.patientId,f"{llmCleanResponse.calming_response} I started manual recording for you.")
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
                    
                    case CommandIntent.CANCEL_MANUAL_RECORDING_CMD | CommandIntent.CANCEL_SHOW_HEART_TRACE_CMD | CommandIntent.CANCEL_STICKER_ORDER_CMD:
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
                        chat_history.add_assistant_message_temp(session.patientId,resp)
                        return

                    case CommandIntent.BUGSY_CONTROL_CMD:
                        match mainClassification.subcategory:
                            case BugsyControlCmdSub.REPEAT_TALK:
                                lastMessage =chat_history.get_last_assistant_message(session.patientId)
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
                                chat_history.add_assistant_message_temp(session.patientId,lastMessage)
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
                            

                    case CommandIntent.UNSUPPORTED_CMD:
                      
                        textResp = "Ah, It is not quite in my toolbox yet!. Is there something else I can help you with?"
                        response_msg = WSResponseStream(
                            requestId=msg.requestId,
                            data=StreamData(
                                chunk= textResp,
                                isFinal=False
                            )
                        )
                        await ws.send_json(response_msg.model_dump())
                        await ws.send_json(WSResponseStreamFinal(requestId= msg.requestId).model_dump())

                        ### History update 2:
                        chat_history.add_assistant_message_temp(session.patientId,textResp)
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
                        chat_history.add_assistant_message_temp(session.patientId,questionCommandResp)
                        return
                        
    
    ### Check user don't need to talk anymore                
    if(check_stop_conversation(llmCleanResponse.classification)):
        await processEndTalk()
        return
                                

    if(llmCleanResponse.is_small_talk):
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
        chat_history.add_assistant_message_temp(session.patientId,llmCleanResponse.small_talk_response)
        return

    ### Anythig not under priority list or small talk
    await handleGeneralIntent(msg= msg, ws=ws, raw_text=transcription, llmOutput=llmCleanResponse, norm_pairs=norm_pairs, turn_id=turn_id, session=session)
            
    
async def handleGeneralIntent(msg: WSMessage, ws: WebSocket, raw_text:str, llmOutput: OpenAICleanResponse, norm_pairs: List[Tuple[Any, str]], turn_id:Any, session: BugsySession):
    ##classification and normalization most of the time correlated. but not all the time.
    ##cannot risk the prompt with another clssification for normlized text
    ##so searching all queries in faiss

    if(check_need_to_search_kb(llmOutput.classification)):

        answers = []

        for norm_id, normalizedText in norm_pairs:
            results = kb_service.search_best_answer(normalizedText.lower())
            logger.debug("====== KB RESULTS =====")
            for result in results:
                logger.info(result["id"][:30]+ " | question: " + result["question"][:30]+ " | answer: "+ result["short_answer"][:50]+" | score: "+ str(result["score"]))
                answers.append(result["short_answer"])
            logger.debug("====== KB RESULTS END =====")

            result_ids =[]
            result_questions = []
            result_scores = []

            for r in results:
                result_ids.append(r["id"])
                result_questions.append(r["question"])
                result_scores.append(r["score"])


            ## DB update 3
            # log KB run + top results
            await logger_db.save_kb_search_run(
                turn_id=turn_id,
                norm_id=norm_id,
                query_text=normalizedText.lower(),
                results_ids= result_ids,
                results_questions= result_questions,
                results_scores= result_scores
            )

        llmResponse = ""

        previousChat = chat_history.get_history(session.patientId)+ chat_history.get_history_temp(session.patientId)

        async for phrase in llm.stream_response_phrases(context=answers, chat_history= previousChat):
            llmResponse += phrase
            response_msg = WSResponseStream(
                requestId=msg.requestId,
                data=StreamData(
                    chunk= phrase,
                    isFinal=False
                )
            )
            await ws.send_json(response_msg.model_dump())

        await ws.send_json(WSResponseStreamFinal(
            requestId= msg.requestId).model_dump())
        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId, llmResponse)

        ## DB update 4
        await logger_db.finish_turn(
            turn_id=turn_id,
            llm_response=llmResponse,
        )
        return
        
    else:
        llmResponse = ""

        if(check_need_to_search_web(llmOutput)):
            logger.info("General Web Search Path")
            webFiller = random.choice(WEB_SEARCH_FILLER_LONG)
            chat_history.add_assistant_message_temp(device_id=session.patientId, message=webFiller)

            previousChat = chat_history.get_history(session.patientId)+ chat_history.get_history_temp(session.patientId)

            #send filler until search
            response_msg = WSResponse(
                type= MessageType.PROCESS_WEB_FILLER,
                requestId=msg.requestId,
                data= WebSearchFiller(
                    message= webFiller
                )
            )
            await ws.send_json(response_msg.model_dump())

            logger.error("STARTED WEB SEARCH")
            
            async for phrase in llm.web_search_response(chat_history= previousChat):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=msg.requestId,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False,
                    )
                )
                await ws.send_json(response_msg.model_dump())
        else:
            logger.info("General NON-Web Search Path")
            previousChat = chat_history.get_history(session.patientId)+ chat_history.get_history_temp(session.patientId)

            async for phrase in llm.stream_response_phrases(chat_history= previousChat, context=[]):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=msg.requestId,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False
                    )
                )
                await ws.send_json(response_msg.model_dump())


        await ws.send_json(WSResponseStreamFinal(
            requestId= msg.requestId).model_dump())

        ### History update 2:
        chat_history.add_assistant_message_temp(session.patientId, llmResponse)

        ## DB update 3
        await logger_db.finish_turn(
            turn_id=turn_id,
            llm_response=llmResponse,
        )
        return

