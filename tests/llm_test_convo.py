import requests
import uuid
from pydantic import BaseModel

class CleanOutput(BaseModel):
  clean_text: list[str]
  normalized_text: list[str]

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL_NAME = "bugsy-mistral"  # your custom model name

HISTORY_LENGTH = 2

# -----------------------------------------
# Your test input
# -----------------------------------------
raw_questions1 = [
    "hey what is heartbug",
    "can i wear it at the airport",
    "is arrhythmia dangerous",
    "is it serious disease",
    "tell me the latest news", 
    "what are the other sources to pull those",
    "can you explain that",
    "Do you know about the heartbug owener",
    "is he working"
]
raw_questions = [
    "can you do a manual recoding",
    "how to do that",
    "can you record my heart",
    "how to do it",
    "will there any problem if i do it",
    "can i play music",
    "can i try to play it"
]


# Pretend these are the assistant answers that came from vector DB or from your LLM
fake_answers1 = [
    "HeartBug is a small wearable ECG device.",
    "Yes, you can wear HeartBug through airport security.",
    "Arrhythmia can be serious depending on type.",
    "Yeah, may be.",
    "Hey I don't know much. but you can refer duckduck go for latest news",
    "I'm pulling news from different sources",
    "sure",
    "yes. he is Michal and our CEO of the company",
    "yeah"
]
fake_answers = [
    "Yes, of course. I can start a manual recording for you!",
    "Just ask me to start a manual recording",
    "Of course I can record your heart",
    "You can ask me to do a recording",
    "No that is not an issue",
    "No you can't play music",
    "Thats not an issue. but you cannot"
]


# -----------------------------------------
# Session system
# -----------------------------------------
sessions = {}

def get_session(session_id):
    if session_id not in sessions:
        sessions[session_id] = []
    return sessions[session_id]


# -----------------------------------------
# LLM call (SYSTEM is baked into model)
# -----------------------------------------
def call_llm(session_id, user_message):
    history = get_session(session_id)

    # Compose history as plain text
    history_lines = []
    for msg in history:
        role = msg["role"].capitalize()
        history_lines.append(f"{role}: {msg['content']}")

    history_block = "\n".join(history_lines)

    # Build the final prompt
    prompt = ""
    if history_block:
        prompt += history_block + "\n\n"

    prompt += f"task: clean\n {user_message}\n"

    payload = {
        "model": MODEL_NAME,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0,
            "num_predict": 256
        },
        "format": CleanOutput.model_json_schema()
    }

    print("\n--- SEND TO MODEL ---")
    print(prompt)
    print("---------------------\n")

    response = requests.post(OLLAMA_URL, json=payload).json()
    raw_output = response.get("response", "")

    # save history (only user for now)
    history.append({"role": "user", "content": user_message})

    # Keep only last 3 turns (user+assistant pairs)
    if len(history) > HISTORY_LENGTH:   # 3 user + 3 assistant
        history[:] = history[-HISTORY_LENGTH:]

    return raw_output


# -----------------------------------------
# Test runner
# -----------------------------------------
def run_test():
    session_id = str(uuid.uuid4())

    print("\n==============================")
    print("      Running 4-Step Test")
    print("==============================\n")

    for i in range(len(raw_questions)):
        q = raw_questions[i]
        fake_ans = fake_answers[i]

        print(f"\n🔵 USER QUESTION {i+1}: {q}")
        print("→ Sending to LLM (Task: clean)...")

        clean_output = call_llm(session_id, q)
        print("\n🟣 CLEAN OUTPUT:")
        print(clean_output)

        # Insert FAKE assistant answer into history
        # This simulates the real world pipeline:
        #   clean → KB search → answer → next question
        session_history = get_session(session_id)
        session_history.append({
            "role": "assistant",
            "content": fake_ans
        })

        if len(session_history) > HISTORY_LENGTH:
            session_history[:] = session_history[-HISTORY_LENGTH:]

        print("\n🟢 INSERTING FAKE ANSWER INTO HISTORY:")
        print(fake_ans)

        print("\n====================================")

    print("\n🎉 Test finished. Pronoun resolution + context tested.")


# -----------------------------------------
# Main
# -----------------------------------------
if __name__ == "__main__":
    run_test()