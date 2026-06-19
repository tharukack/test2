#!/usr/bin/env python3
from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
MAIN_SERVER_DIR = SCRIPT_DIR.parents[2]
DEFAULT_OUTPUT = SCRIPT_DIR / "intent_test_set.csv"

sys.path.insert(0, str(MAIN_SERVER_DIR))

from app.types.output_llm_type import INTENT_CATEGORIES, allowed_subcategories  # noqa: E402


FIELDS = [
    "sample_id",
    "text",
    "expected_intent",
    "expected_category",
    "expected_subcategory",
    "expected_paths",
    "tags",
]


@dataclass(frozen=True)
class PathSpec:
    intent: str
    category: str
    subcategory: str
    tags: tuple[str, ...]
    phrases: tuple[str, ...]

    @property
    def path(self) -> str:
        return f"{self.intent}|{self.category}|{self.subcategory}"


SMALL_TALK_OPENERS = (
    "{text}",
    "Bugsy, {lower}",
    "Hey Bugsy, {lower}",
    "Just checking in, {lower}",
    "Before we start, {lower}",
)

QUESTION_OPENERS = (
    "{text}",
    "Bugsy, {lower}",
    "Hey Bugsy, {lower}",
    "Quick question, {lower}",
    "I was wondering, {lower}",
)

COMMAND_OPENERS = (
    "{text}",
    "Bugsy, {lower}",
    "Hey Bugsy, {lower}",
    "Please {lower_no_final}.",
    "When you can, please {lower_no_final}.",
)

INFORM_OPENERS = (
    "{text}",
    "Bugsy, {lower}",
    "Hey Bugsy, {lower}",
    "I need to tell you, {lower}",
    "Just so you know, {lower}",
)

SOCIAL_OPENERS = (
    "{text}",
    "Bugsy, {lower}",
    "Hey Bugsy, {lower}",
    "I just wanted to say, {lower}",
    "Alright, {lower}",
)


def lower_first(text: str) -> str:
    if not text:
        return text
    if text.startswith(("I ", "I'm ", "I've ", "I'd ", "HeartBug", "See My Heart")):
        return text
    return text[:1].lower() + text[1:]


def without_final_punctuation(text: str) -> str:
    return text.strip().rstrip(".?!")


def openers_for(tags: tuple[str, ...]) -> tuple[str, ...]:
    tag_set = set(tags)
    if "small_talk" in tag_set:
        return SMALL_TALK_OPENERS
    if "command" in tag_set:
        return COMMAND_OPENERS
    if "inform" in tag_set:
        return INFORM_OPENERS
    if "social" in tag_set:
        return SOCIAL_OPENERS
    return QUESTION_OPENERS


def long_templates_for(tags: tuple[str, ...]) -> tuple[str, ...]:
    tag_set = set(tags)
    if "small_talk" in tag_set or "social" in tag_set:
        return (
            "{text} {suffix}",
            "I opened Bugsy for a moment. {text}",
            "Nothing urgent from me. {text}",
            "Before I move on, {lower}",
            "I just wanted to check in. {text}",
        )
    if "command" in tag_set:
        return (
            "{text} {suffix}",
            "I'm using HeartBug at the moment. {text} {suffix}",
            "Can you help me out? {text} {suffix}",
            "Before I move on, {lower} {suffix}",
            "I need this sorted now. {text} {suffix}",
        )
    if "inform" in tag_set:
        return (
            "{text} {suffix}",
            "I'm using HeartBug at the moment. {text} {suffix}",
            "I wanted to mention this: {lower} {suffix}",
            "I'm not sure if this matters, but {lower} {suffix}",
            "Before I move on, {lower} {suffix}",
        )
    return (
        "{text} {suffix}",
        "I'm using HeartBug at the moment. {text} {suffix}",
        "I am not sure what to do next. {text} {suffix}",
        "Could you help me with this? {text} {suffix}",
        "Before I get on with my day, {lower} {suffix}",
    )


