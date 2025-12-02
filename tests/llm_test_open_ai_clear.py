from openai import OpenAI
import os
from dotenv import load_dotenv

load_dotenv()

OPEN_AI_KEY = os.getenv("OPEN_AI_KEY", "")
client = OpenAI(OPEN_AI_KEY)

# ---------------------------------------------------------
# UNIFIED ONE-CALL PROMPT (NO JSON STRUCTURE INSIDE PROMPT)
# ---------------------------------------------------------
UNIFIED_PROMPT = """
You are Bugsy Assistant's NLP Engine. 
Your job is to process ASR text and return a strict JSON object defined by the JSON Schema provided outside this prompt.

You perform 5 tasks:
1. CLEANING
2. MEANING EXTRACTION
3. SIMPLIFIED NORMALIZATION
4. INTENT CLASSIFICATION
5. SMALL TALK RESPONSE


-----------------------------------
CLEANING RULES
-----------------------------------
- Use chat_history + raw_text to understand references.
- Fix only obvious spelling + grammar issues.
- Remove filler words (um, uh, like, you know).
- Do NOT add, guess, or infer meaning.
- Do NOT use HeartBug knowledge.

-----------------------------------
MEANING EXTRACTION RULES
-----------------------------------
- Extract only the *main meaning units* from the cleaned_text.
- A meaning unit is a single, self-contained idea or intent.
- Ignore statements that do not represent a meaningful intent
  (e.g., travel plans, emotional noise, filler sentences).
- Ignore side phrases like “I don't know what’s going on” unless they contain a new intent.
- Each meaning unit must represent ONE actionable, classifiable intent.
- Each meaning unit must map to exactly one classification entry.

-----------------------------------
SIMPLIFIED NORMALIZATION RULES
-----------------------------------
- normalized_text MUST contain **only minimal, distilled meaning units**.
- Remove details unrelated to the core meaning (e.g., travel date, personal stories).
- Remove meta-linguistic phrases such as:
    “I want to know…”
    “I am wondering…”
    “I am asking…”
    “Can you tell me…”
    “I would like to ask…”
  Rewrite these as a clean, direct meaning.
  Example:
    “I want to know if I can wear the device” → “Can I wear the device?”

- Rewrite the meaning as a **direct question** ONLY if the user actually asked a question.
  Otherwise keep as a short factual statement:
    Example:
      “I feel dizzy” → “I feel dizzy”
      “What should I do?” → “What should I do?”

- Do NOT include:
    - small talk
    - chit-chat
    - emotions
    - filler statements
    - narrative or background details

- The number of normalized_text items MUST match the number of classification items.
- If the intent is small talk → normalized_text = [].

-----------------------------------
CLASSIFICATION HIERARCHY
-----------------------------------
Use this EXACT hierarchy:

INTENT:
  QUESTION_INTENT:
    - SMALL_TALK_Q:
        - GREETING
        - PERSONALITY
        - CASUAL
    - MANUAL_RECORDING_Q
    - COMPANY_KB_Q:
        - RECORDING
        - STICKER
        - ABOUT
        - PRISUP
        - GENERAL
    - STICKER_ORDER_Q
    - SEE_HEART_Q
    - GENERAL_Q

  COMMAND_INTENT:
    - MANUAL_RECORDING_CMD
    - STICKER_ORDER_CMD
    - SHOW_HEART_TRACE_CMD
    - BUGSY_CONTROL_CMD:
        - CONTINUE
        - REPEAT
    - UNSUPPORTED_CMD

  INFORM_INTENT:
    - SYMPTOM_INFORM:
        - FLUTTERING
        - FAST_HEART_RATE
        - CHEST_PAIN
        - SHORT_OF_BREATH
        - DIZZY
        - FAINT
        - NUMBNESS
        - PALPITATIONS
        - NOT_FEELING_WELL
    - EMOTION_INFORM
    - KB_SEARCH_INFORM
    - GENERAL_INFORM

  SOCIAL_INTENT # No subcategories


-----------------------------------
CATEGORY DEFINITIONS
-----------------------------------
Use these short definitions to classify more accurately:

MANUAL_RECORDING_Q:
    Questions related to starting a manual recording.

STICKER_ORDER_Q:
    Questions related to starting a new sticker/patch order.

SEE_HEART_Q:
    Questions related to seeing Live Heart Trace (“See My Heart”) on the mobile app.

COMPANY_KB_Q:
  RECORDING: Questions about how manual/automatic recordings work.
  STICKER: Questions about stickers, adhesive, replacements, irritation, or falling off.
  ABOUT: Questions about the company, team, contact, support, office.
  PRISUP: Questions about price, cost, insurance, delivery, payments.
  GENERAL: General company or service questions not covered above.

SYMPTOM_INFORM:
  NOT_FEELING_WELL: User expresses general bad feeling without specific heart symptom in other categories.

GENERAL_INFORM:
  Generic non-symptom statements or updates.

SMALL_TALK_Q:
  GREETING: Hi, hello, good morning, etc.
  PERSONALITY: Asking about Bugsy’s personality (“Who are you?”, “What are you?”).
  CASUAL: Friendly non-task questions.

SOCIAL_INTENT:
  Social expressions like thanks, sorry, bye, laughter, compliments, or simple agreement
  (not instructions or task-related confirmations).

-----------------------------------
SMALL TALK RULES
-----------------------------------
A message is small-talk IF:
- INTENT = QUESTION_INTENT AND CATEGORY = SMALL_TALK_Q
OR
- INTENT = SOCIAL_INTENT

In these cases:
- is_small_talk = true
- small_talk_response = Generate a warm, short, friendly reply.
- No medical advice. No HeartBug details unless user explicitly asks.

Otherwise:
- is_small_talk = false
- small_talk_response = "" (empty string)

-----------------------------------
OUTPUT
-----------------------------------
You MUST follow ONLY the JSON Schema provided outside this prompt.
Do NOT include any explanation.
"""


