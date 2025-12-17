import requests
import json
from textwrap import shorten

# -----------------------------
# CONFIG
# -----------------------------
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "bugsy-mistral"  # your custom model name
TIMEOUT = 120

# Import your current CLEAN_PROMPT
# --- Cleaning Prompt with dual output ---
CLEAN_PROMPT = """
Task: clean


You are Bugsy Assistant. Your job is to process raw transcriptions from users.

You must return a **JSON object** with two fields:
- "clean_text": A list of cleaned sentences (each short and clear). Fix minor ASR errors, remove filler words, and break combined phrases into separate sentences.
- "normalized_text": A list of concise, **structurally aligned** sentences optimized for vector search. Use the pattern: <subject> <verb> <object>.

Follow these strict rules:
1. Fix only clear ASR spelling errors.
2. DO NOT summarize or abstract meaning.
3. In "clean_text", preserve user-friendly phrasing.
4. In "normalized_text":
   - Keep sentence structure simple: <subject> <verb> <object>.
   - Replace pronouns:
       * “you”, “your” → always “assistant” (never “patient”)
       * “i”, “me”, “my” → always “patient”
       * “it”, “this”, “that”, “bug”, "device" → “heartbug device”
   - Keep all lowercase, no punctuation.
   - Remove filler verbs (“can”, “please”, “do”, etc.).
   - Include domain entities: heartbug device, assistant, patient, patch, ecg, doctor.
5. Never create new descriptive phrases (e.g., “mode”, “emotion”, “request”).
6. Output strictly as JSON with:
   - "clean_text": [list of sentences]
   - "normalized_text": [list of short, aligned phrases]
7. Never include explanations.

Example:
Input: "hey can you tell me latest news and do a manual recording"
Output:
{{
  "clean_text": ["Can you tell me the latest news?", "Do a manual recording."],
  "normalized_text": ["assistant tell patient latest news", "assistant start manual recording"]
}}

Input: "can you go offline"
Output:
{{
  "clean_text": ["Can you go offline?"],
  "normalized_text": ["assistant go offline"]
}}

Now process this transcription:

{user_text}
"""

# -----------------------------
# TEST CASES
# -----------------------------
TEST_INPUTS = [
    # ✅ Simple requests
    "please tell me latest news",
    "what do you know about latest news",

    "can you do a manual recoding",
    "how to do a manual recording",
    "can you record my heart",
    "uhm hi bugsy how are you start recording",
    "can you do a recording for me",
    "i'm not feeling well. do a recording for me",
    "i'm feeling dizzy. do a recording please",
    "do you know how to start a recording",
    "how to start manual recordin",

    "can you order stickers",
    "how do i order stickers",
    "pleae order stickers for me",
    "is there a way to order stickes",
    "what are the ways to order stickers",
    "do you know how to order stickers",
    "tell me how to order stickers",

    "can i see my ecg",
    "how to see my ecg",
    "can i see my heart",
    "how to see my heart",
    "does this support see my heart",
    "tell me how can i see my heart",


    "please order sticker and show ecg",
    "how can i see my ecg in the app",

    "how does the HEARTBUG recording works",
    "How do I know about my heart",

    # ✅ Complex/compound question
    (
        "hey i am traveling back to oceanri lankaa tomorrow i am not sure that "
        "i can wear a HEARTBUG to activ in the airport do the airport security "
        "stops me or do they or do they ask about the device there are something "
        "what should i say if like is this a art motor trend device or something like that"
    ),

    # ✅ Mixed greetings + commands
    "hi bugsy good morning can you show me my ecg and start a recording",
    "hey bugsy can you tell me the latest news and order stickers",

    "do you know about af",
    "do you know aboout atrial fiberlation",
    "what is arrithmia",
    "I need to know about heartbug how does it work can i playmusic from it",

    "how are you today",
    "can i wear heartbug all day",
    "do you record me all day",
    "hows the weather in sydney",
    "are you real",
    "is stockmartket going up",
    "aer you bygsy or boxy"
]