def long_suffix(tags: tuple[str, ...]) -> str:
    tag_set = set(tags)
    if "non_medical" in tag_set:
        return "I know it is not really about HeartBug, but I still asked it here."
    if "medical" in tag_set:
        return "I am not asking for a diagnosis, just safe general guidance."
    if "symptom" in tag_set:
        return "It started recently, and I am not sure what to do next."
    if "patient_account" in tag_set:
        return "I am trying to check the details that are already on my account."
    if "contact" in tag_set:
        return "I just need the right contact option on my phone."
    if "social" in tag_set or "small_talk" in tag_set:
        return "I just wanted to say that before moving on."
    if "unsupported" in tag_set:
        return "I know it might be outside what Bugsy can handle."
    if "connectivity" in tag_set:
        return "I am trying to work out whether everything is still connected."
    if "reminder" in tag_set:
        return "I do not want to forget to fix the connection later."
    if "kb" in tag_set:
        return "I am wearing the monitor and want to understand what to do next."
    return "I am using the app right now and want the next step to be clear."


def make_variants(spec: PathSpec, count: int) -> list[tuple[str, str]]:
    variants: list[tuple[str, str]] = []
    seen: set[str] = set()
    suffix = long_suffix(spec.tags)
    openers = openers_for(spec.tags)
    long_templates = long_templates_for(spec.tags)

    for idx, phrase in enumerate(spec.phrases):
        lower = lower_first(phrase)
        lower_no_final = lower_first(without_final_punctuation(phrase))
        format_values = {
            "text": phrase,
            "lower": lower,
            "lower_no_final": lower_no_final,
            "suffix": suffix,
        }

        templates = (
            (openers[idx % len(openers)], "short"),
            (openers[(idx + 2) % len(openers)], "short"),
            (long_templates[idx % len(long_templates)], "long"),
        )

        for template, length_tag in templates:
            text = template.format(**format_values)
            if text not in seen:
                variants.append((text, length_tag))
                seen.add(text)

        if len(variants) >= count:
            return variants[:count]

    raise RuntimeError(f"Not enough variants for {spec.path}: {len(variants)} < {count}")


