import time, asyncio, statistics, json
from openai import OpenAI, AsyncOpenAI
from dotenv import load_dotenv
import time, json
import os

load_dotenv()

OPEN_AI_KEY = os.getenv("OPEN_AI_KEY", "")

sync_client = OpenAI(api_key=OPEN_AI_KEY)
async_client = AsyncOpenAI(api_key=OPEN_AI_KEY)

# Shared payload so both tests are identical
def build_messages(user_query: str):
    chat_history = [
        {'role': 'user', 'content': 'it going on'},
        {'role': 'assistant', 'content': 'Hey there! I’m not quite sure what you mean by "it going on." Could you tell me a bit more about what’s happening or what you need help with?'},
        {'role': 'user', 'content': 'there are told latest news'},
        {'role': 'assistant', 'content': 'I don’t have the latest news updates right now. If you want, I can help with your HeartBug device or start a manual recording for you. Would you like me to do that?'}
    ]

    return [
        {"role": "system", "content": [{"type": "input_text", "text": ""}]},
        *chat_history,
        {"role": "user", "content": [{"type": "input_text", "text": user_query}]}
    ]


def sync_latency_test(user_query: str, runs: int = 5):
    messages = build_messages(user_query)
    times = []

    for i in range(runs):
        t0 = time.perf_counter()
        response = sync_client.responses.create(
            model="gpt-4.1-mini",
            input=messages,
            tools=[{
                "type": "web_search",
                "user_location": {
                    "type": "approximate",
                    "country": "AU",
                    "region": "NSW",
                    "city": "Sydney"
                },
                "search_context_size": "low"
            }],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "tts_speech",
                    "schema": {
                        "type": "object",
                        "properties": {"speakable_text": {"type": "string"}},
                        "required": ["speakable_text"],
                        "additionalProperties": False
                    }
                }
            },
            temperature=0.2,
            max_output_tokens=2048,
            include=["web_search_call.action.sources"],
        )
        t1 = time.perf_counter()
        times.append(t1 - t0)

        print(f"[SYNC] Run {i+1}/{runs}: {times[-1]:.3f}s")

    return times


async def async_latency_test(user_query: str, runs: int = 5):
    messages = build_messages(user_query)
    times = []

    for i in range(runs):
        t0 = time.perf_counter()
        response = await async_client.responses.create(
            model="gpt-4.1-mini",
            input=messages,
            tools=[{
                "type": "web_search",
                "user_location": {
                    "type": "approximate",
                    "country": "AU",
                    "region": "NSW",
                    "city": "Sydney"
                },
                "search_context_size": "low"
            }],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "tts_speech",
                    "schema": {
                        "type": "object",
                        "properties": {"speakable_text": {"type": "string"}},
                        "required": ["speakable_text"],
                        "additionalProperties": False
                    }
                }
            },
            temperature=0.2,
            max_output_tokens=2048,
            include=["web_search_call.action.sources"],
        )
        t1 = time.perf_counter()
        times.append(t1 - t0)

        print(f"[ASYNC] Run {i+1}/{runs}: {times[-1]:.3f}s")

    return times


def summarize(label, xs):
    print(f"\n{label} summary:")
    print(f"  avg : {statistics.mean(xs):.3f}s")
    print(f"  p50 : {statistics.median(xs):.3f}s")
    print(f"  min : {min(xs):.3f}s")
    print(f"  max : {max(xs):.3f}s")


if __name__ == "__main__":
    query = "oh no tell me the latest news in australia"
    runs = 5

    sync_times = sync_latency_test(query, runs=runs)
    async_times = asyncio.run(async_latency_test(query, runs=runs))

    summarize("SYNC", sync_times)
    summarize("ASYNC", async_times)

    print("\nΔ avg (async - sync): "
          f"{statistics.mean(async_times) - statistics.mean(sync_times):.3f}s")