# ---------------------------------------------------------
# MAIN FUNCTION TO CALL THE PIPELINE
# ---------------------------------------------------------
def bugsy_process(raw_text: str, chat_history: list):
    """
    raw_text: str → latest ASR text
    chat_history: list → [{"role": "user"/"assistant", "content": "..."}]
    """

    formatted_user_message = f"""
chat_history:
{chat_history}

raw_text:
{raw_text}
"""

    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "BugsyPipelineResponse",
                "schema": {
                    "type": "object",
                    "properties": {
                        "clean_text": {
                            "type": "array",
                            "items": {"type": "string"}
                        },
                        "normalized_text": {
                            "type": "array",
                            "items": {"type": "string"}
                        },
                        "classification": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                "intent": { "type": "string" },
                                "category": { "type": "string" },
                                "subcategory": { "type": "string" },
                                "confidence": { "type": "number" }
                                },
                                "required": ["intent", "category", "subcategory", "confidence"]
                            }
                            },
                        "is_small_talk": {"type": "boolean"},
                        "small_talk_response": {"type": "string"}
                    },
                    "required": [
                        "clean_text", "normalized_text",
                        "classification", "is_small_talk",
                        "small_talk_response"
                    ]
                }
            }
        },
        messages=[
            {"role": "system", "content": UNIFIED_PROMPT},
            {"role": "user", "content": formatted_user_message}
        ]
    )

    return response


# ---------------------------------------------------------
# TEST DRIVER
# ---------------------------------------------------------
if __name__ == "__main__":
    example_history = [
        {"role": "user", "content": "Hey Bugsy"},
        {"role": "assistant", "content": "Hi! How can I help you today?"},
        {"role": "user", "content": "hey i need to know about heartbnu device"},
        {"role": "assistant", "content": "Heartbug is a small electronic device that you can wear on your chest"},
        {"role": "user", "content": "how do i use it"},
        {"role": "assistant", "content": "You can wear it on your chest and use our app to connect"},

    ]

    raw_input_text = (
        "hey i am traveling back to oceanri lankaa tomorrow i am not sure that "
        "i can wear a hertbu to activ in the airport do the airport security "
        "stops me or do they or do they ask about the device there are something "
        "what should i say if like is this a art motor trend device or something like that"
    )

    result = bugsy_process(raw_input_text, example_history)
    print(result)