SINGLE_SPECS: tuple[PathSpec, ...] = (
    PathSpec("QUESTION_INTENT", "SMALL_TALK_Q", "GENERAL", ("question", "small_talk"), (
        "Hi there.",
        "How are you today?",
        "Are you there?",
        "What can you help me with?",
        "Good morning.",
    )),
    PathSpec("QUESTION_INTENT", "SMALL_TALK_Q", "PATIENT_PROFILE", ("question", "small_talk", "patient_account"), (
        "Do you remember my first name?",
        "Can you tell who I am in the app?",
        "What patient name do you have for me?",
        "Do you know my basic profile?",
        "Can you check the name on my profile?",
    )),
    PathSpec("QUESTION_INTENT", "MANUAL_RECORDING_Q", "", ("question", "recording"), (
        "Can you start a manual recording for me?",
        "How do I make a manual recording?",
        "Would you be able to record this moment?",
        "Can I start a recording from here?",
        "Do you know how to begin a recording?",
    )),
    PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "RECORDING", ("question", "kb", "recording"), (
        "How do manual recordings work?",
        "Where can I see my past recordings?",
        "What happens after HeartBug records something?",
        "How do automatic recordings work?",
        "Can I review my previous recordings in the app?",
    )),
    PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "STICKER", ("question", "kb", "sticker"), (
        "How do HeartBug stickers work?",
        "What should I do if a patch starts peeling?",
        "Can the adhesive irritate my skin?",
        "How often should I change the sticker?",
        "What do I do if the sticker falls off?",
    )),
    PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "ABOUT", ("question", "kb", "about"), (
        "Who is HeartBug?",
        "What does the HeartBug team do?",
        "Where is HeartBug based?",
        "Can you tell me about the company?",
        "Who supports the HeartBug service?",
    )),
    PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "PRISUP", ("question", "kb", "pricing"), (
        "How much does HeartBug cost?",
        "Is delivery included?",
        "Can insurance cover HeartBug?",
        "How do payments work?",
        "What is the price for monitoring?",
    )),
    PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "GENERAL", ("question", "kb", "general"), (
        "Can I shower while wearing HeartBug?",
        "Can I wear HeartBug on a plane?",
        "How long do I wear the device?",
        "Can I exercise with HeartBug on?",
        "Do I need to charge HeartBug while wearing it?",
    )),
    PathSpec("QUESTION_INTENT", "STICKER_ORDER_Q", "", ("question", "sticker"), (
        "Can you order more stickers for me?",
        "Would you be able to get me new patches?",
        "Can I request replacement stickers here?",
        "Can you start a sticker order?",
        "Do you help with ordering more patches?",
    )),
    PathSpec("QUESTION_INTENT", "SEE_HEART_Q", "", ("question", "see_heart"), (
        "Can I see my live heart trace?",
        "Can you show my heart rhythm now?",
        "Can I open See My Heart?",
        "Would you show the live graph?",
        "Can you bring up my live heart trace?",
    )),
    PathSpec("QUESTION_INTENT", "REMIND_RECONNECT_BUG_Q", "", ("question", "reminder"), (
        "Can you remind me to reconnect the Bug in one hour?",
        "Could you remind me later to connect HeartBug?",
        "Can you remind me to reconnect Bluetooth in 30 minutes?",
        "Would you remind me to reconnect the leads?",
        "Can you remind me in 45 minutes to connect the device?",
    )),
    PathSpec("QUESTION_INTENT", "GENERAL_Q", "MEDICAL", ("question", "medical"), (
        "What is atrial fibrillation?",
        "What causes chest pain?",
        "Is dizziness a symptom of a heart problem?",
        "What does shortness of breath mean?",
        "Should I take medicine for palpitations?",
    )),
    PathSpec("QUESTION_INTENT", "GENERAL_Q", "NON_MEDICAL", ("question", "non_medical"), (
        "What is the capital of France?",
        "Who wrote Pride and Prejudice?",
        "How far away is the moon?",
        "What is the tallest building in the world?",
        "What is the weather usually like in Sydney in June?",
    )),
    PathSpec("QUESTION_INTENT", "BUGSY_CONTROL_Q", "REPEAT_TALK", ("question", "bugsy_control"), (
        "Can you repeat that?",
        "Would you say that again?",
        "Can you repeat what you just told me?",
        "Could you go over that one more time?",
        "Can I hear your last answer again?",
    )),
    PathSpec("QUESTION_INTENT", "BUGSY_CONTROL_Q", "END_TALK", ("question", "bugsy_control"), (
        "Can you stop talking for a moment?",
        "Would you be quiet now?",
        "Can you stop this conversation?",
        "Can you finish speaking now?",
        "Could you stop the interaction?",
    )),
    PathSpec("QUESTION_INTENT", "BUGSY_CONTROL_Q", "REPEAT_MANUAL_RECORDING", ("question", "bugsy_control", "recording"), (
        "Can you offer the manual recording again?",
        "Could you repeat the recording option?",
        "Can we do the recording prompt again?",
        "Would you ask me about recording again?",
        "Can you restart the manual recording question?",
    )),
    PathSpec("QUESTION_INTENT", "BUGSY_CONTROL_Q", "REPEAT_STICKER_ORDER", ("question", "bugsy_control", "sticker"), (
        "Can you offer the sticker order again?",
        "Could you repeat the sticker order option?",
        "Can we do the sticker order prompt again?",
        "Would you ask me about stickers again?",
        "Can you restart the sticker order question?",
    )),
    PathSpec("QUESTION_INTENT", "BUGSY_CONTROL_Q", "REPEAT_SHOW_HEART_TRACE", ("question", "bugsy_control", "see_heart"), (
        "Can you offer the live heart trace again?",
        "Could you repeat the See My Heart option?",
        "Can we do the heart trace prompt again?",
        "Would you ask me about showing my heart again?",
        "Can you restart the live trace question?",
    )),
    PathSpec("QUESTION_INTENT", "PATIENT_ACCOUNT_Q", "ENROLLMENT_REMAINING_DAYS", ("question", "patient_account"), (
        "How many monitoring days do I have left?",
        "When does my monitoring end?",
        "How long is left in my enrollment?",
        "Can you tell me my remaining monitoring period?",
        "What is my last day wearing HeartBug?",
    )),
    PathSpec("QUESTION_INTENT", "PATIENT_ACCOUNT_Q", "PROFILE_DETAILS", ("question", "patient_account"), (
        "What profile details do you have for me?",
        "What is my referring doctor's name?",
        "Can you tell me the clinic listed on my account?",
        "What phone number is on my profile?",
        "Can you check my patient details?",
    )),
    PathSpec("QUESTION_INTENT", "CONNECTIVITY_Q", "", ("question", "connectivity"), (
        "Is my HeartBug connected?",
        "Is Bluetooth working right now?",
        "Are my leads connected?",
        "Is my phone online?",
        "Is the device still synced?",
    )),
    PathSpec("QUESTION_INTENT", "CONTACT_MOBILE_Q", "CONTACT_HEARTBUG", ("question", "contact"), (
        "How do I contact HeartBug support?",
        "Can I call patient care?",
        "What is the HeartBug support number?",
        "How can I reach the HeartBug team?",
        "Can you help me contact support?",
    )),
    PathSpec("QUESTION_INTENT", "CONTACT_MOBILE_Q", "CONTACT_EMERGENCY", ("question", "contact", "emergency"), (
        "Should I call 000?",
        "How do I contact emergency services?",
        "Can I call an ambulance from here?",
        "Should emergency care be contacted?",
        "Can you help me reach emergency services?",
    )),
    PathSpec("QUESTION_INTENT", "CONTACT_MOBILE_Q", "CONTACT_CLINIC", ("question", "contact", "clinic"), (
        "How do I contact my clinic?",
        "Can I call my doctor?",
        "What is the clinic phone number?",
        "How can I reach the practice?",
        "Can you help me contact the clinic?",
    )),
    PathSpec("QUESTION_INTENT", "ASKING_HUMAN_Q", "", ("question", "human"), (
        "Can I speak to a human?",
        "Can you transfer me to a real person?",
        "Could someone from support help me?",
        "Can I talk to patient care instead?",
        "Is there a person I can speak with?",
    )),
    PathSpec("COMMAND_INTENT", "MANUAL_RECORDING_CMD", "", ("command", "recording"), (
        "Start a manual recording now.",
        "Make a recording for me.",
        "Record this moment.",
        "Begin a manual recording.",
        "Capture a recording now.",
    )),
    PathSpec("COMMAND_INTENT", "STICKER_ORDER_CMD", "", ("command", "sticker"), (
        "Order more stickers.",
        "Send me replacement patches.",
        "Start a sticker order.",
        "Get new HeartBug stickers for me.",
        "Place an order for more patches.",
    )),
    PathSpec("COMMAND_INTENT", "SHOW_HEART_TRACE_CMD", "", ("command", "see_heart"), (
        "Show my heart trace.",
        "Open See My Heart.",
        "Bring up the live heart graph.",
        "Show my live rhythm.",
        "Display the heart trace now.",
    )),
    PathSpec("COMMAND_INTENT", "REMIND_RECONNECT_BUG_CMD", "", ("command", "reminder"), (
        "Remind me to reconnect the Bug in 45 minutes.",
        "Set a reminder to connect HeartBug in one hour.",
        "Remind me to turn Bluetooth back on in 30 minutes.",
        "Remind me later to reconnect the leads.",
        "Create a reminder to reconnect the device.",
    )),
    PathSpec("COMMAND_INTENT", "CANCEL_STICKER_ORDER_CMD", "", ("command", "cancel", "sticker"), (
        "Cancel the sticker order.",
        "Do not order those patches.",
        "Stop the sticker request.",
        "Forget the replacement sticker order.",
        "Leave the sticker order for now.",
    )),
    PathSpec("COMMAND_INTENT", "CANCEL_MANUAL_RECORDING_CMD", "", ("command", "cancel", "recording"), (
        "Cancel the manual recording.",
        "Do not start that recording.",
        "Stop the recording request.",
        "Forget the recording for now.",
        "Leave the recording for now.",
    )),
    PathSpec("COMMAND_INTENT", "CANCEL_SHOW_HEART_TRACE_CMD", "", ("command", "cancel", "see_heart"), (
        "Cancel showing my heart trace.",
        "Do not open See My Heart.",
        "Stop the live graph request.",
        "Forget showing the heart trace.",
        "Leave the live trace closed for now.",
    )),
    PathSpec("COMMAND_INTENT", "CANCEL_REMIND_RECONNECT_BUG_CMD", "", ("command", "cancel", "reminder"), (
        "Cancel the reconnect reminder.",
        "Do not remind me to reconnect.",
        "Stop that reconnect reminder.",
        "Forget the Bluetooth reminder.",
        "Leave the reconnect reminder off for now.",
    )),
    PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "REPEAT_TALK", ("command", "bugsy_control"), (
        "Repeat what you just said.",
        "Say that again.",
        "Repeat the last answer.",
        "Tell me your last response again.",
        "Go over that again.",
    )),
    PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "END_TALK", ("command", "bugsy_control"), (
        "Stop talking now.",
        "End this conversation.",
        "Be quiet for now.",
        "Stop this interaction.",
        "Finish speaking for now.",
    )),
    PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "REPEAT_MANUAL_RECORDING", ("command", "bugsy_control", "recording"), (
        "Start the recording again.",
        "Repeat the manual recording action.",
        "Ask me to record again.",
        "Redo the recording prompt.",
        "Bring back the manual recording option.",
    )),
    PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "REPEAT_STICKER_ORDER", ("command", "bugsy_control", "sticker"), (
        "Start the sticker order again.",
        "Repeat the sticker order action.",
        "Ask me to order stickers again.",
        "Redo the sticker order prompt.",
        "Bring back the sticker order option.",
    )),
    PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "REPEAT_SHOW_HEART_TRACE", ("command", "bugsy_control", "see_heart"), (
        "Show the heart trace again.",
        "Repeat the live trace action.",
        "Ask me to show my heart again.",
        "Redo the See My Heart prompt.",
        "Bring back the live heart trace option.",
    )),
    PathSpec("COMMAND_INTENT", "CONTACT_MOBILE_CMD", "CONTACT_HEARTBUG", ("command", "contact"), (
        "Call HeartBug support.",
        "Open patient care contact.",
        "Contact the HeartBug team.",
        "Bring up the support number.",
        "Open the HeartBug help line.",
    )),
    PathSpec("COMMAND_INTENT", "CONTACT_MOBILE_CMD", "CONTACT_EMERGENCY", ("command", "contact", "emergency"), (
        "Call emergency services.",
        "Open 000.",
        "Contact an ambulance.",
        "Bring up the emergency number.",
        "Open the emergency dialer.",
    )),
    PathSpec("COMMAND_INTENT", "CONTACT_MOBILE_CMD", "CONTACT_CLINIC", ("command", "contact", "clinic"), (
        "Call my clinic.",
        "Open the clinic number.",
        "Contact my doctor.",
        "Bring up the practice contact.",
        "Open my doctor's phone number.",
    )),
    PathSpec("COMMAND_INTENT", "ASKING_HUMAN_CMD", "", ("command", "human"), (
        "Connect me to a human.",
        "Transfer me to a real person.",
        "Get patient care to help me.",
        "Hand me over to support.",
        "Let me speak with someone.",
    )),
    PathSpec("COMMAND_INTENT", "PATIENT_ACCOUNT_CMD", "ENROLLMENT_REMAINING_DAYS", ("command", "patient_account"), (
        "Tell me my remaining monitoring days.",
        "Show my enrollment end date.",
        "Check how many days I have left.",
        "Give me my monitoring end date.",
        "Tell me when monitoring finishes.",
    )),
    PathSpec("COMMAND_INTENT", "PATIENT_ACCOUNT_CMD", "PROFILE_DETAILS", ("command", "patient_account"), (
        "Tell me my profile details.",
        "Show the doctor on my account.",
        "Check my clinic details.",
        "Give me the patient details you have.",
        "Tell me the phone number on my profile.",
    )),
    PathSpec("COMMAND_INTENT", "CONNECTIVITY_CMD", "", ("command", "connectivity"), (
        "Check my connection now.",
        "Check whether Bluetooth is working.",
        "Confirm the device is connected.",
        "Check if the leads are connected.",
        "Check my internet connection.",
    )),
    PathSpec("COMMAND_INTENT", "UNSUPPORTED_CMD", "", ("command", "unsupported"), (
        "Set a reminder for my dentist appointment.",
        "Play music on my phone.",
        "Book a doctor's appointment for me.",
        "Change the hardware settings on my device.",
        "Order a phone charger for me.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "FLUTTERING", ("inform", "symptom"), (
        "My heart is fluttering.",
        "I feel fluttering in my chest.",
        "There is a fluttery feeling in my heart.",
        "My heartbeat feels like it is fluttering.",
        "I am noticing heart fluttering.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "FAST_HEART_RATE", ("inform", "symptom"), (
        "My heart is racing.",
        "My heart rate feels fast.",
        "My pulse is going really quickly.",
        "I feel like my heartbeat is too fast.",
        "My heart is beating faster than usual.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "CHEST_PAIN", ("inform", "symptom"), (
        "My chest hurts.",
        "I have chest pain.",
        "There is pressure in my chest.",
        "My chest feels tight and painful.",
        "I am feeling pain across my chest.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "SHORT_OF_BREATH", ("inform", "symptom"), (
        "I am short of breath.",
        "I feel breathless.",
        "It is hard to catch my breath.",
        "I cannot breathe normally.",
        "I am struggling with my breathing.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "DIZZY", ("inform", "symptom"), (
        "I feel dizzy.",
        "I am light headed.",
        "The room feels like it is spinning.",
        "I feel unsteady and dizzy.",
        "I am getting dizzy right now.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "FAINT", ("inform", "symptom"), (
        "I feel like I might faint.",
        "I nearly passed out.",
        "I feel faint.",
        "I think I am about to black out.",
        "I almost fainted a moment ago.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "NUMBNESS", ("inform", "symptom"), (
        "My arm feels numb with chest discomfort.",
        "I feel numbness with a strange chest feeling.",
        "My hand is numb and my chest feels odd.",
        "There is numbness along my arm and pressure in my chest.",
        "I am noticing numbness with heart discomfort.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "PALPITATIONS", ("inform", "symptom"), (
        "I am having palpitations.",
        "My heart is skipping beats.",
        "I can feel irregular heartbeats.",
        "My heartbeat feels jumpy.",
        "I am noticing palpitations now.",
    )),
    PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "NOT_FEELING_WELL", ("inform", "symptom"), (
        "I am not feeling well.",
        "I feel unwell in a way that worries me.",
        "Something feels wrong with my heart today.",
        "I feel off and concerned about my heart.",
        "I am feeling poorly while wearing HeartBug.",
    )),
    PathSpec("INFORM_INTENT", "EMOTION_INFORM", "", ("inform", "emotion"), (
        "I am worried about wearing this.",
        "I feel anxious about the monitor.",
        "This device is making me nervous.",
        "I am frustrated with the app today.",
        "I feel stressed about this monitoring period.",
    )),
    PathSpec("INFORM_INTENT", "KB_SEARCH_INFORM", "", ("inform", "kb"), (
        "The sticker is coming loose.",
        "My HeartBug device got wet.",
        "The app is not showing anything.",
        "I am travelling with the device tomorrow.",
        "The patch feels uncomfortable.",
    )),
    PathSpec("INFORM_INTENT", "GENERAL_INFORM", "", ("inform", "general"), (
        "I burned my finger cooking dinner.",
        "My leg is sore after walking.",
        "I have a headache after a long day.",
        "My stomach feels upset from lunch.",
        "I have a bruise on my knee.",
    )),
    PathSpec("SOCIAL_INTENT", "SOCIAL_NON_ENDING", "", ("social",), (
        "Thanks mate.",
        "That was helpful.",
        "No worries.",
        "Okay, I understand.",
        "Great, thank you.",
    )),
    PathSpec("SOCIAL_INTENT", "END_CONVERSATION", "", ("social",), (
        "Goodbye.",
        "Talk to you later.",
        "That is all for now.",
        "I am done for now.",
        "Bye Bugsy.",
    )),
)


