from app.types.output_llm_type import OpenAICleanResponse, ClassificationItem
from typing import List
from app.types.enum_types import MainIntentGroup, QuestionIntent, SmallTalkQSub, InformIntent, CommandIntent, BugsyControlCmdSub, SocialIntent
from app.services.session.bugsy_session import BugsySession
import logging


logger = logging.getLogger(__name__)

INTENT_PRIORITIES = [
    ("INFORM_INTENT", "SYMPTOM_INFORM"),      
    ("COMMAND_INTENT", "MANUAL_RECORDING_CMD"),
    ("COMMAND_INTENT", "STICKER_ORDER_CMD"),         
    ("COMMAND_INTENT", "SHOW_HEART_TRACE_CMD"),
    ("COMMAND_INTENT", "CANCEL_MANUAL_RECORDING_CMD"),
    ("COMMAND_INTENT", "CANCEL_STICKER_ORDER_CMD"),         
    ("COMMAND_INTENT", "CANCEL_SHOW_HEART_TRACE_CMD"),         
    ("COMMAND_INTENT", "BUGSY_CONTROL_CMD"),
    ("QUESTION_INTENT", "BUGSY_CONTROL_Q"),
    ("COMMAND_INTENT", "UNSUPPORTED_CMD"), 
    
]

KB_SEARCH_INTENTS = [
    ("QUESTION_INTENT", "MANUAL_RECORDING_Q", None),      
    ("QUESTION_INTENT", "COMPANY_KB_Q", None),
    ("QUESTION_INTENT", "STICKER_ORDER_Q", None),         
    ("QUESTION_INTENT", "SEE_HEART_Q", None),          
    ("INFORM_INTENT", "KB_SEARCH_INFORM", None),
    ("QUESTION_INTENT", "GENERAL_Q","MEDICAL"),
    
]

def get_priority_intent(classification_list, session:BugsySession):
    # classification_list = list of ClassificationItem

    priority_list = INTENT_PRIORITIES.copy()

    ##if calming response already spoken, remove the inform intent from it
    if session.isCalmingRespSopken:
        logger.info("⚠️ Calming response already spoken. Removing inform from priority")
        priority_list = priority_list[1:]

    for intent_rule, category_rule in priority_list:
        for item in classification_list:
            if item.intent == intent_rule:
                # If category_rule is None → accept any category
                if category_rule is None or item.category == category_rule:
                    return item
    
    return None

def check_need_to_search_kb(classification_list):
    
    for intent_rule, category_rule, subCategory in KB_SEARCH_INTENTS:
        for item in classification_list:
            if item.intent == intent_rule:
                # If category_rule is None → accept any category
                if (category_rule is None or item.category == category_rule) and (subCategory is None or item.subcategory == subCategory):
                    return True
    
    return False


def extract_symptoms(classification_list):
    symptoms = []

    for item in classification_list:
        if (
            item.intent == "INFORM_INTENT"
            and item.category == "SYMPTOM_INFORM"
        ):
            if item.subcategory and item.subcategory.strip():
                symptoms.append(item.subcategory)

    if not symptoms:
        symptoms.append("NOT_FEELING_WELL")

    return symptoms

def check_need_to_search_web(llmOutput: OpenAICleanResponse):
    # for item in llmOutput.classification:
    #     if (
    #         item.intent == "QUESTION_INTENT"
    #         and item.category == "GENERAL_Q"
    #         and item.subcategory == "MEDICAL"
    #     ):
    #         return False
    return llmOutput.needs_web_search

def check_stop_conversation(classifications: List[ClassificationItem]) -> bool:
    """
    Returns True if all classification items indicate the conversation should end.
    Otherwise returns False.
    """

    def is_end_item(item: ClassificationItem) -> bool:

        # if item.intent == MainIntentGroup.SOCIAL_INTENT and item.category == SocialIntent.END_CONVERSATION:
        #     return True

        if item.intent == MainIntentGroup.COMMAND_INTENT and item.category == CommandIntent.BUGSY_CONTROL_CMD and item.subcategory == BugsyControlCmdSub.END_TALK:
            return True

        return False

    # If no classifications → never stop
    if not classifications:
        return False

    # Check all items
    return all(is_end_item(item) for item in classifications)