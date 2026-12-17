"""Text-only OpenAI Realtime transport. One event reader per mobile session."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
import json
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

from websockets.asyncio.client import connect

from app.services.realtime_tools import INSTRUCTIONS, TOOL_SCHEMAS


class RealtimeError(RuntimeError):
    def __init__(self, message: str, *, code=None, response=None):
        super().__init__(message)
        self.response = response
        self.code = code if isinstance(code, str) and code in {
            "invalid_api_key", "insufficient_quota", "rate_limit_exceeded",
            "model_not_found", "invalid_request_error", "session_expired", "string_above_max_length",
        } else None


@dataclass
class Response:
    events: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(512))
    id: str | None = None
    result: dict | None = None
    created: asyncio.Event = field(default_factory=asyncio.Event)
    items: dict[str, str] = field(default_factory=dict)
    done: asyncio.Event = field(default_factory=asyncio.Event)


class RealtimeSession:
    def __init__(self, socket):
        self.socket = socket
        today = datetime.now(ZoneInfo("Australia/Sydney")).date()
        self.instructions = f"{INSTRUCTIONS}\nToday's date in Australia/Sydney is {today.isoformat()}."
        self.active: Response | None = None
        self.item_events: dict[str, asyncio.Future] = {}
        self.reader: asyncio.Task | None = None
        self.reader_error: RealtimeError | None = None

    @classmethod
    @asynccontextmanager
    async def open(cls, api_key: str, model: str):
        if not api_key:
            raise RealtimeError("OpenAI key is missing")
        url = "wss://api.openai.com/v1/realtime?" + urlencode({"model": model})
        async with connect(
            url, additional_headers={"Authorization": "Bearer " + api_key},
            open_timeout=8, close_timeout=2, max_size=256 * 1024, max_queue=24,
            compression=None,
        ) as socket:
            session = cls(socket)
            await session.configure(model)
            session.reader = asyncio.create_task(session.read_events())
            try:
                yield session
            finally:
                session.reader.cancel()
                await asyncio.gather(session.reader, return_exceptions=True)

    async def send(self, event_type, **payload):
        if self.reader is not None and self.reader.done():
            raise self.reader_error or RealtimeError("Realtime disconnected")
        await self.socket.send(json.dumps({"type": event_type, **payload}, separators=(",", ":")))

    async def configure(self, model):
        async with asyncio.timeout(6):
            await self.await_setup_event("session.created")
            await self.send("session.update", session={
                "type": "realtime",
                "model": model,
                "instructions": self.instructions,
                "output_modalities": ["text"],
                "tools": TOOL_SCHEMAS,
                "tool_choice": "auto",
                "max_output_tokens": 384,
            })
            await self.await_setup_event("session.updated")

    async def await_setup_event(self, expected):
        while True:
            event = json.loads(await self.socket.recv())
            if event["type"] == expected:
                return
            if event["type"] == "error":
                raise RealtimeError("Realtime session setup failed", code=(event.get("error") or {}).get("code"))

    async def read_events(self):
        try:
            async for message in self.socket:
                event = json.loads(message)
                kind = event["type"]
                if kind == "error":
                    code = (event.get("error") or {}).get("code")
                    if code == "response_cancel_not_active" and self.active and self.active.done.is_set():
                        continue
                    raise RealtimeError("Realtime event rejected", code=code)

                if kind in {"conversation.item.added", "conversation.item.done", "conversation.item.deleted"}:
                    item_id = event.get("item_id") or event.get("item", {}).get("id")
                    waiter = self.item_events.get(item_id)
                    if waiter is not None and not waiter.done():
                        waiter.set_result(True)

                response = self.active
                if response is None:
                    continue
                if kind == "response.created":
                    response.id = event["response"]["id"]
                    response.created.set()
                elif kind == "response.done" and event["response"]["id"] == response.id:
                    response.result = event["response"]
                    for item in response.result.get("output", ()):
                        response.items[item["id"]] = item["type"]
                    response.events.put_nowait(event)
                    response.done.set()
                elif event.get("response_id") == response.id and response.id:
                    if kind == "response.output_item.added":
                        item = event["item"]
                        response.items[item["id"]] = item["type"]
                    elif kind == "response.output_text.delta":
                        response.events.put_nowait(event)
        except RealtimeError as error:
            self.reader_error = error
            raise
        finally:
            for waiter in self.item_events.values():
                if not waiter.done():
                    waiter.set_result(False)
            if self.active is not None and not self.active.done.is_set():
                self.active.created.set()
                self.active.done.set()
                if not self.active.events.full():
                    self.active.events.put_nowait(None)

    async def change_item(self, event_type, tracked_id, **payload):
        waiter = asyncio.get_running_loop().create_future()
        self.item_events[tracked_id] = waiter
        async def update():
            async with asyncio.timeout(4):
                await self.send(event_type, **payload)
                if not await waiter:
                    raise self.reader_error or RealtimeError("Realtime disconnected while updating conversation")

        operation = asyncio.create_task(update())
        try:
            await asyncio.shield(operation)
        except asyncio.CancelledError:
            # Complete the already issued item edit before interruption cleanup.
            await operation
            raise
        finally:
            self.item_events.pop(tracked_id, None)

    async def add_item(self, **item):
        # Client-generated conversation item IDs can be at most 32 characters.
        item_id = item.get("id") or uuid4().hex
        await self.change_item("conversation.item.create", item_id, item={**item, "id": item_id})
        return item_id

    async def add_text(self, role, text):
        content_type = "output_text" if role == "assistant" else "input_text"
        return await self.add_item(
            type="message", role=role, content=[{"type": content_type, "text": text}]
        )

    async def add_tool_output(self, call_id, output, item_id):
        await self.add_item(
            id=item_id, type="function_call_output", call_id=call_id,
            output=json.dumps(output, separators=(",", ":")),
        )

    async def delete_item(self, item_id):
        await self.change_item("conversation.item.delete", item_id, item_id=item_id)

    async def respond(self, *, allow_tools, guided, on_delta):
        if self.active is not None:
            raise RealtimeError("Overlapping Realtime responses")
        response = self.active = Response()
        settings = {"output_modalities": ["text"], "tool_choice": "auto" if allow_tools else "none"}
        if guided:
            settings["instructions"] = self.instructions + "\nThe app has an active guided yes/no confirmation."
        async with asyncio.timeout(20):
            await self.send("response.create", response=settings)
            while True:
                event = await response.events.get()
                if event is None:
                    raise self.reader_error or RealtimeError("Realtime disconnected before response completion")
                if event["type"] == "response.output_text.delta":
                    await on_delta(event["delta"])
                    continue
                result = event["response"]
                self.active = None
                if result["status"] != "completed":
                    raise RealtimeError("Realtime response did not complete", response=result)
                return result

    async def interrupt(self):
        """Drain the cancelled response before allowing another response on this socket."""
        response = self.active
        if response is None:
            return {}, None
        async with asyncio.timeout(4):
            await response.created.wait()
            if not response.done.is_set():
                await self.send("response.cancel", response_id=response.id)
                await response.done.wait()
            if self.reader is not None and self.reader.done():
                raise RealtimeError("Realtime disconnected during interruption")
        self.active = None
        return response.items, response.result
