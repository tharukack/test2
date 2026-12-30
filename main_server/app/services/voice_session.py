"""One authenticated mobile voice session and its interruptible turn pipeline."""

import asyncio
from collections import deque
from dataclasses import dataclass, field
import json
import logging
import re
import struct
from time import monotonic
from uuid import uuid4

from httpx import HTTPError
from starlette.websockets import WebSocketDisconnect

from app.core.config import Config
from app.services.google_tts_client import GoogleSynthesisError
from app.services.pocket_client import SynthesisError
from app.services.realtime_provider import RealtimeError
from app.services.realtime_tools import HANDOFF, SERVER_TOOLS, STOP_REPLIES, mobile_result, lookup_faq, validate_tool
from app.utils.keyword_corrector import KeywordCorrector


log = logging.getLogger(__name__)
keyword_corrector = KeywordCorrector()
MIC_FRAME_BYTES = 640
AUDIO_HEADER = struct.Struct("!QI")
MAX_BUFFERED_SAMPLES = 5760  # 240 ms of 24 kHz playback
MAX_PAUSED_PCM_CHUNKS = 512  # At most 2 MiB of one pending phrase.
MAX_TOOL_ROUNDS = 3
MOBILE_TOOL_TIMEOUT = 15
STICKER_AGREEMENT_TIMEOUT = 8
FLOW_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
PHRASE_LIMIT = 240
PHRASE_BREAK = re.compile(r"[.!?](?:[\"”']?)(?=\s)|\n")


def control(raw):
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("Invalid voice control frame")
    event = json.loads(raw)
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise ValueError("Invalid voice control frame")
    return event


@dataclass
class Turn:
    number: int
    capture_revision: int = 0
    transcript: str = ""
    route: str = "realtime_reply"
    status: str = "completed"
    end_session: bool = False
    kb_ids: set[str] = field(default_factory=set)
    assistant_items: set[str] = field(default_factory=set)
    tool_items: list[str] = field(default_factory=list)
    calls: set[str] = field(default_factory=set)
    mobile_called: bool = False
    task: asyncio.Task | None = None
    interrupted: bool = False
    settled: bool = False
    pending: tuple[str, str, asyncio.Future] | None = None
    sent: int = 0
    played: int = 0
    phrases: list[tuple[int, str]] = field(default_factory=list)
    receipt: asyncio.Event = field(default_factory=asyncio.Event)
    audio_started: bool = False
    playback_finished: bool = False
    playback_paused: bool = False
    speech_ended: float = 0
    first_text: float = 0
    first_audio: float = 0
    first_played: float = 0
    asr_finished: float = 0
    cancelled_at: float = 0
    usage: list[dict] = field(default_factory=list)

    def heard(self):
        return " ".join(text for end, text in self.phrases if end <= self.played)


@dataclass(frozen=True)
class StickerConfirmation:
    id: str
    question: str


