import requests
import json
from textwrap import shorten

# -----------------------------
# CONFIG
# -----------------------------
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "bugsy-mistral"  # your custom model name

# Import your current CLEAN_PROMPT
RESPONSE_PROMPT = """
Task: respond

You are Bugsy Assistant for HeartBug.

Using the context below, generate a concise, friendly answer to the user's question.
If the information is not in the context, say you don’t know.
Do not hallucinate or invent details.

Context:
{knowledge_snippet}

User question:
"{query}"

Output a short, helpful answer.
"""

# -----------------------------
# TEST CASES
# -----------------------------
TEST_CASES = [
    {
        "query": "how does the HeartBug work",
        "context": (
            "The HeartBug is a small wearable ECG monitor that records the heart's electrical "
            "activity. It attaches to the chest with adhesive stickers and transmits ECG data "
            "securely to a doctor for analysis."
        ),
    },
    {
        "query": "can i wear the heartbug through airport security",
        "context": (
            "The HeartBug is safe to wear through airport security scanners. "
            "It is a medical ECG monitoring device and not affected by x-ray or metal detectors."
        ),
    },
    {
        "query": "can the heartbug play music",
        "context": (
            "The HeartBug is a medical ECG recording device. It does not have multimedia or audio functions."
        ),
    },
    {
        "query": "how do i order more stickers",
        "context": (
            "Patients can request replacement electrode stickers by contacting HeartBug support "
            "or through their prescribing clinic."
        ),
    },
    {
        "query": "what is the weather today",
        "context": (
            "This context covers only the HeartBug device and medical ECG monitoring. "
            "It does not include weather information."
        ),
    },
]



# -----------------------------
# HELPER FUNCTIONS
# -----------------------------
def call_ollama_response(query: str, knowledge_snippet: str) -> str:
    """Send the prompt with given context and query to the LLM."""
    prompt = RESPONSE_PROMPT.format(knowledge_snippet=knowledge_snippet, query=query)

    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.3,
            "num_predict": 300,
            "stop": ["Note:", "Explanation:", "Response:"],
        },
    }

    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        return data.get("response", "").strip()
    except Exception as e:
        return f"[ERROR: {e}]"


# -----------------------------
# MAIN TEST RUNNER
# -----------------------------
if __name__ == "__main__":
    print("\n🤖 Testing Bugsy LLM RAG-Style Response Generation\n" + "=" * 65)

    for i, case in enumerate(TEST_CASES, 1):
        print(f"\n{i}. 🧩 Query: {case['query']}")
        print("📘 Context:")
        print(f"   {case['context'][:200]}...")
        print("🧠 Model Response:")
        result = call_ollama_response(case["query"], case["context"])
        print(f"✅ {result}\n" + "-" * 65)