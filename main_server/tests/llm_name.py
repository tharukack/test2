
import requests
import json
from textwrap import shorten

# -----------------------------
# CONFIG
# -----------------------------
OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "mistral"  # your custom model name


# -----------------------------
# TEST CASES
# -----------------------------
TEST_INPUTS = [
    # ✅ Simple requests
    ""
]


# -----------------------------
# HELPER FUNCTIONS
# -----------------------------
def call_ollama_cleaner(text: str) -> str:
    """
    Sends the given text to the Bugsy LLM cleaner model and returns the response.
    """
    payload = {
        "model": MODEL,
        "prompt": "Tell me your name",
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": 256,
            "stop": ["Note:", "Explanation:", "Summary:"],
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
# MAIN
# -----------------------------
if __name__ == "__main__":
    print("\n🔍 Testing Bugsy LLM Cleaner\n" + "=" * 40)

    for i, text in enumerate(TEST_INPUTS, 1):
        print(f"\n{i}. 🗣️ Input:")
        print(shorten(text, width=200))
        cleaned = call_ollama_cleaner(text)
        print("✅ Output:")
        print(cleaned)
        print("-" * 40)