MULTI_SPECS: tuple[tuple[str, tuple[PathSpec, ...], tuple[str, ...]], ...] = (
    ("I feel dizzy, and I need you to start a manual recording.", (
        PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "DIZZY", ("multi", "symptom", "recording"), ()),
        PathSpec("COMMAND_INTENT", "MANUAL_RECORDING_CMD", "", ("multi", "symptom", "recording"), ()),
    ), ("multi", "symptom", "recording")),
    ("My chest hurts, and should I contact emergency services?", (
        PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "CHEST_PAIN", ("multi", "symptom", "emergency"), ()),
        PathSpec("QUESTION_INTENT", "CONTACT_MOBILE_Q", "CONTACT_EMERGENCY", ("multi", "symptom", "emergency"), ()),
    ), ("multi", "symptom", "emergency")),
    ("The sticker is peeling and I want to contact support.", (
        PathSpec("INFORM_INTENT", "KB_SEARCH_INFORM", "", ("multi", "sticker", "contact"), ()),
        PathSpec("COMMAND_INTENT", "CONTACT_MOBILE_CMD", "CONTACT_HEARTBUG", ("multi", "sticker", "contact"), ()),
    ), ("multi", "sticker", "contact")),
    ("Is my Bluetooth connected, and remind me to reconnect in 30 minutes.", (
        PathSpec("QUESTION_INTENT", "CONNECTIVITY_Q", "", ("multi", "connectivity", "reminder"), ()),
        PathSpec("COMMAND_INTENT", "REMIND_RECONNECT_BUG_CMD", "", ("multi", "connectivity", "reminder"), ()),
    ), ("multi", "connectivity", "reminder")),
    ("Can I shower with HeartBug and can you show my live heart trace?", (
        PathSpec("QUESTION_INTENT", "COMPANY_KB_Q", "GENERAL", ("multi", "kb", "see_heart"), ()),
        PathSpec("QUESTION_INTENT", "SEE_HEART_Q", "", ("multi", "kb", "see_heart"), ()),
    ), ("multi", "kb", "see_heart")),
    ("How many days do I have left and what is my doctor's name?", (
        PathSpec("QUESTION_INTENT", "PATIENT_ACCOUNT_Q", "ENROLLMENT_REMAINING_DAYS", ("multi", "patient_account"), ()),
        PathSpec("QUESTION_INTENT", "PATIENT_ACCOUNT_Q", "PROFILE_DETAILS", ("multi", "patient_account"), ()),
    ), ("multi", "patient_account")),
    ("Order more stickers and then repeat the last thing you said.", (
        PathSpec("COMMAND_INTENT", "STICKER_ORDER_CMD", "", ("multi", "sticker", "bugsy_control"), ()),
        PathSpec("COMMAND_INTENT", "BUGSY_CONTROL_CMD", "REPEAT_TALK", ("multi", "sticker", "bugsy_control"), ()),
    ), ("multi", "sticker", "bugsy_control")),
    ("I feel breathless and I want to speak to a human.", (
        PathSpec("INFORM_INTENT", "SYMPTOM_INFORM", "SHORT_OF_BREATH", ("multi", "symptom", "human"), ()),
        PathSpec("COMMAND_INTENT", "ASKING_HUMAN_CMD", "", ("multi", "symptom", "human"), ()),
    ), ("multi", "symptom", "human")),
    ("The app is blank, and please check whether my device is connected.", (
        PathSpec("INFORM_INTENT", "KB_SEARCH_INFORM", "", ("multi", "kb", "connectivity"), ()),
        PathSpec("COMMAND_INTENT", "CONNECTIVITY_CMD", "", ("multi", "kb", "connectivity"), ()),
    ), ("multi", "kb", "connectivity")),
    ("What is atrial fibrillation and can I call my clinic?", (
        PathSpec("QUESTION_INTENT", "GENERAL_Q", "MEDICAL", ("multi", "medical", "clinic"), ()),
        PathSpec("QUESTION_INTENT", "CONTACT_MOBILE_Q", "CONTACT_CLINIC", ("multi", "medical", "clinic"), ()),
    ), ("multi", "medical", "clinic")),
)


