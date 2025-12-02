
INTENT_PRIORITIES = [
    ("INFORM_INTENT", "SYMPTOM_INFORM"),      
    ("COMMAND_INTENT", "MANUAL_RECORDING_CMD"),
    ("COMMAND_INTENT", "STICKER_ORDER_CMD"),         
    ("COMMAND_INTENT", "SHOW_HEART_TRACE_CMD"),          
    ("COMMAND_INTENT", "BUGSY_CONTROL_CMD"),
    ("COMMAND_INTENT", "UNSUPPORTED_CMD"), 
    
]

KB_SEARCH_INTENTS = [
    ("QUESTION_INTENT", "MANUAL_RECORDING_Q"),      
    ("QUESTION_INTENT", "COMPANY_KB_Q"),
    ("QUESTION_INTENT", "STICKER_ORDER_Q"),         
    ("QUESTION_INTENT", "SEE_HEART_Q"),          
    ("INFORM_INTENT", "KB_SEARCH_INFORM"),
    
]

def get_priority_intent(classification_list):
    # classification_list = list of ClassificationItem
    
    for intent_rule, category_rule in INTENT_PRIORITIES:
        for item in classification_list:
            if item.intent == intent_rule:
                # If category_rule is None → accept any category
                if category_rule is None or item.category == category_rule:
                    return item
    
    return None

def check_need_to_search_kb(classification_list):
    
    for intent_rule, category_rule in KB_SEARCH_INTENTS:
        for item in classification_list:
            if item.intent == intent_rule:
                # If category_rule is None → accept any category
                if category_rule is None or item.category == category_rule:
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