class VoiceSession:
    def __init__(self, mobile, realtime, tts, endpoint, state, session_id, context, save_turn, save_local,
                 *, dashboard_test=False, lookup_patient=None, tts_label="Pocket TTS", pause_barge_in=False,
                 classify_agreement=None, demo_resume_token=None):
        self.mobile = mobile
        self.realtime = realtime
        self.tts = tts
        self.tts_label = tts_label
        self.endpoint = endpoint
        self.state = state
        self.session_id = session_id
        self.context = context
        self.lookup_patient = lookup_patient
        self.save_turn = save_turn
        self.save_local = save_local
        self.dashboard_test = dashboard_test
        self.demo_resume_token = demo_resume_token
        self.turn = Turn(0)
        self.turn_number = 0
        self.pause_barge_in = pause_barge_in
        self.tentative: Turn | None = None
        self.turn_lock = asyncio.Lock()
        self.classify_agreement = classify_agreement
        self.sticker_flow_id: str | None = None
        self.sticker_confirmation: StickerConfirmation | None = None
        self.sticker_confirmation_ids: set[str] = set()
        self.sticker_outcome: str | None = None
        self.capture_revision = 0
        self.pipeline = asyncio.Lock()
        self.send_lock = asyncio.Lock()
        self.jobs = set()
        self.pending_transcripts: dict[int, asyncio.Task[str]] = {}
        self.finished = asyncio.Event()
        self.failed = False
        self.credit, self.credit_at = 25, monotonic()

    async def send(self, kind, **fields):
        async with self.send_lock:
            await self.mobile.send_json({"type": kind, **fields})

    async def run(self):
        details = {"thinker": Config.OPEN_AI_REALTIME_MODEL, "tts": self.tts_label} if self.dashboard_test else {}
        if self.demo_resume_token is not None:
            details["demoResumeToken"] = self.demo_resume_token
        await self.send("session.ready", version=2, input_sample_rate=16_000, output_sample_rate=24_000, **details)
        capture = asyncio.create_task(self.receive())
        finished = asyncio.create_task(self.finished.wait())
        try:
            await asyncio.wait({capture, finished, self.realtime.reader}, return_when=asyncio.FIRST_COMPLETED)
            if capture.done():
                await capture
            elif self.realtime.reader.done():
                self.realtime.reader.result()
                raise RealtimeError("Realtime disconnected")
        finally:
            capture.cancel()
            finished.cancel()
            await asyncio.gather(capture, finished, return_exceptions=True)
            async with self.turn_lock:
                self.cancel_tentative()
                await self.interrupt(self.turn, notify=False)
            transcripts = tuple(self.pending_transcripts.values())
            for task in transcripts:
                task.cancel()
            await asyncio.gather(*self.jobs, *transcripts, return_exceptions=True)
            self.pending_transcripts.clear()
        if self.failed:
            raise RealtimeError("Voice pipeline disconnected")

    async def receive(self):
        while True:
            packet = await self.mobile.receive()
            if packet["type"] == "websocket.disconnect":
                return
            pcm = packet.get("bytes")
            if pcm is not None:
                await self.receive_audio(pcm)
                continue

            event = control(packet.get("text"))
            kind = event["type"]
            if kind == "session.end":
                async with self.turn_lock:
                    self.cancel_tentative()
                    await self.interrupt(self.turn)
                    await self.send("session.ended")
                return
            if kind == "audio.played":
                self.receive_playback_receipt(event)
            elif kind == "tool.result":
                self.receive_tool_result(event)
            elif kind in {"sticker_order.started", "sticker_order.confirmation", "sticker_order.ended"}:
                self.receive_sticker_order(event)
            elif kind == "guidance" and type(event.get("enabled")) is bool:
                # Previous apps sent this signal even when no guided flow was active.
                continue
            elif kind == "history.local":
                text = event.get("text")
                if not isinstance(text, str) or not 0 < len(text.strip()) <= 1000:
                    raise ValueError("Invalid local history entry")
                text = text.strip()
                await self.save_local(text)
                # Add app-spoken context before handling the next microphone frames.
                await self.realtime.add_text("assistant", text)
            else:
                raise ValueError("Unsupported voice event")

    def receive_sticker_order(self, event):
        flow_id = event.get("flowId")
        if not isinstance(flow_id, str) or not FLOW_ID.fullmatch(flow_id):
            raise ValueError("Invalid sticker flow ID")
        kind = event["type"]
        if kind == "sticker_order.started":
            if self.sticker_flow_id is not None:
                return
            self.sticker_flow_id = flow_id
        elif flow_id != self.sticker_flow_id:
            return
        elif kind == "sticker_order.ended":
            outcome = event.get("outcome")
            if outcome not in ("placed", "cancelled", "timed_out", "failed"):
                raise ValueError("Invalid sticker order outcome")
            self.sticker_outcome = outcome
            self.sticker_flow_id = None
            self.sticker_confirmation = None
            self.sticker_confirmation_ids.clear()
        else:
            confirmation_id, question = event.get("confirmationId"), event.get("question")
            if not isinstance(confirmation_id, str) or not FLOW_ID.fullmatch(confirmation_id):
                raise ValueError("Invalid sticker confirmation ID")
            if not isinstance(question, str) or not 0 < len(question.strip()) <= 400:
                raise ValueError("Invalid sticker confirmation question")
            if confirmation_id in self.sticker_confirmation_ids:
                return
            self.sticker_confirmation_ids.add(confirmation_id)
            self.sticker_confirmation = StickerConfirmation(confirmation_id, question.strip())
        # Buffered speech and outstanding ASR belong to the previous route or question.
        self.capture_revision += 1
        if self.endpoint is not None:
            self.endpoint.reset_capture()
        self.cancel_tentative()
        for task in self.pending_transcripts.values():
            task.cancel()
            self.jobs.add(task)
            task.add_done_callback(self.jobs.discard)
        self.pending_transcripts.clear()

    async def receive_audio(self, pcm):
        now = monotonic()
        self.credit = min(25, self.credit + (now - self.credit_at) * 53)
        self.credit_at = now
        if len(pcm) != MIC_FRAME_BYTES or self.credit < 1:
            raise ValueError("Invalid microphone stream")
        self.credit -= 1
        turn = self.turn
        playback_active = not turn.interrupted and not turn.playback_paused and turn.sent > turn.played
        events = await asyncio.to_thread(self.endpoint.feed, pcm, playback_active=playback_active)
        for kind, audio in events:
            async with self.turn_lock:
                if kind == "started":
                    await self.start_utterance()
                else:
                    turn = self.tentative or self.turn
                    turn.speech_ended = monotonic()
                    await self.send("user.speech.ended", turn=turn.number)
                    if audio and turn.capture_revision == self.capture_revision:
                        if self.sticker_flow_id is None or self.sticker_confirmation is not None:
                            self.queue_transcription(turn, audio)
                    if self.pending_transcripts:
                        run_turn = self.check_barge_in if self.tentative is turn else self.process
                        turn.task = asyncio.create_task(run_turn(turn))
                        self.jobs.add(turn.task)
                        turn.task.add_done_callback(self.jobs.discard)
                    elif self.tentative is turn:
                        self.tentative = None
                        await self.resume_reply()

    async def start_utterance(self):
        self.turn_number += 1
        candidate = Turn(self.turn_number, capture_revision=self.capture_revision)
        reply = self.turn
        if self.tentative is not None:
            # Recheck the interruption after the next utterance ends, keeping earlier ASR jobs.
            self.cancel_tentative()
            self.tentative = candidate
        elif self.pause_barge_in and reply.sent > reply.played and not reply.settled and not reply.interrupted:
            self.tentative = candidate
            reply.playback_paused = True
            reply.receipt.set()
            await self.send("audio.pause", rid=str(reply.number), turn=reply.number)
        else:
            await self.interrupt(reply)
            self.turn = candidate
        await self.send("user.speech.started", turn=candidate.number)

    def cancel_tentative(self):
        turn = self.tentative
        self.tentative = None
        if turn is not None and turn.task is not None:
            turn.task.cancel()

    async def resume_reply(self):
        reply = self.turn
        await self.send("audio.resume", rid=str(reply.number), turn=reply.number)
        reply.playback_paused = False
        reply.receipt.set()

    async def check_barge_in(self, turn):
        # Keep the reply paused until all captured parts of the interruption are checked.
        captured = await self.collect_transcripts(turn, tentative=True)
        numbers, fragments = captured
        try:
            async with self.turn_lock:
                if self.tentative is not turn:
                    return
                self.tentative = None
                if not fragments:
                    self.clear_transcripts(numbers)
                    await self.resume_reply()
                    return
                await self.interrupt(self.turn)
                self.turn = turn
        except (OSError, WebSocketDisconnect):
            self.finished.set()
            return
        await self.process(turn, captured=captured)

    async def interrupt(self, turn, *, notify=True):
        if turn.task is None or turn.task.done() or turn.interrupted or turn.settled:
            return
        turn.interrupted = True
        turn.cancelled_at = monotonic()
        turn.task.cancel()
        if turn.audio_started and not turn.playback_finished and notify:
            await self.cancel_audio(turn)
            log.info("Realtime playback cancel sent turn=%d cancel_ms=%.1f",
                     turn.number, (monotonic() - turn.cancelled_at) * 1000)

    async def cancel_audio(self, turn):
        caption = {"text": turn.heard()} if self.dashboard_test else {}
        await self.send("audio.cancel", rid=str(turn.number), turn=turn.number, **caption)

    def receive_playback_receipt(self, event):
        turn = self.turn
        samples = event.get("samples")
        if (not turn.interrupted and turn.audio_started and event.get("rid") == str(turn.number)
                and type(samples) is int and turn.played < samples <= turn.sent):
            if not turn.first_played:
                turn.first_played = monotonic()
            turn.played = samples
            turn.receipt.set()

    def receive_tool_result(self, event):
        turn = self.turn
        if turn.interrupted or turn.pending is None:
            return
        call_id, name, future = turn.pending
        if event.get("id") == call_id and not future.done():
            future.set_result(mobile_result(name, event.get("status"), event.get("data", {})))

    async def transcribe(self, turn, pcm):
        state = self.state
        session_key = str(self.session_id)
        utterance = str(turn.number)
        try:
            async with asyncio.timeout(state.asr_timeout):
                await state.asr_client.push_chunk(session_key, utterance, 0, True, pcm)
                return (await state.asr_registry.await_final(
                    session_key, utterance, timeout_s=state.asr_timeout
                )).strip()[:6000]
        finally:
            await state.asr_registry.discard(session_key, utterance)

    def queue_transcription(self, turn, pcm):
        self.pending_transcripts[turn.number] = asyncio.create_task(self.transcribe(turn, pcm))

    async def collect_transcripts(self, turn, *, tentative=False):
        numbers, fragments = [], []
        for number, task in tuple(self.pending_transcripts.items()):
            if number > turn.number:
                break
            try:
                # Cancelling a reply may stop the waiter while the audio still needs a transcript.
                text = await asyncio.shield(task)
            except asyncio.CancelledError:
                if task.cancelled() and turn.capture_revision != self.capture_revision:
                    return [], []
                raise
            except Exception as error:
                if number == turn.number and not tentative:
                    raise
                log.warning("Voice transcription failed turn=%d kind=%s", number, type(error).__name__)
                text = ""
            numbers.append(number)
            if text:
                fragments.append(text)
        turn.asr_finished = monotonic()
        return numbers, fragments

    def clear_transcripts(self, numbers):
        for number in numbers:
            self.pending_transcripts.pop(number, None)

    async def submit_transcripts(self, turn, numbers, fragments):
        async def submit():
            turn.transcript = "\n".join(fragments)
            if self.dashboard_test:
                await self.send("user.text", turn=turn.number, text=turn.transcript)
            if self.sticker_outcome is not None:
                outcome = self.sticker_outcome
                self.sticker_outcome = None
                await self.realtime.add_text("system", f"The app reports that the sticker order flow ended with status: {outcome}.")
            corrected = "\n".join(keyword_corrector.correct(text) for text in fragments)
            await self.realtime.add_text("user", corrected)
            self.clear_transcripts(numbers)

        # Keep the Realtime item and the pending queue in sync if speech begins during the write.
        task = asyncio.create_task(submit())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise

    async def process(self, turn, *, captured=None):
        async with self.pipeline:
            try:
                if captured is None:
                    captured = await self.collect_transcripts(turn)
                numbers, fragments = captured
                if not fragments or turn.capture_revision != self.capture_revision:
                    self.clear_transcripts(numbers)
                    return
                if self.sticker_flow_id is not None:
                    self.clear_transcripts(numbers)
                    await self.process_sticker_confirmation(turn, fragments)
                    return
                await self.submit_transcripts(turn, numbers, fragments)
                if turn.capture_revision != self.capture_revision:
                    return
                await self.generate(turn)
                await self.finish_playback(turn)
                if turn.end_session:
                    turn.settled = True
                    await self.send("session.ended")
            except asyncio.CancelledError:
                turn.status = "interrupted"
                # New turns wait for the cancelled generation and its context edits to settle.
                try:
                    await self.reconcile_interruption(turn)
                except Exception as exc:
                    log.warning("Realtime interruption cleanup failed kind=%s", type(exc).__name__)
                    self.failed = True
                raise
            except Exception as exc:
                turn.status = "failed"
                log.warning("Realtime voice turn failed turn=%d kind=%s", turn.number, type(exc).__name__)
                if turn.audio_started and not turn.playback_finished and not turn.interrupted:
                    try:
                        await self.cancel_audio(turn)
                    except (OSError, RuntimeError):
                        pass
                self.failed = True
            finally:
                turn.settled = True
                try:
                    if turn.transcript:
                        async with asyncio.timeout(3):
                            await self.save_turn(turn)
                except Exception as exc:
                    log.error("Voice transcript write failed kind=%s", type(exc).__name__)
                self.log_timing(turn)
                if self.failed or turn.end_session and turn.status == "completed":
                    self.finished.set()

    async def process_sticker_confirmation(self, turn, fragments):
        flow_id = self.sticker_flow_id
        confirmation = self.sticker_confirmation
        if confirmation is None:
            return
        turn.route = "sticker_order_agreement"
        turn.transcript = "\n".join(fragments)
        decision = None
        if self.classify_agreement is not None:
            try:
                async with asyncio.timeout(STICKER_AGREEMENT_TIMEOUT):
                    decision = await self.classify_agreement(turn.transcript, confirmation.question)
            except TimeoutError:
                log.warning("Sticker agreement timed out turn=%d", turn.number)
        if (turn.capture_revision != self.capture_revision or flow_id != self.sticker_flow_id
                or confirmation is not self.sticker_confirmation):
            return
        self.sticker_confirmation = None
        await self.send(
            "sticker_order.agreement", flowId=flow_id, confirmationId=confirmation.id,
            decision=decision.decision if decision is not None else "UNCERTAIN",
        )

    async def reconcile_interruption(self, turn):
        if turn.route == "sticker_order_agreement":
            return
        items, response = await self.realtime.interrupt()
        if response is not None:
            await self.record_response_usage(turn, response)
        for item_id, kind in items.items():
            if kind == "message":
                turn.assistant_items.add(item_id)
            elif kind == "function_call":
                turn.tool_items.append(item_id)
        for item_id in dict.fromkeys([*reversed(turn.tool_items), *sorted(turn.assistant_items)]):
            await self.realtime.delete_item(item_id)
        if heard := turn.heard():
            await self.realtime.add_text("assistant", heard)

    async def generate(self, turn):
        for _ in range(MAX_TOOL_ROUNDS):
            response = await self.respond(
                turn, allow_tools=True, on_delta=lambda delta: self.note_text(turn)
            )
            text, messages, calls = self.read_response(turn, response)
            if not calls:
                if not text:
                    raise RealtimeError("Model returned an empty reply")
                await self.speak_text(turn, text)
                return

            for item_id in messages:
                turn.assistant_items.discard(item_id)
                await self.realtime.delete_item(item_id)
            terminal = False
            sticker_handoff = False
            for call in calls:
                turn.tool_items.append(call["id"])
                call_id = call["call_id"]
                if call_id in turn.calls:
                    continue
                turn.calls.add(call_id)
                if terminal:
                    result = {"status": "unavailable"}
                else:
                    result, terminal = await self.execute_tool(turn, call)
                output_id = uuid4().hex
                turn.tool_items.append(output_id)
                await self.realtime.add_tool_output(call_id, result, output_id)
                if call.get("name") == "sticker_order" and result["status"] == "opened":
                    sticker_handoff = True
            if turn.route in {"stop", "realtime_tool_stop"}:
                if heard := turn.heard():
                    await self.add_assistant_item(turn, heard)
                return
            if turn.route in {
                "realtime_tool_manual_recording", "realtime_tool_show_heart",
                "realtime_tool_contact_clinic", "realtime_tool_emergency",
            }:
                return
            if sticker_handoff or self.sticker_flow_id is not None:
                return
            if terminal:
                break

        if turn.route == "patient_care_escalation":
            response = await self.respond(
                turn, allow_tools=False, on_delta=lambda delta: self.note_text(turn)
            )
            _, messages, _ = self.read_response(turn, response)
            for item_id in messages:
                turn.assistant_items.discard(item_id)
                await self.realtime.delete_item(item_id)
            await self.add_assistant_item(turn, HANDOFF)
            await self.speak_text(turn, HANDOFF)
        else:
            await self.stream_final_reply(turn)

    async def add_assistant_item(self, turn, text):
        item_id = uuid4().hex
        turn.assistant_items.add(item_id)
        await self.realtime.add_item(
            id=item_id, type="message", role="assistant",
            content=[{"type": "output_text", "text": text}],
        )

    async def respond(self, turn, *, allow_tools, on_delta):
        try:
            response = await self.realtime.respond(
                allow_tools=allow_tools, on_delta=on_delta,
            )
        except RealtimeError as error:
            if error.response is not None:
                await self.record_response_usage(turn, error.response)
            raise
        await self.record_response_usage(turn, response)
        return response

    async def record_response_usage(self, turn, response):
        usage = response.get("usage")
        if not usage:
            return

        input_tokens = usage.get("input_tokens") or 0
        output_tokens = usage.get("output_tokens") or 0
        cached = (usage.get("input_token_details") or {}).get("cached_tokens") or 0
        reasoning = (usage.get("output_token_details") or {}).get("reasoning_tokens") or 0
        has_tool_call = any(item["type"] == "function_call" for item in response.get("output", ()))
        entry = {
            "response_id": response["id"],
            "phase": "realtime_tool_call" if has_tool_call else "realtime_reply",
            "status": response["status"],
            "model": Config.OPEN_AI_REALTIME_MODEL,
            "prompt_cache_key": "",
            "prompt_tokens": input_tokens,
            "cached_prompt_tokens": cached,
            "uncached_prompt_tokens": max(0, input_tokens - cached),
            "completion_tokens": output_tokens,
            "total_tokens": usage.get("total_tokens") or input_tokens + output_tokens,
            "reasoning_tokens": reasoning,
            "accepted_prediction_tokens": 0,
            "rejected_prediction_tokens": 0,
        }
        turn.usage.append(entry)
        log.info(
            "Realtime usage response=%s turn=%d phase=%s status=%s input=%d cached=%d output=%d total=%d",
            entry["response_id"], turn.number, entry["phase"], entry["status"], input_tokens,
            cached, output_tokens, entry["total_tokens"],
        )
        if self.dashboard_test:
            try:
                await self.send("response.usage", turn=turn.number, **entry)
            except (OSError, RuntimeError, WebSocketDisconnect):
                pass

    async def note_text(self, turn):
        if not turn.first_text:
            turn.first_text = monotonic()

    def read_response(self, turn, response):
        messages, calls, text = [], [], []
        for item in response.get("output", ()):
            if item["type"] == "function_call":
                calls.append(item)
            elif item["type"] == "message":
                messages.append(item["id"])
                text.extend(part["text"] for part in item.get("content", ()) if part.get("type") == "output_text")
        turn.assistant_items.update(messages)
        return " ".join(text).strip(), messages, calls

    async def execute_tool(self, turn, call):
        started = monotonic()
        name = call.get("name")
        try:
            args = validate_tool(name, json.loads(call.get("arguments") or "{}"))
        except (TypeError, ValueError):
            args = None
        terminal = False
        if args is None:
            result = {"status": "invalid_arguments"}
        elif name == "lookup_heartbug_kb":
            result = await asyncio.to_thread(lookup_faq, self.state.voice_kb, args["query"])
            turn.kb_ids.update(row["id"] for row in result.get("matches", ()))
        elif name == "get_patient_context":
            field = args["field"]
            value = None if args.get("refresh") else self.context.get(field)
            if not value and self.lookup_patient is not None:
                fresh = await self.lookup_patient()
                value = fresh.get(field) if fresh else None
                if value:
                    self.context[field] = value
            result = {"status": "found", field: value} if value else {"status": "unavailable"}
        elif name == "request_patient_care":
            turn.route = "patient_care_escalation"
            # TODO: deliver the escalation to the approved Patient Care queue.
            result, terminal = {"status": "completed", "message": HANDOFF}, True
        elif turn.mobile_called:
            result = {"status": "unavailable"}
        else:
            if name == "stop":
                turn.route = "realtime_tool_stop"
                await self.play_stop_reply(turn, args["style"])
                args = {}
            result = await self.call_mobile(turn, name, args)
            status = result["status"]
            turn.route = "stop" if name == "stop" and status == "completed" else "realtime_tool_" + name
            turn.end_session = (
                turn.route == "stop"
                or name == "contact_clinic" and status == "opened"
                or name == "emergency" and status in {"opened", "unavailable"}
            )
            terminal = name != "device_status"
        safe_name = name if args is not None else "invalid_tool"
        log.info("Realtime tool name=%s call_id=%s status=%s", safe_name, call["call_id"], result["status"])
        if self.dashboard_test and safe_name in SERVER_TOOLS:
            await self.send(
                "tool.executed", id=call["call_id"], name=safe_name,
                status=result["status"], elapsed=round((monotonic() - started) * 1000),
            )
        return result, terminal

    async def call_mobile(self, turn, name, args):
        turn.mobile_called = True
        call_id = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        turn.pending = (call_id, name, future)
        try:
            await self.send("tool.call", id=call_id, turn=turn.number, name=name, arguments=args)
            return await asyncio.wait_for(future, MOBILE_TOOL_TIMEOUT)
        except TimeoutError:
            return {"status": "failed", "reason": "timeout"}
        finally:
            turn.pending = None

    async def stream_final_reply(self, turn):
        phrases = asyncio.Queue(24)

        async def consume():
            while (phrase := await phrases.get()) is not None:
                await self.speak_phrase(turn, phrase)

        async def produce():
            pending = ""
            received_delta = False

            async def on_delta(delta):
                nonlocal pending, received_delta
                received_delta = True
                await self.note_text(turn)
                pending += delta
                ready, pending = split_phrases(pending)
                for phrase in ready:
                    await phrases.put(phrase)

            response = await self.respond(turn, allow_tools=False, on_delta=on_delta)
            text, _, calls = self.read_response(turn, response)
            if calls or not text:
                raise RealtimeError("Invalid terminal tool reply")
            if pending.strip():
                await phrases.put(pending.strip())
            elif not received_delta:
                ready, tail = split_phrases(text)
                for phrase in [*ready, tail.strip()]:
                    if phrase:
                        await phrases.put(phrase)
            await phrases.put(None)

        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(consume())
            tasks.create_task(produce())

    async def speak_text(self, turn, text):
        phrases, pending = split_phrases(text)
        for phrase in [*phrases, pending.strip()]:
            if phrase:
                await self.speak_phrase(turn, phrase)

    async def speak_phrase(self, turn, phrase):
        first_pcm_at = None
        playback_wait = 0.0
        deferred_pcm: deque[bytes] = deque()

        async def send_pcm(pcm, *, defer_if_paused=False):
            nonlocal playback_wait
            samples = len(pcm) // 2
            wait_started = monotonic()
            try:
                ready = await self.wait_for_playback(
                    turn, max(0, turn.sent + samples - MAX_BUFFERED_SAMPLES),
                    defer_if_paused=defer_if_paused,
                )
            finally:
                playback_wait += monotonic() - wait_started
            if not ready:
                return False
            async with self.send_lock:
                if turn.interrupted:
                    raise asyncio.CancelledError
                if defer_if_paused and turn.playback_paused:
                    return False
                if not turn.audio_started:
                    await self.mobile.send_json({"type": "audio.start", "rid": str(turn.number), "turn": turn.number})
                    turn.audio_started = True
                    turn.first_audio = monotonic()
                offset = turn.sent
                turn.sent += samples
                await self.mobile.send_bytes(AUDIO_HEADER.pack(turn.number, offset) + pcm)
            return True

        async def play(pcm):
            nonlocal first_pcm_at
            if first_pcm_at is None:
                first_pcm_at = monotonic()
            while deferred_pcm and await send_pcm(deferred_pcm[0], defer_if_paused=True):
                deferred_pcm.popleft()
            if not deferred_pcm and await send_pcm(pcm, defer_if_paused=True):
                return
            # Keep reading the current TTS response during a pause so the provider
            # can finish the phrase and release its worker without waiting on the app.
            if len(deferred_pcm) >= MAX_PAUSED_PCM_CHUNKS:
                await send_pcm(deferred_pcm.popleft())
            deferred_pcm.append(pcm)

        status = "failed"
        requested_at = monotonic()
        try:
            await self.tts.synthesize(phrase, play)
            while deferred_pcm:
                await send_pcm(deferred_pcm.popleft())
            status = "completed"
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        finally:
            request_ms = (monotonic() - requested_at) * 1000
            first_pcm_ms = None if first_pcm_at is None else round((first_pcm_at - requested_at) * 1000, 1)
            log.info(
                "TTS request session=%s turn=%d phrase=%d provider=%r status=%s chars=%d "
                "request_ms=%.1f first_pcm_ms=%s playback_wait_ms=%.1f",
                self.session_id, turn.number, len(turn.phrases) + 1, self.tts_label, status, len(phrase),
                request_ms, first_pcm_ms, playback_wait * 1000,
            )

        turn.phrases.append((turn.sent, phrase))
        if self.dashboard_test:
            await self.send("reply.text", rid=str(turn.number), text=" ".join(text for _, text in turn.phrases))

    async def play_stop_reply(self, turn, style):
        try:
            await self.speak_phrase(turn, STOP_REPLIES[style])
            await self.finish_playback(turn)
        except (HTTPError, SynthesisError, GoogleSynthesisError, TimeoutError) as error:
            log.warning("Stop reply audio failed turn=%d kind=%s", turn.number, type(error).__name__)
            if turn.audio_started:
                await self.cancel_audio(turn)
                turn.playback_finished = True

    async def finish_playback(self, turn):
        if not turn.audio_started or turn.playback_finished:
            return
        if self.dashboard_test:
            # The browser worklet needs an end marker to drain a short final buffer.
            await self.send("audio.end", rid=str(turn.number))
        await self.wait_for_playback(turn, turn.sent)
        await self.send("audio.done", rid=str(turn.number), turn=turn.number)
        turn.playback_finished = True

    async def wait_for_playback(self, turn, minimum, *, defer_if_paused=False):
        loop = asyncio.get_running_loop()
        paused = False
        async with asyncio.timeout(6) as timeout:
            while turn.playback_paused or turn.played < minimum:
                if defer_if_paused and turn.playback_paused:
                    return False
                if paused != turn.playback_paused:
                    paused = turn.playback_paused
                    timeout.reschedule(None if paused else loop.time() + 6)
                turn.receipt.clear()
                await turn.receipt.wait()
        return True

    def log_timing(self, turn):
        if not turn.speech_ended:
            return

        def elapsed(at):
            return round((at - turn.speech_ended) * 1000) if at else None
        log.info(
            "Realtime turn=%d route=%s status=%s asr_ms=%s first_text_ms=%s first_pcm_ms=%s first_played_ms=%s",
            turn.number, turn.route, turn.status, elapsed(turn.asr_finished), elapsed(turn.first_text),
            elapsed(turn.first_audio), elapsed(turn.first_played),
        )


def split_phrases(text):
    phrases = []
    while text:
        boundary = PHRASE_BREAK.search(text, 0, PHRASE_LIMIT + 1)
        if boundary:
            end = boundary.end()
        elif len(text) > PHRASE_LIMIT:
            end = text.rfind(" ", 0, PHRASE_LIMIT)
            if end <= 0:
                end = PHRASE_LIMIT
        else:
            break
        if phrase := text[:end].strip():
            phrases.append(phrase)
        text = text[end:].lstrip()
    return phrases, text
