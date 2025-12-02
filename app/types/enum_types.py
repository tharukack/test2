from enum import StrEnum

# ----------------------------
# Top-level groups
# ----------------------------
class MainIntentGroup(StrEnum):
    QUESTION_INTENT = "QUESTION_INTENT"
    COMMAND_INTENT = "COMMAND_INTENT"
    INFORM_INTENT = "INFORM_INTENT"
    SOCIAL_INTENT = "SOCIAL_INTENT"

# ----------------------------
# QUESTION_INTENT
# ----------------------------
class QuestionIntent(StrEnum):
    SMALL_TALK_Q = "SMALL_TALK_Q"
    MANUAL_RECORDING_Q = "MANUAL_RECORDING_Q"
    COMPANY_KB_Q = "COMPANY_KB_Q"
    STICKER_ORDER_Q = "STICKER_ORDER_Q"
    SEE_HEART_Q = "SEE_HEART_Q"
    GENERAL_Q = "GENERAL_Q"


class SmallTalkQSub(StrEnum):
    GREETING = "GREETING"
    PERSONALITY = "PERSONALITY"
    CASUAL = "CASUAL"


class CompanyKbQSub(StrEnum):
    RECORDING = "RECORDING"
    STICKER = "STICKER"
    ABOUT = "ABOUT"
    PRISUP = "PRISUP"
    GENERAL = "GENERAL"


# ----------------------------
# COMMAND_INTENT
# ----------------------------
class CommandIntent(StrEnum):
    MANUAL_RECORDING_CMD = "MANUAL_RECORDING_CMD"
    STICKER_ORDER_CMD = "STICKER_ORDER_CMD"
    SHOW_HEART_TRACE_CMD = "SHOW_HEART_TRACE_CMD"
    BUGSY_CONTROL_CMD = "BUGSY_CONTROL_CMD"
    UNSUPPORTED_CMD = "UNSUPPORTED_CMD"


class BugsyControlCmdSub(StrEnum):
    CONTINUE = "CONTINUE"
    REPEAT = "REPEAT"


# ----------------------------
# INFORM_INTENT
# ----------------------------
class InformIntent(StrEnum):
    SYMPTOM_INFORM = "SYMPTOM_INFORM"
    EMOTION_INFORM = "EMOTION_INFORM"
    KB_SEARCH_INFORM = "KB_SEARCH_INFORM"
    GENERAL_INFORM = "GENERAL_INFORM"


class SymptomInformSub(StrEnum):
    FLUTTERING = "FLUTTERING"
    FAST_HEART_RATE = "FAST_HEART_RATE"
    CHEST_PAIN = "CHEST_PAIN"
    SHORT_OF_BREATH = "SHORT_OF_BREATH"
    DIZZY = "DIZZY"
    FAINT = "FAINT"
    NUMBNESS = "NUMBNESS"
    PALPITATIONS = "PALPITATIONS"
    NOT_FEELING_WELL = "NOT_FEELING_WELL"


# ----------------------------
# SOCIAL_INTENT (no subcategories)
# ----------------------------
class SocialIntent(StrEnum):
    SOCIAL_INTENT = "SOCIAL_INTENT"