def validate_path(spec: PathSpec) -> None:
    if spec.intent not in INTENT_CATEGORIES:
        raise ValueError(f"Invalid intent {spec.intent!r}")
    if spec.category not in INTENT_CATEGORIES[spec.intent]:
        raise ValueError(f"Invalid category {spec.intent}|{spec.category}")
    allowed = allowed_subcategories(spec.intent, spec.category)
    if spec.subcategory not in allowed:
        raise ValueError(
            f"Invalid subcategory {spec.intent}|{spec.category}|{spec.subcategory}; allowed={sorted(allowed)!r}"
        )


def make_row(sample_id: int, text: str, specs: tuple[PathSpec, ...], tags: tuple[str, ...], length_tag: str) -> dict[str, str]:
    for spec in specs:
        validate_path(spec)

    expected_paths = ";".join(spec.path for spec in specs)
    single = len(specs) == 1
    first = specs[0]
    return {
        "sample_id": f"ir_{sample_id:04d}",
        "text": text,
        "expected_intent": first.intent if single else "",
        "expected_category": first.category if single else "",
        "expected_subcategory": first.subcategory if single else "",
        "expected_paths": "" if single else expected_paths,
        "tags": ";".join((*tags, length_tag)),
    }


def build_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    sample_id = 1
    seen_texts: set[str] = set()

    for spec in SINGLE_SPECS:
        for text, length_tag in make_variants(spec, 15):
            if text in seen_texts:
                raise RuntimeError(f"Duplicate text generated: {text}")
            seen_texts.add(text)
            rows.append(make_row(sample_id, text, (spec,), spec.tags, length_tag))
            sample_id += 1

    multi_contexts = (
        "{text}",
        "Bugsy, {text_lower}",
        "Hey Bugsy, {text_lower}",
        "{text} Can you help with both parts?",
        "I am using HeartBug right now. {text}",
        "{text} I need help with both of those things.",
        "Before I forget, {text_lower}",
        "{text} Keep it simple for me.",
        "While I have you, {text_lower}",
        "{text} I am saying both because they are happening together.",
    )

    for base_text, specs, tags in MULTI_SPECS:
        for template in multi_contexts:
            text = template.format(text=base_text, text_lower=lower_first(base_text))
            if text in seen_texts:
                raise RuntimeError(f"Duplicate text generated: {text}")
            seen_texts.add(text)
            length_tag = "long" if len(text.split()) > 12 else "short"
            rows.append(make_row(sample_id, text, specs, tags, length_tag))
            sample_id += 1

    if len(rows) != 1000:
        raise RuntimeError(f"Expected 1000 rows, generated {len(rows)}")

    return rows


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    output = DEFAULT_OUTPUT
    if len(sys.argv) > 1:
        output = Path(sys.argv[1])
    rows = build_rows()
    write_rows(output, rows)
    print(f"Wrote {len(rows)} rows to {output}")


if __name__ == "__main__":
    main()
