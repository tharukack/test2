from app.types.output_llm_type import OpenAICleanResponse, ClassificationItem
from typing import List
from app.types.enum_types import MainIntentGroup, QuestionIntent, SmallTalkQSub, InformIntent, CommandIntent, BugsyControlCmdSub, SocialIntent, ContactMobileQSub
from app.services.session.bugsy_session import BugsySession
import logging
from app.models.message_model import *


logger = logging.getLogger(__name__)

INTENT_PRIORITIES = [
    ("INFORM_INTENT", "SYMPTOM_INFORM"),      
    ("COMMAND_INTENT", "MANUAL_RECORDING_CMD"),
    ("COMMAND_INTENT", "STICKER_ORDER_CMD"),         
    ("COMMAND_INTENT", "SHOW_HEART_TRACE_CMD"),      
    ("COMMAND_INTENT", "REMIND_RECONNECT_BUG_CMD"),
    ("COMMAND_INTENT", "BUGSY_CONTROL_CMD"),
    ("QUESTION_INTENT", "BUGSY_CONTROL_Q"),
    ("QUESTION_INTENT", "REMIND_RECONNECT_BUG_Q"),
    ("QUESTION_INTENT", "CONNECTIVITY_Q"),
    ("COMMAND_INTENT", "CONNECTIVITY_CMD"),
    ("COMMAND_INTENT", "CONTACT_MOBILE_CMD"),
    ("COMMAND_INTENT", "ASKING_HUMAN_CMD"),
    ("QUESTION_INTENT", "ASKING_HUMAN_Q"),
]

KB_SEARCH_INTENTS = [
    ("QUESTION_INTENT", "MANUAL_RECORDING_Q", None),      
    ("QUESTION_INTENT", "COMPANY_KB_Q", None),
    ("QUESTION_INTENT", "STICKER_ORDER_Q", None),         
    ("QUESTION_INTENT", "SEE_HEART_Q", None),
    ("QUESTION_INTENT", "CONNECTIVITY_Q", None),          
    ("INFORM_INTENT", "KB_SEARCH_INFORM", None),
    ("QUESTION_INTENT", "GENERAL_Q","MEDICAL"),
    ("QUESTION_INTENT", "CONTACT_MOBILE_Q","CONTACT_HEARTBUG"),
    ("QUESTION_INTENT", "CONTACT_MOBILE_Q","CONTACT_EMERGENCY"),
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


def check_only_general_small_talk(classifications: List[ClassificationItem]) -> bool:
    """
    Returns True if all classification items indicate the general small talk.
    Otherwise returns False.
    """

    def is_general_small_talk(item: ClassificationItem) -> bool:

        if item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.SMALL_TALK_Q and item.subcategory == SmallTalkQSub.GENERAL:
            return True

        return False

    if not classifications:
        return False

    # Check all items
    return all(is_general_small_talk(item) for item in classifications)

def check_only_cancel_command(classifications: List[ClassificationItem]) -> bool:
    """
    Returns True if all classification items indicate a supported cancel command.
    Otherwise returns False.
    """

    def is_cancel_command(item: ClassificationItem) -> bool:

        if item.intent == MainIntentGroup.COMMAND_INTENT and (item.category == CommandIntent.CANCEL_MANUAL_RECORDING_CMD 
                                                              or item.category == CommandIntent.CANCEL_STICKER_ORDER_CMD 
                                                              or item.category == CommandIntent.CANCEL_SHOW_HEART_TRACE_CMD
                                                              or item.category == CommandIntent.CANCEL_REMIND_RECONNECT_BUG_CMD):
            return True

        return False

    if not classifications:
        return False

    # Check all items
    return all(is_cancel_command(item) for item in classifications)

def check_only_cancel_reconnect_reminder_command(classifications: List[ClassificationItem]) -> bool:
    """
    Returns True if all classification items cancel a reconnect reminder.
    Otherwise returns False.
    """

    if not classifications:
        return False

    return all(
        item.intent == MainIntentGroup.COMMAND_INTENT
        and item.category == CommandIntent.CANCEL_REMIND_RECONNECT_BUG_CMD
        for item in classifications
    )

def check_connectivity_data_needed(classifications: List[ClassificationItem]) -> bool:
    """
    Returns True if all classification items indicate CONNECTIVITY_Q, CONNECTIVITY_CMD
    Otherwise returns False.
    """

    def is_connectivity_command(item: ClassificationItem) -> bool:

        if ((item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.CONNECTIVITY_Q) 
            or (item.intent == MainIntentGroup.COMMAND_INTENT and item.category == CommandIntent.CONNECTIVITY_CMD)):
            return True

        return False

    if not classifications:
        return False

    # Check all items
    return all(is_connectivity_command(item) for item in classifications)

def build_additional_context(classifications: List[ClassificationItem], session:BugsySession) -> list:
    """
    Returns list of relevent context like patient details
    """

    context = []
    added: set[str] = set()

    for item in classifications:
        if((item.intent == MainIntentGroup.COMMAND_INTENT and item.category == CommandIntent.PATIENT_ACCOUNT_CMD)
           or (item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.PATIENT_ACCOUNT_Q)
           or (item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.SMALL_TALK_Q and item.subcategory == SmallTalkQSub.PATIENT_PROFILE)
           or (item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.CONTACT_MOBILE_Q and item.subcategory == ContactMobileQSub.CONTACT_CLINIC)):
            if "patientInfo" not in added and session.patientInfo is not None:
                context.append(session.patientInfo.model_dump_json())
                added.add("patientInfo")

        elif ((item.intent == MainIntentGroup.QUESTION_INTENT and item.category == QuestionIntent.CONNECTIVITY_Q) 
            or (item.intent == MainIntentGroup.COMMAND_INTENT and item.category == CommandIntent.CONNECTIVITY_CMD)):
            if "connectivityData" not in added and session.connectivityData is not None:
                context.append(session.connectivityData.model_dump_json())
                added.add("connectivityData")
        
        elif(item.intent == MainIntentGroup.COMMAND_INTENT and item.category == CommandIntent.UNSUPPORTED_CMD):
            if "unsupportedCmd" not in added:
                context.append("User requested an unsupported command")
                added.add("unsupportedCmd")


    return context
