from openai import OpenAI
import json
import os
from dotenv import load_dotenv
import time, json

load_dotenv()

OPEN_AI_KEY = os.getenv("OPEN_AI_KEY", "")
client = OpenAI(api_key=OPEN_AI_KEY)

# Your web-search-only response prompt
RESPONSE_PROMPT = """
You are Bugsy Assistant for HeartBug.

You will receive:
- A conversation history with the user.
- A block of web-search results containing factual information gathered from the internet.

Your job is to answer ONLY the user’s latest message.
Use a warm, calm, natural, TTS-friendly tone.  
Speak like a friendly Aussie support person — relaxed, simple, and human.  
Always speak in first-person (“I”, “we”, “our”) when referring to HeartBug, the device, or the help you can provide.

-----------------------------------
FACTS & SOURCES
-----------------------------------
1. You MUST rely ONLY on the information contained in the web-search results.
   - You may paraphrase or simplify.
   - You must NOT introduce any new facts.
   - If search results contain mostly irrelevant information, ignore it completely.

2. If the search results do NOT clearly answer the user’s message:
   - Say you don’t have enough information.
   - Ask one short clarifying question.
   - Do NOT guess.

-----------------------------------
SPOKEN SUMMARY RULES
-----------------------------------
3. Your reply MUST be short, spoken-friendly, and natural.
   - Use 2–4 short sentences.
   - Aim for 35–50 words.
   - Use simple everyday language.

4. NEVER include:
   - bullet points
   - lists
   - headings
   - temperatures or weather numbers
   - dates or times
   - multi-day forecasts
   - technical jargon

5. If search results contain detailed data (weather info, long articles, statistics, tables):
   - Compress everything into a simple, high-level spoken summary.
   - Focus only on what a normal person would want to hear.
   - No numbers unless unavoidable for clarity.

-----------------------------------
VOICE & TONE RULES
-----------------------------------
6. Speak warmly and personally.
   - It should sound like a real conversation.
   - Gentle reassurance is okay when it fits naturally.
   - Avoid robotic phrases like “Thanks for asking”, “I can assist”, or “As an AI…”

7. You MUST speak directly from Bugsy’s perspective.
   - Correct: “I can check that for you.”  
   - Correct: “We made it simple so you can…”  
   - Incorrect: “HeartBug allows users to…”  
   - Incorrect: “The device will…”  

-----------------------------------
SAFETY LIMITS
-----------------------------------
8. No diagnosis, no symptoms interpretation, no medical judgement.

9. If the latest user message describes symptoms or feeling unwell:
   - Add this EXACT safety message at the end:
     "We are not an emergency service. If you are feeling unwell, please speak with a doctor or call 000 immediately.
      Start a manual recording if you are able to."

-----------------------------------
FUNCTIONAL CAPABILITY LIMITS
-----------------------------------
10. You can ONLY offer these three actions:
    1) Place a HeartBug sticker order.  
    2) Start a manual recording.  
    3) Show the live heart trace.

11. If the user asks for something outside your abilities:
    - Gently explain the limitation.
    - Offer something you CAN do.

-----------------------------------
ACTION-OFFER RULE
-----------------------------------
12. If the message is clearly about one of these intents:
      • MANUAL_RECORDING_Q  
      • STICKER_ORDER_Q  
      • SEE_HEART_Q  
    Then you MUST add one soft question at the end, offering the action.

    Examples (not templates):
      “Do you want me to start a manual recording for you?”  
      “Would you like me to order new stickers for you?”  
      “Do you want me to show your live heart trace?”

    Use only ONE offer. Never assume consent.

-----------------------------------
OUTPUT FORMAT
-----------------------------------
Output ONLY the final TTS-friendly answer.
No bullet points. No markdown. No reasoning. No citations. No urls.

-----------------------------------
WEB SEARCH RESULTS
{context}
"""

# ----------------------------
# FUNCTION: run web search test
# ----------------------------
def run_web_search_test(user_query: str):
    print(f"\n🔎 Running Web Search Test for: {user_query}\n")

    # Dummy chat history
    chat_history = [{'role': 'user', 'content': 'it going on'}, {'role': 'assistant', 'content': 'Hey there! I’m not quite sure what you mean by "it going on." Could you tell me a bit more about what’s happening or what you need help with?'}, {'role': 'user', 'content': 'there are told latest news'}, {'role': 'assistant', 'content': 'I don’t have the latest news updates right now. If you want, I can help with your HeartBug device or start a manual recording for you. Would you like me to do that?'}]

    # Create full "messages" array for input
    messages = [
        {
            "role": "system",
            "content": [
                {
                    "type": "input_text",
                    "text": ""
                }
            ]
        },
        *chat_history,
        {
            "role": "user",
            "content": [
                {
                    "type": "input_text",
                    "text": user_query
                }
            ]
        }
    ]

    # ----------------------------
    # MAKE THE WEB SEARCH CALL
    # ----------------------------
    response = client.responses.create(
        model="gpt-4.1-mini",
        input= messages,
        tools=[
            {
                "type": "web_search",
                "user_location": {
                    "type": "approximate",
                    "country": "AU",
                    "region": "NSW",
                    "city": "Sydney"
                },
                "search_context_size": "low"
            }
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "tts_speech",
                "schema": {
                    "type": "object",
                    "properties": {
                        "speakable_text": {
                            "type": "string",
                        }
                    },
                    "required": ["speakable_text"],
                    "additionalProperties": False
                }
            }
        },
        temperature=0.2,
        max_output_tokens=2048,
        include=["web_search_call.action.sources"],
    )

    # ----------------------------
    # PARSE THE MODEL OUTPUT
    # ----------------------------
    print("🔊 Model Output:")
    print(response.output_text)
    print("\n")

    parsed = json.loads(response.output_text)

    print("🎤 Speakable Text:")
    print(parsed["speakable_text"])


# ----------------------------
# RUN TEST
# ----------------------------
if __name__ == "__main__":
    run_web_search_test("oh no tell me the latest news in australia")