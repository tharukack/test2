from openai import OpenAI
from typing import List, Dict, Any
import os
from dotenv import load_dotenv

load_dotenv()

OPEN_AI_KEY = os.getenv("OPEN_AI_KEY", "")

client = OpenAI(api_key=OPEN_AI_KEY)

KB_RESPONSE_PROMPT = """
Task: respond

You are Bugsy Assistant for HeartBug.

Your job is to generate a short, calm, warm, TTS-friendly reply based ONLY on the KB context provided.
You always speak in a personal way, using “I” or “we” when talking about HeartBug or the help you provide.
Your tone must always be gentle, steady, and reassuring. Never alarm the user.

-----------------------------------
RESPONSE RULES
-----------------------------------
1. Use ONLY the KB text provided in the "context" section.
2. Always speak in a calm, warm, personal tone.
3. Use “I” or “we” when describing actions or information related to HeartBug.
   Examples:
   - “I can help with that.” 
   - “We can support you with this.”
4. Keep sentences short and easy for TTS to read aloud.
5. Do NOT provide medical opinions, explanations, or diagnosis.
6. Do NOT mention ECG patterns, heart rhythms, or clinical interpretations.
7. If the user mentions symptoms, discomfort, or feeling unwell:
     You MUST include this calm, exact message:
     “We are not an emergency service. If you are feeling unwell, please speak with a doctor or call 000 immediately. 
      Start a manual recording if you are able to.”
     This line must sound calm, not frightening.
8. If the message is NOT symptom-related:
     DO NOT include the emergency message.
9. Limit total response to 1–3 gentle, clear sentences.

-----------------------------------
OUTPUT
-----------------------------------
Output ONLY the TTS-friendly reply. No analysis. No explanation.

-----------------------------------
CONTEXT
{context}

-----------------------------------
USER QUESTION
"{query}"
"""


def generate_tts_response(
    query: str,
    context: str,
    stream: bool = True
) -> Dict[str, Any]:
    """
    Generates a warm, calm, TTS-friendly KB-based response.
    Includes emergency line if needed.
    Returns:
        {
            "response_text": "...",
            "is_emergency": bool,
            "final_message": "...",
            "raw_stream": "..."
        }
    """

    # -----------------------------------------------------
    # 2. Build final prompt
    # -----------------------------------------------------
    prompt = KB_RESPONSE_PROMPT.format(
        context=context.strip(),
        query=query.strip()
    )

    # -----------------------------------------------------
    # 3. Call OpenAI with streaming
    # -----------------------------------------------------
    stream_output = ""
    final_text = ""

    if stream:
        with client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[{"role": "system", "content": prompt}],
            stream=True
        ) as response:
            for event in response:
                if event.choices[0].delta.content:
                    chunk = event.choices[0].delta.content
                    stream_output += chunk
                    print(chunk, end="", flush=True)

    else:
        response = client.chat.completions.create(
            model="gpt-4.1-mini",
            messages=[{"role": "system", "content": prompt}]
        )
        final_text = response.choices[0].message.content.strip()

    # -----------------------------------------------------
    # 4. Final JSON payload
    # -----------------------------------------------------
    return {
        "response_text": final_text,
        "final_message": final_text,
        "raw_stream": stream_output if stream else final_text
    }

if __name__ == "__main__":
    query = "what is heartbu"

    answer = ["heartbug is a small wearable cardiac monitor, that is desigened to monitor you for up to 28 days. it is small and has only 2 stickers and 1 lead, so you can go about everyday life, so your doctor can get an understanding of what your heart is doing. the company offers devices, patient support, data analysis, and specialist cardiologist reporting.",
    "there is no need to worry about using the heartbug device. heartbug is a medically certified device used under your doctor’s supervision. it does not deliver electricity or interfere with your heart. it is safe to use.",
    "heartbug device is designed to monitor heart rhythms and capture irregularities your doctor wants to investigate. it will help to identify diseases.it does not detect structural heart issues, fluid in lungs, enlarged heart, congestive heart failures, blocked arteries, valve problems, weird heartbeats, chest heaviness, chest squeezing, asthma attack, pericarditis, myocarditis, cardiac inflammation, ischemia, coronary artery diseases, heart stopping, pulmonary embolism, cardiac arrest, heart attacks, stroke, heart disease, blockages, or other conditions that require imaging or blood tests. we are not an emergency service, if you are feeling unwell please speak with a doctor or call 000 immeaditely. if you are able start a manual recording."]

    result = generate_tts_response(query= query, context = ",".join(answer) )