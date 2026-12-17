"""Send one synthetic text prompt to check the Bugsy Realtime model and API key."""

import asyncio
from getpass import getpass
import sys

from websockets.exceptions import InvalidStatus, WebSocketException

from app.core.config import Config
from app.services.realtime_provider import RealtimeError, RealtimeSession


API_KEY = ""  # Paste a key here for local testing, or leave blank for a hidden prompt.


async def check(api_key: str, model: str) -> None:
    async def ignore_delta(_text: str) -> None:
        pass

    async with asyncio.timeout(35):
        async with RealtimeSession.open(api_key, model) as session:
            await session.add_text("user", "This is a synthetic API check. Reply with OK.")
            result = await session.respond(allow_tools=False, guided=False, on_delta=ignore_delta)

    if not any(
        part.get("type") == "output_text" and part.get("text", "").strip()
        for item in result.get("output", ())
        if item.get("type") == "message"
        for part in item.get("content", ())
    ):
        raise RealtimeError("The model completed without a text reply")


def main() -> int:
    try:
        api_key = API_KEY.strip() or getpass("OpenAI API key: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("No API key supplied.", file=sys.stderr)
        return 1
    if not api_key:
        print("No API key supplied.", file=sys.stderr)
        return 1

    model = Config.OPEN_AI_REALTIME_MODEL
    try:
        asyncio.run(check(api_key, model))
    except RealtimeError as error:
        print(f"Realtime check failed: {error.code or error}", file=sys.stderr)
    except InvalidStatus as error:
        print(f"Realtime handshake failed with HTTP {error.response.status_code}.", file=sys.stderr)
    except TimeoutError:
        print("Timed out waiting for the Realtime API.", file=sys.stderr)
    except (WebSocketException, OSError):
        print("Could not connect to the Realtime API or the connection closed.", file=sys.stderr)
    else:
        print(f"OK: {model} returned a text reply.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
