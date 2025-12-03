from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.models.message_model import *
from app.services.classifier_service import classifier
from app.services.router_service import IntentRouter
from app.services.session_service import SessionManager
from app.services.llm_service_open_ai import LLMService
from app.utils.text_utils import clean_and_split_text
from app.utils.text_utils import parse_llm_json
from app.utils.text_utils import canonicalize_tokens
from app.services.kb_service_hybrid import KnowledgeBaseService
from app.types.enum_types import MainIntentGroup, QuestionIntent, SmallTalkQSub, InformIntent, CommandIntent
from app.types.output_llm_type import OpenAICleanResponse, OpenAIWebSearchResponse
from app.services.chat_history_manager import ChatHistoryManager
from app.utils.intent_utils import get_priority_intent, extract_symptoms, check_need_to_search_kb
from app.services.query_logger_service import QueryLoggerService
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

patientId = "1" ##temp


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    device_id = None

    welcome_message = WSResponse(
        type=MessageType.STATUS,
        requestId="initial_msg",
        device_id= "initial_device",
        data= WelcomeData(message="Welcome to Bugsy Server")
    )

    await ws.send_json(welcome_message.model_dump())

    try:
        while True:
            raw = await ws.receive_json()
            msg = WSMessage(**raw)
            device_id = msg.device_id
            session_manager.register(device_id, ws)

            logger.debug("Websocket Raw: %s", raw)

            if msg.type == MessageType.PROCESS_QUERY:
                await handleProcessQuery(msg=msg, ws=ws)

            else:
                # Handle unknown or error message types
                response_msg = WSMessage(
                    type=MessageType.ERROR,
                    request_id=msg.request_id or str(uuid.uuid4()),
                    device_id=device_id,
                    data={"message": f"Unhandled message type: {msg.type}"}
                )
                await ws.send_json(response_msg.model_dump())

            

    except WebSocketDisconnect:
        session_manager.unregister(device_id)
        print(f"Device disconnected: {device_id}")