TEST_INPUTS2 = [
    # ✅ Simple requests
    "who built you",
    "who programmed you",
    "what can you do",
    "what are you made of",
    "what can you do",
    "who are you",
    "can i call you bugsy",
    "aer you bygsy or boxy",
    "what should i call you",
    "are you boxy from heartbug",
    "can i call you buksy bug",
    "do you love me",
    "can you go offline",
    "How do I start a recording"
]

TEST3 ='''
how can i see my real time heartbeat
how can i confirm the see my heart feature works
how can i check my heart rhythm updates
how can i find see my heart feature in the menu
how can i see my live monitoring data
'''

test3_list = [line.strip() for line in TEST3.strip().split('\n') if line.strip()]

CANONICAL_MAP = {
    "display": "show",
    "view": "show",
    "see": "show",
    "buy": "order",
    "purchase": "order",
    "adhesive": "patch",
    "stickers": "patch",
    "stickes": "patch",
    "sticker": "patch",
    "patches": "patch",
    "bug": "heartbug device",
}

def canonicalize_tokens(normalizedList: list) -> list:
    canList = []
    for text in normalizedList:
        for src, dst in CANONICAL_MAP.items():
            text = re.sub(rf"\b{src}\b", dst, text)
        canList.append(text)
    return canList


import json

import json, re

def safe_parse_llm_json(raw: str):
    """
    Tries to parse the LLM response into a dict with 'clean_text' and 'normalized_text'.
    Handles nested JSON, stringified JSON, and trailing commas.
    """
    raw = raw.strip()
    # print(raw)

    # Remove Markdown formatting if present
    raw = re.sub(r"^```(json|JSON)?", "", raw)
    raw = re.sub(r"```$", "", raw)

    # ✅ Remove trailing commas inside lists/objects
    raw = re.sub(r",\s*([\]\}])", r"\1", raw)

    # Case 1: Try to parse directly
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            inner_candidate = parsed.get("clean_text")
            # Handle nested JSON text in clean_text
            if (
                isinstance(inner_candidate, list)
                and len(inner_candidate) == 1
                and isinstance(inner_candidate[0], str)
                and inner_candidate[0].strip().startswith("{")
            ):
                try:
                    inner_json = json.loads(
                        re.sub(r",\s*([\]\}])", r"\1", inner_candidate[0])
                    )
                    parsed = inner_json
                except json.JSONDecodeError:
                    pass
        return parsed
    except json.JSONDecodeError:
        pass

    # Case 2: Retry after removing escaped chars
    try:
        cleaned = raw.replace("\\n", "").replace("\\", "")
        cleaned = re.sub(r",\s*([\]\}])", r"\1", cleaned)
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Fallback
    return {"clean_text": [raw], "normalized_text": []}


# -----------------------------
# HELPER FUNCTIONS
# -----------------------------
def call_ollama_cleaner(text: str):
    """
    Sends the given text to the Bugsy LLM cleaner model and returns parsed JSON.
    """
    payload = {
        "model": MODEL,
        "prompt": CLEAN_PROMPT.format(user_text=text),
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 256,
            "stop": ["Note:", "Explanation:", "Summary:"],
        },
    }

    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        raw = data.get("response", "").strip()


        parsed = safe_parse_llm_json(raw)

        clean_text = parsed.get("clean_text", [])
        normalized = parsed.get("normalized_text", [])
        if isinstance(normalized, str):
            normalized = [normalized.strip()]
        if isinstance(clean_text, str):
            clean_text = [clean_text.strip()]

        normalized = canonicalize_tokens(normalized)
        return {"clean_text": clean_text, "normalized_text": normalized}

    except Exception as e:
        return {"error": str(e), "clean_text": text, "normalized_text": []}


# -----------------------------
# MAIN TEST
# -----------------------------
if __name__ == "__main__":
    print("\n🔍 Testing Bugsy LLM Cleaner\n" + "=" * 50)

    for i, text in enumerate(test3_list, 1):
        print(f"\n{i}. Input: {shorten(text, width=120)}")
        result = call_ollama_cleaner(text)

        if "error" in result:
            print(f"❌ Error: {result['error']}")
        else:
            print(f"Normalized: {json.dumps(result['normalized_text'], indent=2, ensure_ascii=False)}")