async def handleProcessQuery(msg: WSMessage, ws: WebSocket):
    transcription = msg.data.transcription

    ## DB update 1
    turn_id = await logger_db.start_turn(
        request_id=msg.request_id,
        patient_id=patientId,
        device_id=msg.device_id,
        raw_query=transcription,
        session_id=msg.device_id
        )

    llmCleanResponse: OpenAICleanResponse = await llm.clean_transcription(raw_text=transcription, chat_history= chat_history.get_history(patientId))
    
    ### History update 1: user query
    chat_history.add_user_message(patientId, transcription)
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
                        requestId=msg.request_id,
                        data= ManualRecordingData(
                            message= llmCleanResponse.calming_response,
                            symptoms= symptomList
                        )
                    )
                    
                    await ws.send_json(response_msg.model_dump())

                    ### History update 2:
                    chat_history.add_assistant_message(patientId,f"{llmCleanResponse.calming_response} I started manual recording for you.")
                    return
                
            case MainIntentGroup.COMMAND_INTENT:

                match mainClassification.category:

                    case CommandIntent.MANUAL_RECORDING_CMD:
                        symptomList = extract_symptoms(llmCleanResponse.classification)
                        response_msg = WSResponse(
                            type= MessageType.PROCESS_MANUAL_REC,
                            requestId=msg.request_id,
                            data= ManualRecordingData(
                                message= "",
                                symptoms= symptomList
                            )
                        )

                        await ws.send_json(response_msg.model_dump())

                        ### History update 2:
                        chat_history.add_assistant_message(patientId,f"I started manual recording for you.")
                        return
                    
                    case CommandIntent.STICKER_ORDER_CMD:
                        response_msg = WSResponse(
                            type= MessageType.PROCESS_STICKER_ORDER,
                            requestId=msg.request_id,
                        )

                        await ws.send_json(response_msg.model_dump())

                        ### History update 2:
                        chat_history.add_assistant_message(patientId,f"I started sticker order flow!")
                        return
                    
                    case CommandIntent.SHOW_HEART_TRACE_CMD:
                        response_msg = WSResponse(
                            type= MessageType.PROCESS_SHOW_HEART,
                            requestId=msg.request_id,
                        )

                        await ws.send_json(response_msg.model_dump())

                        ### History update 2:
                        chat_history.add_assistant_message(patientId,f"I started showing heart trace on screen.")
                        return

                    case CommandIntent.BUGSY_CONTROL_CMD:
                        ## implement this later
                        print("later")
                        return
                    
                    case CommandIntent.UNSUPPORTED_CMD:
                      
                        textResp = "Ah, It is not quite in my toolbox yet!. Is there something else I can help you with?"
                        response_msg = WSResponseStream(
                            requestId=msg.request_id,
                            data=StreamData(
                                chunk= textResp,
                                isFinal=False
                            )
                        )
                        await ws.send_json(response_msg.model_dump())
                        await ws.send_json(WSResponseStreamFinal(requestId= msg.request_id).model_dump())

                        ### History update 2:
                        chat_history.add_assistant_message(patientId,textResp)
                        return
                                

    if(llmCleanResponse.is_small_talk):
        response_msg = WSResponseStream(
            requestId=msg.request_id,
            data=StreamData(
                chunk= llmCleanResponse.small_talk_response,
                isFinal=False
            )
        )
        await ws.send_json(response_msg.model_dump())
        await ws.send_json(WSResponseStreamFinal(requestId= msg.request_id).model_dump())

        ### History update 2:
        chat_history.add_assistant_message(patientId,llmCleanResponse.small_talk_response)
        return

    ### Anythig not under priority list or small talk
    await handleGeneralIntent(msg= msg, ws=ws, raw_text=transcription, llmOutput=llmCleanResponse, norm_pairs=norm_pairs, turn_id=turn_id)
            
    
async def handleGeneralIntent(msg: WSMessage, ws: WebSocket, raw_text:str, llmOutput: OpenAICleanResponse, norm_pairs: List[Tuple[Any, str]], turn_id:Any):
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

        async for phrase in llm.stream_response_phrases(context=answers, chat_history= chat_history.get_history(patientId)):
            llmResponse += phrase
            response_msg = WSResponseStream(
                requestId=msg.request_id,
                data=StreamData(
                    chunk= phrase,
                    isFinal=False
                )
            )
            await ws.send_json(response_msg.model_dump())

        await ws.send_json(WSResponseStreamFinal(
            requestId= msg.request_id).model_dump())
        ### History update 2:
        chat_history.add_assistant_message(patientId, llmResponse)

        ## DB update 4
        await logger_db.finish_turn(
            turn_id=turn_id,
            llm_response=llmResponse,
        )
        return
        
    else:
        llmResponse = ""

        if(llmOutput.needs_web_search):
            logger.info("General Web Search Path")
            
            async for phrase in llm.web_search_response(chat_history= chat_history.get_history(patientId)):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=msg.request_id,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False
                    )
                )
                await ws.send_json(response_msg.model_dump())
        else:
            logger.info("General NON-Web Search Path")
            async for phrase in llm.stream_response_phrases(chat_history= chat_history.get_history(patientId), context=[]):
                llmResponse += phrase
                response_msg = WSResponseStream(
                    requestId=msg.request_id,
                    data=StreamData(
                        chunk= phrase,
                        isFinal=False
                    )
                )
                await ws.send_json(response_msg.model_dump())


        await ws.send_json(WSResponseStreamFinal(
            requestId= msg.request_id).model_dump())

        ### History update 2:
        chat_history.add_assistant_message(patientId, llmResponse)

        ## DB update 3
        await logger_db.finish_turn(
            turn_id=turn_id,
            llm_response=llmResponse,
        )
        return

