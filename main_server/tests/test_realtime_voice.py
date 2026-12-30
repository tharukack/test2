import asyncio
from datetime import datetime, timezone
import json
import logging
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.services import realtime_provider
from app.services.realtime_provider import RealtimeError, RealtimeSession
from app.services.speech_vad import SpeechEndpoint, SileroStream, load_silero
from app.services.transcription.asr_runtime import UtteranceRegistry
from app.services.voice_session import AUDIO_HEADER, Turn, VoiceSession, split_phrases


def test_silero_endpoint_uses_preroll_and_trims_silence():
    probabilities = iter([0.94] * 8 + [0.95] * 5 + [0.94] * 32)
    endpoint = SpeechEndpoint(SimpleNamespace(probability=lambda pcm: next(probabilities)))
    pcm = b"".join(index.to_bytes(2, "little") * 512 for index in range(45))
    before_end = pcm[:-1024]
    events = []
    for offset in range(0, len(before_end), 640):
        events.extend(endpoint.feed(before_end[offset:offset + 640]))
    assert events == [("started", b"")]
    assert endpoint.feed(pcm[-1024:]) == [("ended", pcm[3 * 1024:15 * 1024])]


def test_silero_requires_consecutive_high_confidence_windows_during_playback():
    probabilities = iter([0.94, 0.95, 0.94, 0.95, 0.95, 0.95] + [0.94] * 32)
    endpoint = SpeechEndpoint(SimpleNamespace(probability=lambda pcm: next(probabilities)))
    windows = [index.to_bytes(2, "little") * 512 for index in range(38)]
    for window in windows[:4]:
        assert endpoint.feed(window, playback_active=True) == []
    assert endpoint.feed(windows[4], playback_active=True) == [("started", b"")]
    assert endpoint.feed(b"".join(windows[5:]), playback_active=True) == [
        ("ended", b"".join(windows[:8])),
    ]


def test_packaged_silero_runs_on_cpu():
    silero = SileroStream(load_silero())
    assert all(0 <= silero.probability(bytes(1024)) < 0.35 for _ in range(10))


def test_phrase_stream_holds_unfinished_text():
    ready, partial = split_phrases("Hi there! I can help with")
    assert ready == ["Hi there!"]
    assert partial == "I can help with"
    assert split_phrases(partial + " HeartBug. One more thing") == (
        ["I can help with HeartBug."], "One more thing",
    )


class ProviderSocket:
    def __init__(self):
        self.upstream, self.downstream = asyncio.Queue(), asyncio.Queue()

    async def send(self, message):
        await self.upstream.put(json.loads(message))

    async def recv(self):
        return json.dumps(await self.downstream.get())

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.recv()

    async def event(self, kind, **fields):
        await self.downstream.put({"type": kind, **fields})

    async def request(self, kind):
        request = await asyncio.wait_for(self.upstream.get(), 1)
        assert request["type"] == kind
        return request


def test_realtime_text_session_and_cancel_drain(monkeypatch, caplog):
    monkeypatch.delenv("ENV", raising=False)
    caplog.set_level(logging.INFO, logger=realtime_provider.__name__)
    times = iter((datetime(2026, 12, 17, 13, 0, 0, tzinfo=timezone.utc),))
    monkeypatch.setattr(
        realtime_provider, "datetime", SimpleNamespace(now=lambda zone: next(times).astimezone(zone))
    )

    async def run():
        socket = ProviderSocket()
        realtime = RealtimeSession(socket)
        setup = asyncio.create_task(realtime.configure("gpt-realtime-2.1-mini"))
        await socket.event("session.created")
        update = (await socket.request("session.update"))["session"]
        assert update["output_modalities"] == ["text"]
        assert update["tool_choice"] == "auto"
        assert "Sydney, NSW, Australia" in update["instructions"]
        assert update["instructions"].endswith("The reference time zone is Australia/Sydney. The local date is 2026-12-18.")
        assert "00:00:00" not in update["instructions"]
        assert all(tool["type"] == "function" for tool in update["tools"])
        assert {"contact_clinic", "emergency", "stop"} <= {tool["name"] for tool in update["tools"]}
        await socket.event("session.updated")
        await setup
        realtime.reader = asyncio.create_task(realtime.read_events())
        try:
            user = asyncio.create_task(realtime.add_text("user", "Hello"))
            item = (await socket.request("conversation.item.create"))["item"]
            assert len(item["id"]) <= 32
            assert item["content"] == [{"type": "input_text", "text": "Hello"}]
            await socket.event("conversation.item.added", item=item)
            await user
            delta_received = asyncio.Event()

            async def on_delta(delta):
                assert delta == "Hi"
                delta_received.set()

            response = asyncio.create_task(realtime.respond(allow_tools=True, on_delta=on_delta))
            request = (await socket.request("response.create"))["response"]
            assert request == {"tool_choice": "auto"}
            await socket.event("response.created", response={"id": "r1"})
            await socket.event("response.output_item.added", response_id="r1",
                               item={"id": "a1", "type": "message"})
            await socket.event("response.output_text.delta", response_id="r1", delta="Hi")
            await delta_received.wait()
            response.cancel()
            await asyncio.gather(response, return_exceptions=True)
            cancel = asyncio.create_task(realtime.interrupt())
            await socket.request("response.cancel")
            cancelled = {
                "id": "r1", "status": "cancelled", "output": [],
                "usage": {"input_tokens": 75, "output_tokens": 2},
            }
            await socket.event("response.done", response=cancelled)
            assert await cancel == ({"a1": "message"}, cancelled)
            assert realtime.active is None

            response = asyncio.create_task(realtime.respond(allow_tools=False, on_delta=on_delta))
            request = (await socket.request("response.create"))["response"]
            assert request == {"tool_choice": "none"}
            await socket.event("response.created", response={"id": "r2"})
            completed = {"id": "r2", "status": "completed", "output": []}
            await socket.event("response.done", response=completed)
            assert await response == completed
        finally:
            realtime.reader.cancel()
            await asyncio.gather(realtime.reader, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), 3))
    assert "Realtime sent event=session.update" in caplog.text
    assert "The local date is 2026-12-18." in caplog.text
    assert "Current date and time" not in caplog.text
    assert "Realtime sent event=conversation.item.create" in caplog.text
    assert '"redacted_chars":5' in caplog.text
    assert "Hello" not in caplog.text
    assert "Realtime sent event=response.cancel" in caplog.text


@pytest.mark.parametrize(("env", "log_test_content", "shows_content"), [
    (None, False, False),
    ("prod", False, False),
    ("dev", False, True),
    ("prod", True, True),
])
def test_realtime_receive_log_previews_the_completed_response(caplog, monkeypatch, env, log_test_content, shows_content):
    if env is None:
        monkeypatch.delenv("ENV", raising=False)
    else:
        monkeypatch.setenv("ENV", env)
    caplog.set_level(logging.INFO, logger=realtime_provider.__name__)

    async def run():
        socket = ProviderSocket()
        realtime = RealtimeSession(socket, log_test_content=log_test_content)
        reader = asyncio.create_task(realtime.read_events())
        reply = {
            "id": "r1", "status": "completed",
            "usage": {"input_tokens": 75, "output_tokens": 8, "total_tokens": 83},
            "output": [
                message("a1", "Example reply. " + "x" * 400),
                call("t1", "lookup_heartbug_kb", query="Example lookup"),
            ],
        }
        try:
            context = 'APP_PATIENT_CONTEXT\n{"firstName":"Example Patient"}'
            send_context = asyncio.create_task(realtime.add_text("user", context))
            item = (await socket.request("conversation.item.create"))["item"]
            await socket.event("conversation.item.added", item=item)
            await send_context

            response = asyncio.create_task(realtime.respond(allow_tools=True, on_delta=None))
            await socket.request("response.create")
            await socket.event("response.created", response={"id": "r1"})
            await socket.event("response.done", response=reply)
            assert await response == reply
            output = {"status": "found", "answer": "Example result"}
            send_output = asyncio.create_task(realtime.add_tool_output("call_t1", output, "tool_output"))
            item = (await socket.request("conversation.item.create"))["item"]
            assert json.loads(item["output"]) == output
            await socket.event("conversation.item.added", item=item)
            await send_output
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), 3))
    received = [record.getMessage() for record in caplog.records if "Realtime received" in record.getMessage()]
    assert len(received) == 1
    assert received[0].startswith("Realtime received event=response.done bytes=")
    preview = json.loads(received[0].partition(" data=")[2])
    assert preview["id"] == "r1"
    assert preview["status"] == "completed"
    assert "usage" not in preview
    assert preview["output"][1]["name"] == "lookup_heartbug_kb"
    text = preview["output"][0]["content"][0]["text"]
    if shows_content:
        assert "Example Patient" in caplog.text
        assert text.startswith("Example reply.")
        assert text.endswith("…")
        assert "Example lookup" in caplog.text
        assert "Example result" in caplog.text
    else:
        assert text == {"redacted_chars": 415}
        assert "redacted_chars" in preview["output"][1]["arguments"]
        assert "Example" not in caplog.text


def test_realtime_send_log_bounds_preview_and_redacts_tool_output(caplog, monkeypatch):
    monkeypatch.delenv("ENV", raising=False)
    caplog.set_level(logging.INFO, logger=realtime_provider.__name__)

    async def run():
        socket = ProviderSocket()
        realtime = RealtimeSession(socket)
        await realtime.send("response.create", response={"model": "x" * 1000})
        output = json.dumps({"value": "private patient value"})
        await realtime.send("conversation.item.create", item={
            "type": "function_call_output", "call_id": "call_1", "output": output,
        })

    asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    preview = messages[0].partition(" data=")[2]
    assert len(preview) == realtime_provider.LOG_PREVIEW_LIMIT + 1
    assert preview.endswith("…")
    assert "function_call_output" in messages[1]
    assert "call_1" in messages[1]
    assert "private patient value" not in caplog.text


def message(item_id, text):
    return {"type": "message", "id": item_id, "content": [{"type": "output_text", "text": text}]}


def call(item_id, name, **args):
    return {"type": "function_call", "id": item_id, "call_id": "call_" + item_id,
            "name": name, "arguments": json.dumps(args)}


class FakeRealtime:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.events = []
        self.usage = iter(())
        self.response_count = 0
        self.interrupted_response = None

    async def add_text(self, role, text):
        self.events.append((role, text))

    async def add_item(self, **item):
        assert len(item["id"]) <= 32
        self.events.append(("item", item))
        return item["id"]

    async def respond(self, *, allow_tools, on_delta):
        output = next(self.replies)
        self.events.append(("response", allow_tools))
        for item in output:
            for part in item.get("content", []):
                await on_delta(part["text"])
        self.response_count += 1
        return {
            "id": f"rsp_{self.response_count}", "status": "completed",
            "output": output, "usage": next(self.usage, None),
        }

    async def delete_item(self, item_id):
        self.events.append(("delete", item_id))

    async def add_tool_output(self, call_id, result, item_id):
        assert len(item_id) <= 32
        self.events.append(("tool_output", call_id, result))

    async def interrupt(self):
        self.events.append(("interrupt",))
        return {}, self.interrupted_response


class FakePhone:
    def __init__(self):
        self.events = []
        self.auto_ack = True
        self.tool_status = "opened"
        self.voice = None

    async def send_json(self, event):
        self.events.append(event)
        if event["type"] == "tool.call":
            self.voice.receive_tool_result({"id": "stale", "status": "completed"})
            self.voice.receive_tool_result({"id": event["id"], "status": self.tool_status})
            self.voice.receive_tool_result({"id": event["id"], "status": "completed"})

    async def send_bytes(self, packet):
        rid, offset = AUDIO_HEADER.unpack_from(packet)
        if self.auto_ack:
            self.voice.receive_playback_receipt(
                {"rid": str(rid), "samples": offset + (len(packet) - AUDIO_HEADER.size) // 2}
            )


def voice_fixture(replies, synthesize=None, *, transcript="Recognized request"):
    registry = UtteranceRegistry()
    saved, spoken = [], []
    realtime = FakeRealtime(replies)
    phone = FakePhone()

    async def push(session, utterance, chunk, final, pcm):
        assert (chunk, final, pcm) == (0, True, b"test pcm")
        await registry.update_chunk(session, utterance, chunk, transcript)
        await registry.mark_done_if_final(session, utterance, chunk, final)

    async def save(turn):
        saved.append((turn.status, turn.heard(), turn.route))

    async def synthesize_phrase(text, play):
        spoken.append(text)
        await play(bytes(1920))

    state = SimpleNamespace(asr_client=SimpleNamespace(push_chunk=push), asr_registry=registry,
                            asr_timeout=2)
    pocket = SimpleNamespace(synthesize=synthesize or synthesize_phrase)
    phone.voice = VoiceSession(phone, realtime, pocket, None, state, uuid4(), {}, save, None)
    phone.voice.turn = Turn(1, speech_ended=monotonic())
    phone.voice.turn_number = 1
    return phone, realtime, saved, spoken


def process_test_turn(voice, turn):
    voice.queue_transcription(turn, b"test pcm")
    return voice.process(turn)


def test_listening_requires_one_speech_window_after_playback_receipt():
    async def run():
        phone, _, _, _ = voice_fixture([])
        voice = phone.voice
        voice.endpoint = SpeechEndpoint(SimpleNamespace(probability=lambda pcm: 0.95))
        voice.turn.audio_started = True
        voice.turn.sent = 960
        frame = bytes(640)

        await voice.receive_audio(frame)
        await voice.receive_audio(frame)
        assert phone.events == []
        voice.receive_playback_receipt({"rid": str(voice.turn.number), "samples": 960})
        await voice.receive_audio(frame)
        await voice.receive_audio(frame)
        assert phone.events == [{"type": "user.speech.started", "turn": 2}]

    asyncio.run(run())


@pytest.mark.parametrize("outcome", ["too_short", "empty", "asr_timeout", "speech"])
def test_pause_barge_in_resumes_only_when_no_speech_is_confirmed(outcome):
    async def run():
        synthesize_more = asyncio.Event()
        provider_finished = asyncio.Event()

        async def synthesize(text, play):
            await play(bytes(1920))
            if text == "Original reply.":
                await synthesize_more.wait()
                await play(bytes(1920))
                provider_finished.set()

        phone, realtime, saved, _ = voice_fixture([
            [message("a1", "Original reply.")],
            [message("a2", "New reply.")],
        ], synthesize)
        voice = phone.voice
        voice.pause_barge_in = True
        reply = voice.turn
        audio = b"" if outcome == "too_short" else b"test pcm"
        events = iter([[("started", b"")], [("ended", audio)]])
        voice.endpoint = SimpleNamespace(feed=lambda pcm, **kwargs: next(events))
        end_of_probe = asyncio.Event()

        async def transcribe(turn, pcm):
            if turn is reply:
                return "First question"
            await end_of_probe.wait()
            if outcome == "asr_timeout":
                raise TimeoutError
            return "Real interruption" if outcome == "speech" else ""

        voice.transcribe = transcribe
        phone.auto_ack = False
        played = asyncio.Event()
        send_bytes = phone.send_bytes

        async def observe_audio(packet):
            await send_bytes(packet)
            played.set()

        phone.send_bytes = observe_audio
        reply.task = asyncio.create_task(process_test_turn(voice, reply))
        await played.wait()
        await voice.receive_audio(bytes(640))
        candidate = voice.tentative
        assert candidate.number == 2
        assert voice.turn is reply
        assert reply.playback_paused
        assert phone.events[-2]["type"] == "audio.pause"
        synthesize_more.set()
        await provider_finished.wait()
        assert reply.sent == 960
        phone.auto_ack = True
        await voice.receive_audio(bytes(640))

        if outcome == "speech":
            end_of_probe.set()
            await candidate.task
            await asyncio.gather(reply.task, return_exceptions=True)
            kinds = [event["type"] for event in phone.events]
            assert [kind for kind in kinds if kind.startswith("audio.")] == [
                "audio.start", "audio.pause", "audio.cancel", "audio.start", "audio.done",
            ]
            assert voice.turn is candidate
            assert reply.sent == 960
            assert saved == [
                ("interrupted", "", "realtime_reply"), ("completed", "New reply.", "realtime_reply"),
            ]
        else:
            if candidate.task:
                voice.receive_playback_receipt({"rid": "1", "samples": reply.sent})
                await asyncio.sleep(0)
                assert not reply.task.done()
                end_of_probe.set()
                await candidate.task
            voice.receive_playback_receipt({"rid": "1", "samples": reply.sent})
            await reply.task
            audio_events = [event for event in phone.events if event["type"].startswith("audio.")]
            assert [event["type"] for event in audio_events] == [
                "audio.start", "audio.pause", "audio.resume", "audio.done",
            ]
            assert {event["rid"] for event in audio_events} == {"1"}
            assert voice.turn is reply
            assert reply.sent == 1920
            assert saved == [("completed", "Original reply.", "realtime_reply")]
            assert ("user", "Real interruption") not in realtime.events

        assert voice.tentative is None

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize(("playback_pending", "followup_audio"), [
    (False, b"second question"),
    (True, b"second question"),
    (True, b""),
])
def test_new_speech_keeps_earlier_transcription(playback_pending, followup_audio):
    async def run():
        phone, realtime, saved, _ = voice_fixture([[message("a1", "I heard you.")]])
        voice = phone.voice
        voice.pause_barge_in = True
        voice.dashboard_test = True
        reply = voice.turn
        if playback_pending:
            reply.audio_started = True
            reply.sent = 960
            reply.task = asyncio.create_task(asyncio.Event().wait())

        events = iter([
            [("started", b"")], [("ended", b"first question")],
            [("started", b"")], [("ended", followup_audio)],
        ])
        voice.endpoint = SimpleNamespace(feed=lambda frame, **kwargs: next(events))
        queued = asyncio.Queue()

        async def push(session, utterance, chunk, final, pcm):
            await queued.put((session, utterance, chunk, final, pcm))

        async def finish_asr(job, text):
            session, utterance, chunk, final, _ = job
            registry = voice.state.asr_registry
            await registry.update_chunk(session, utterance, chunk, text)
            await registry.mark_done_if_final(session, utterance, chunk, final)

        voice.state.asr_client.push_chunk = push
        frame = bytes(640)
        await voice.receive_audio(frame)
        first = voice.tentative or voice.turn
        await voice.receive_audio(frame)
        first_job = await queued.get()
        assert first_job[-1] == b"first question"

        await voice.receive_audio(frame)
        second = voice.tentative or voice.turn
        await voice.receive_audio(frame)
        await asyncio.gather(first.task, return_exceptions=True)
        assert first.task.cancelled()
        first_text = "Can I wear hard bug while exercising?"
        second_text = "Can I shower with it?"
        expected_raw = first_text
        expected_model = "Can I wear HEARTBUG while exercising?"
        if followup_audio:
            second_job = await queued.get()
            assert second_job[-1] == followup_audio
            await finish_asr(second_job, second_text)
            expected_raw += "\n" + second_text
            expected_model += "\n" + second_text

        await asyncio.sleep(0)
        assert not realtime.events or realtime.events == [("interrupt",)]
        await finish_asr(first_job, first_text)
        await second.task
        if playback_pending:
            await asyncio.gather(reply.task, return_exceptions=True)
            assert any(event["type"] == "audio.cancel" for event in phone.events)

        assert [event for event in realtime.events if event[0] == "user"] == [("user", expected_model)]
        assert {"type": "user.text", "turn": second.number, "text": expected_raw} in phone.events
        assert second.transcript == expected_raw
        assert not voice.pending_transcripts
        assert saved == [("completed", "I heard you.", "realtime_reply")]

    asyncio.run(asyncio.wait_for(run(), 3))


def test_interruption_during_transcript_ack_keeps_context_once():
    async def run():
        phone, realtime, _, _ = voice_fixture([[message("a1", "I heard you.")]])
        voice = phone.voice
        events = iter([
            [("started", b"")], [("ended", b"test pcm")],
            [("started", b"")], [("ended", b"test pcm")],
        ])
        voice.endpoint = SimpleNamespace(feed=lambda frame, **kwargs: next(events))
        submitted = asyncio.Event()
        acknowledge = asyncio.Event()
        add_text = realtime.add_text

        async def push(session, utterance, chunk, final, pcm):
            registry = voice.state.asr_registry
            text = f"Question {utterance}"
            await registry.update_chunk(session, utterance, chunk, text)
            await registry.mark_done_if_final(session, utterance, chunk, final)

        async def wait_for_ack(role, text):
            if role == "user" and text == "Question 2":
                submitted.set()
                await acknowledge.wait()
            await add_text(role, text)

        voice.state.asr_client.push_chunk = push
        realtime.add_text = wait_for_ack
        frame = bytes(640)
        await voice.receive_audio(frame)
        first = voice.turn
        await voice.receive_audio(frame)
        await submitted.wait()

        await voice.receive_audio(frame)
        second = voice.turn
        await voice.receive_audio(frame)
        acknowledge.set()
        await asyncio.gather(first.task, return_exceptions=True)
        await second.task

        assert first.task.cancelled()
        assert [event for event in realtime.events if event[0] == "user"] == [
            ("user", "Question 2"), ("user", "Question 3"),
        ]
        assert realtime.response_count == 1
        assert not voice.pending_transcripts

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("variant", ["hard bug", "heart bog", "heard bug"])
def test_realtime_receives_keyword_corrected_asr_text(variant):
    async def run():
        raw = f"What is {variant}?"
        phone, realtime, _, _ = voice_fixture([[message("a1", "Hello.")]], transcript=raw)
        phone.voice.dashboard_test = True

        await process_test_turn(phone.voice, phone.voice.turn)

        assert realtime.events[0] == ("user", "What is HEARTBUG?")
        assert phone.voice.turn.transcript == raw
        assert {"type": "user.text", "turn": 1, "text": raw} in phone.events

    asyncio.run(run())


def test_app_prompt_enters_live_context_before_the_users_answer():
    async def run():
        prompt = "Could you check if the stickers or leads are sitting properly?"
        phone, realtime, _, _ = voice_fixture([
            [message("a1", "Thanks for checking. I’ll wait for the app to detect the leads.")],
        ], transcript="I think it is.")
        local_history = []
        packets = iter([
            {"type": "websocket.receive", "text": json.dumps({"type": "history.local", "text": f" {prompt} "})},
            {"type": "websocket.disconnect"},
        ])

        async def receive():
            return next(packets)

        async def save_local(text):
            local_history.append(text)

        phone.receive = receive
        phone.voice.save_local = save_local
        await phone.voice.receive()

        assert local_history == [prompt]
        assert realtime.events == [("assistant", prompt)]
        assert phone.events == []
        assert realtime.response_count == 0

        await process_test_turn(phone.voice, phone.voice.turn)
        assert realtime.events[:3] == [
            ("assistant", prompt), ("user", "I think it is."), ("response", True),
        ]

    asyncio.run(run())


@pytest.mark.parametrize(("tool", "status", "ends_session"), [
    ("manual_recording", "opened", False),
    ("show_heart", "opened", False),
    ("contact_clinic", "opened", True),
    ("contact_clinic", "unavailable", False),
    ("emergency", "opened", True),
    ("emergency", "unavailable", True),
])
def test_app_owned_tool_dispatches_without_speaking(tool, status, ends_session):
    async def run():
        phone, realtime, saved, spoken = voice_fixture([
            [message("a1", "I’ll open that for you."), call("t1", tool)],
        ])
        phone.tool_status = status
        await process_test_turn(phone.voice, phone.voice.turn)
        assert ("delete", "a1") in realtime.events
        assert ("tool_output", "call_t1", {"status": status}) in realtime.events
        assert phone.events[0]["name"] == tool
        expected_events = ["tool.call", "session.ended"] if ends_session else ["tool.call"]
        assert [event["type"] for event in phone.events] == expected_events
        assert phone.voice.finished.is_set() == ends_session
        assert realtime.response_count == 1
        assert spoken == []
        assert saved == [("completed", "", f"realtime_tool_{tool}")]

    asyncio.run(run())


@pytest.mark.parametrize(("style", "closing_line", "dashboard", "tool_status"), [
    ("direct", "Sure.", False, "completed"),
    ("farewell", "No worries, I’m here if you need me.", True, "completed"),
    ("direct", "Sure.", False, "failed"),
])
def test_stop_plays_server_reply_before_dispatch(style, closing_line, dashboard, tool_status):
    async def run():
        phone, realtime, saved, spoken = voice_fixture([
            [message("a1", "An unapproved goodbye draft."), call("t1", "stop", style=style)],
        ])
        phone.auto_ack = False
        phone.tool_status = tool_status
        phone.voice.dashboard_test = dashboard
        sent = asyncio.Event()

        async def mark_pcm_sent(packet):
            sent.set()

        phone.send_bytes = mark_pcm_sent
        turn = phone.voice.turn
        turn.task = asyncio.create_task(process_test_turn(phone.voice, turn))
        await sent.wait()
        assert not any(event["type"] == "tool.call" for event in phone.events)
        assert spoken == [closing_line]
        phone.voice.receive_playback_receipt({"rid": str(turn.number), "samples": turn.sent})
        await turn.task

        kinds = [event["type"] for event in phone.events]
        expected = ["user.text", "audio.start", "reply.text", "audio.end"] if dashboard else ["audio.start"]
        expected += ["audio.done", "tool.call"]
        ends_session = tool_status == "completed"
        if ends_session:
            expected.append("session.ended")
        assert kinds == expected
        tool = next(event for event in phone.events if event["type"] == "tool.call")
        assert (tool["name"], tool["arguments"]) == ("stop", {})
        assert phone.voice.finished.is_set() == ends_session
        assert ("delete", "a1") in realtime.events
        assert ("tool_output", "call_t1", {"status": tool_status}) in realtime.events
        reply = next(event[1] for event in realtime.events if event[0] == "item")
        assert reply["content"] == [{"type": "output_text", "text": closing_line}]
        assert realtime.response_count == 1
        assert saved == [("completed", closing_line, "stop" if ends_session else "realtime_tool_stop")]

    asyncio.run(asyncio.wait_for(run(), 3))


def test_stop_interrupted_before_playback_does_not_stop_the_mic():
    async def run():
        sent = asyncio.Event()
        phone, realtime, saved, _ = voice_fixture([[call("t1", "stop", style="direct")]])

        async def mark_pcm_sent(packet):
            sent.set()

        phone.send_bytes = mark_pcm_sent
        turn = phone.voice.turn
        turn.task = asyncio.create_task(process_test_turn(phone.voice, turn))
        await sent.wait()
        await phone.voice.interrupt(turn)
        await asyncio.gather(turn.task, return_exceptions=True)

        assert [event["type"] for event in phone.events] == ["audio.start", "audio.cancel"]
        assert not phone.voice.finished.is_set()
        assert ("delete", "t1") in realtime.events
        assert saved == [("interrupted", "", "realtime_tool_stop")]

    asyncio.run(asyncio.wait_for(run(), 3))


def test_stop_still_dispatches_when_closing_audio_fails():
    async def run():
        async def broken_tts(text, play):
            raise httpx.ReadTimeout("TTS did not respond")

        phone, realtime, saved, _ = voice_fixture([[call("t1", "stop", style="direct")]], broken_tts)
        phone.tool_status = "completed"
        await process_test_turn(phone.voice, phone.voice.turn)

        assert [event["type"] for event in phone.events] == ["tool.call", "session.ended"]
        assert ("tool_output", "call_t1", {"status": "completed"}) in realtime.events
        assert saved == [("completed", "", "stop")]

    asyncio.run(run())


def test_patient_care_fixed_reply_with_separate_route():
    async def run():
        phone, _, saved, spoken = voice_fixture([
            [call("t1", "request_patient_care")],
            [message("a1", "Someone will call you.")],
        ])
        await process_test_turn(phone.voice, phone.voice.turn)
        assert spoken == ["This is best handled by HeartBug Patient Care."]
        assert [event["type"] for event in phone.events] == ["audio.start", "audio.done"]
        assert saved[0][2] == "patient_care_escalation"

    asyncio.run(run())


def test_interrupt_flushes_audio_and_recreates_only_heard_phrase(caplog):
    caplog.set_level(logging.INFO, logger=VoiceSession.__module__)

    async def run():
        second = asyncio.Event()

        async def synthesize(text, play):
            await play(bytes(1920))
            if text == "Second phrase.":
                second.set()
                await asyncio.Event().wait()

        phone, realtime, saved, _ = voice_fixture([
            [message("a1", "First phrase. Second phrase.")],
        ], synthesize)
        turn = phone.voice.turn
        turn.task = asyncio.create_task(process_test_turn(phone.voice, turn))
        await second.wait()
        await phone.voice.interrupt(turn)
        await asyncio.gather(turn.task, return_exceptions=True)
        assert [event["type"] for event in phone.events] == ["audio.start", "audio.cancel"]
        assert ("delete", "a1") in realtime.events
        assert ("assistant", "First phrase.") in realtime.events
        assert saved == [("interrupted", "First phrase.", "realtime_reply")]

    asyncio.run(asyncio.wait_for(run(), 3))
    tts_logs = [message for message in caplog.messages if message.startswith("TTS request ")]
    assert len(tts_logs) == 2
    for index, status in enumerate(("completed", "cancelled"), start=1):
        entry = tts_logs[index - 1]
        assert f"phrase={index} provider='Pocket TTS' status={status}" in entry
        assert "playback_wait_ms=" in entry
        assert "first_pcm_ms=None" not in entry
    assert all("First phrase." not in entry and "Second phrase." not in entry for entry in tts_logs)


def test_auth_refresh_binds_verified_patient(monkeypatch):
    from app.services import auth_service

    real_client = httpx.AsyncClient
    calls = []

    def handler(request):
        calls.append((request.url.path, request.headers["Authorization"]))
        if request.url.path.endswith("/refresh-token"):
            return httpx.Response(200, json={"data": {"payload": {"accessToken": "refreshed"}}})
        return httpx.Response(200, json={"success": True, "data": {"payload": {
            "id": "p1", "preferredName": "Demo", "latestEngagement": {"endDate": "2026-12-25T00:00:00"},
        }}})

    def mock_client(**options):
        return real_client(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr(auth_service.httpx, "AsyncClient", mock_client)

    async def run():
        auth = auth_service.AuthService("https://example.test/api/v1/auth/refresh-token")
        auth.patient_details_url = "https://example.test/api/v1/patients/details"
        assert await auth.authorized_patient_context("app-token", "p2") is None
        assert await auth.authorized_patient_context("app-token", "p1") == {
            "preferred_name": "Demo", "monitoring_end_date": "2026-12-25",
        }
        assert calls[-2:] == [("/api/v1/auth/refresh-token", "Bearer app-token"),
                              ("/api/v1/patients/details/p1", "Bearer refreshed")]

    asyncio.run(run())


def test_kb_lookup_returns_approved_distinct_snippets_only():
    async def run():
        phone, realtime, saved, spoken = voice_fixture([
            [call("t1", "lookup_heartbug_kb", query="What is HeartBug?")],
            [message("a1", "HeartBug is a wearable ECG monitor.")],
        ])
        queries = []

        def search(query, k):
            queries.append(query)
            approved = {"id": "faq1", "question": "What is HeartBug?",
                        "short_answer": "HeartBug is a wearable ECG monitor."}
            irrelevant = {"id": "faq2", "question": "Something else", "short_answer": "Other text."}
            return [(approved, 0.74), (approved, 0.72), (irrelevant, 0.35)]

        phone.voice.state.voice_kb = SimpleNamespace(search=search)
        await process_test_turn(phone.voice, phone.voice.turn)
        assert queries == ["What is HeartBug?"]
        result = next(event[2] for event in realtime.events if event[0] == "tool_output")
        assert [match["id"] for match in result["matches"]] == ["faq1"]
        assert spoken == ["HeartBug is a wearable ECG monitor."]
        assert not any(event["type"] == "tool.call" for event in phone.events)

    asyncio.run(run())


def test_tts_failure_after_dispatch_does_not_replay_mobile_action(caplog):
    caplog.set_level(logging.INFO, logger=VoiceSession.__module__)

    async def run():
        async def broken_pocket(text, play):
            raise httpx.ReadTimeout("broken Pocket worker")

        phone, realtime, saved, _ = voice_fixture([
            [call("t1", "reconnect_reminder", minutes=10)],
            [message("a1", "I’ll remind you in ten minutes.")],
        ], broken_pocket)
        phone.tool_status = "completed"
        await process_test_turn(phone.voice, phone.voice.turn)
        assert [event["name"] for event in phone.events if event["type"] == "tool.call"] == ["reconnect_reminder"]
        assert ("tool_output", "call_t1", {"status": "completed"}) in realtime.events
        assert phone.voice.failed
        assert saved == [("failed", "", "realtime_tool_reconnect_reminder")]

    asyncio.run(run())
    tts_logs = [message for message in caplog.messages if message.startswith("TTS request ")]
    assert len(tts_logs) == 1
    assert "status=failed" in tts_logs[0]
    assert "first_pcm_ms=None" in tts_logs[0]


def test_realtime_setup_error_preserves_code_only():
    async def run():
        socket = ProviderSocket()
        realtime = RealtimeSession(socket)
        await socket.event("error", error={"code": "invalid_api_key", "message": "sensitive fixture"})
        with pytest.raises(RealtimeError) as error:
            await realtime.configure("gpt-realtime-2.1-mini")
        assert error.value.code == "invalid_api_key"
        assert "sensitive fixture" not in str(error.value)

    asyncio.run(run())


def test_conversation_item_error_reaches_caller_without_provider_message():
    async def run():
        socket = ProviderSocket()
        realtime = RealtimeSession(socket)
        realtime.reader = asyncio.create_task(realtime.read_events())
        add_text = asyncio.create_task(realtime.add_text("user", "Hello"))
        try:
            await socket.request("conversation.item.create")
            await socket.event("error", error={
                "code": "string_above_max_length", "message": "sensitive fixture",
            })
            with pytest.raises(RealtimeError) as error:
                await add_text
            assert error.value.code == "string_above_max_length"
            assert "sensitive fixture" not in str(error.value)
        finally:
            add_text.cancel()
            realtime.reader.cancel()
            await asyncio.gather(add_text, realtime.reader, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), 3))


def test_dashboard_reports_usage_per_tool_call_and_reply():
    async def run():
        phone, realtime, _, _ = voice_fixture([
            [call("t1", "reconnect_reminder", minutes=10)],
            [message("a2", "I’ll remind you in ten minutes.")],
        ])
        phone.tool_status = "completed"
        phone.voice.dashboard_test = True
        realtime.usage = iter([
            {"input_tokens": 100, "output_tokens": 15},
            {
                "input_tokens": 130, "output_tokens": 20, "total_tokens": 150,
                "input_token_details": {"cached_tokens": 100},
                "output_token_details": {"reasoning_tokens": 7},
            },
        ])
        await process_test_turn(phone.voice, phone.voice.turn)

        events = [event for event in phone.events if event["type"] == "response.usage"]
        assert [(event["response_id"], event["phase"]) for event in events] == [
            ("rsp_1", "realtime_tool_call"), ("rsp_2", "realtime_reply"),
        ]
        assert events[0]["cached_prompt_tokens"] == 0
        assert events[1]["prompt_tokens"] == 130
        assert events[1]["cached_prompt_tokens"] == 100
        assert events[1]["uncached_prompt_tokens"] == 30
        assert events[1]["completion_tokens"] == 20
        assert events[1]["total_tokens"] == 150
        assert events[1]["reasoning_tokens"] == 7
        assert sum(entry["total_tokens"] for entry in phone.voice.turn.usage) == 265

    asyncio.run(run())


def test_usage_is_kept_for_interrupted_generation():
    async def run():
        phone, realtime, _, _ = voice_fixture([])
        realtime.interrupted_response = {
            "id": "interrupted", "status": "cancelled", "output": [],
            "usage": {"input_tokens": 80, "output_tokens": 3},
        }
        await phone.voice.reconcile_interruption(phone.voice.turn)
        assert [(entry["total_tokens"], entry["status"]) for entry in phone.voice.turn.usage] == [
            (83, "cancelled"),
        ]

    asyncio.run(run())


def test_patient_context_tool_looks_up_missing_and_requested_fresh_fields():
    async def run():
        phone, _, _, _ = voice_fixture([])
        session = phone.voice
        session.context = {"preferred_name": "Alex"}
        lookup_calls = []

        async def lookup():
            lookup_calls.append(True)
            return {"preferred_name": "Alexander", "clinic_phone": "+61 2 5550 0100"}

        session.lookup_patient = lookup
        turn = session.turn
        cached, _ = await session.execute_tool(
            turn, call("1", "get_patient_context", field="preferred_name")
        )
        assert cached == {"status": "found", "preferred_name": "Alex"}
        assert not lookup_calls

        session.context["clinic_name"] = "Private clinic name"
        excluded, _ = await session.execute_tool(
            turn, call("excluded", "get_patient_context", field="clinic_name", refresh=True)
        )
        assert excluded == {"status": "invalid_arguments"}
        assert not lookup_calls

        missing, _ = await session.execute_tool(
            turn, call("2", "get_patient_context", field="clinic_phone")
        )
        assert missing == {"status": "found", "clinic_phone": "+61 2 5550 0100"}

        refreshed, _ = await session.execute_tool(
            turn, call("3", "get_patient_context", field="preferred_name", refresh=True)
        )
        assert refreshed == {"status": "found", "preferred_name": "Alexander"}
        assert len(lookup_calls) == 2

    asyncio.run(run())


def test_sticker_flow_switches_models_and_rejects_stale_agreement():
    async def run():
        phone, realtime, saved, _ = voice_fixture([
            [call("order", "sticker_order"), call("other", "device_status")],
            [message("news", "I don’t have access to today’s news.")],
        ], transcript="Yes, please.")
        voice = phone.voice
        sticker_events = []
        decision_started = asyncio.Event()
        release_decision = asyncio.Event()
        questions = []
        send_json = phone.send_json

        async def send(event):
            if event.get("name") == "sticker_order" and event["type"] == "tool.call":
                voice.receive_sticker_order({"type": "sticker_order.started", "flowId": "order-1"})
            if event["type"] == "sticker_order.agreement":
                sticker_events.append(event)
            await send_json(event)

        async def classify(reply, question):
            assert reply == "Yes, please."
            questions.append(question)
            if len(questions) == 1:
                decision_started.set()
                await release_decision.wait()
            return SimpleNamespace(decision="AGREE")

        def confirmation(id, question):
            voice.receive_sticker_order({
                "type": "sticker_order.confirmation", "flowId": "order-1",
                "confirmationId": id, "question": question,
            })

        def start_turn():
            voice.turn = Turn(voice.turn.number + 1, capture_revision=voice.capture_revision)
            return voice.turn

        phone.send_json = send
        voice.classify_agreement = classify
        await process_test_turn(voice, voice.turn)
        assert realtime.response_count == 1
        assert ("tool_output", "call_order", {"status": "opened"}) in realtime.events
        assert ("tool_output", "call_other", {"status": "unavailable"}) in realtime.events

        # Speech while the address picker is open has no confirmation to approve.
        await process_test_turn(voice, start_turn())
        assert questions == []
        assert realtime.response_count == 1

        confirmation("continue-1", "Do you want to continue?")
        pending = asyncio.create_task(process_test_turn(voice, start_turn()))
        await decision_started.wait()
        confirmation("address-2", "Does the delivery address look right?")
        release_decision.set()
        await pending
        assert sticker_events == []

        await process_test_turn(voice, start_turn())
        assert sticker_events == [{
            "type": "sticker_order.agreement", "flowId": "order-1",
            "confirmationId": "address-2", "decision": "AGREE",
        }]
        confirmation("address-2", "Does the delivery address look right?")
        await process_test_turn(voice, start_turn())
        assert len(sticker_events) == 1
        assert realtime.response_count == 1

        voice.receive_sticker_order({"type": "sticker_order.ended", "flowId": "order-1", "outcome": "placed"})
        turn = start_turn()
        async def news_transcript(turn, pcm):
            return "What’s in the news today?"
        voice.transcribe = news_transcript
        await process_test_turn(voice, turn)
        assert realtime.response_count == 2
        assert ("system", "The app reports that the sticker order flow ended with status: placed.") in realtime.events
        assert realtime.events[-2] == ("user", "What’s in the news today?")
        assert not voice.pending_transcripts
        assert any(route == "sticker_order_agreement" for _, _, route in saved)
        assert len([event for event in phone.events if event["type"] == "tool.call"]) == 1

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("outcome", ["cancelled", "timed_out", "failed"])
def test_sticker_flow_exit_discards_in_flight_transcript(outcome):
    async def run():
        phone, realtime, _, _ = voice_fixture([[message("resume", "Good to hear from you.")]])
        voice = phone.voice
        calls = []
        asr_started = asyncio.Event()

        async def classify(reply, question):
            calls.append((reply, question))

        async def transcribe(turn, pcm):
            if turn.number == 2:
                asr_started.set()
                await asyncio.Event().wait()
            return "Hello again."

        voice.classify_agreement = classify
        voice.transcribe = transcribe
        voice.receive_sticker_order({"type": "sticker_order.started", "flowId": "order-1"})
        voice.receive_sticker_order({
            "type": "sticker_order.confirmation", "flowId": "order-1",
            "confirmationId": "address-2", "question": "Does the address look right?",
        })
        turn = Turn(2, capture_revision=voice.capture_revision)
        voice.turn = turn
        pending = asyncio.create_task(process_test_turn(voice, turn))
        await asr_started.wait()
        voice.receive_sticker_order({"type": "sticker_order.ended", "flowId": "order-1", "outcome": outcome})
        await pending
        assert calls == []
        assert realtime.response_count == 0
        voice.turn = Turn(3, capture_revision=voice.capture_revision)
        await process_test_turn(voice, voice.turn)
        assert realtime.events[-2] == ("user", "Hello again.")
        assert not any(event["type"] == "sticker_order.agreement" for event in phone.events)

    asyncio.run(asyncio.wait_for(run(), 3))


def test_sticker_agreement_uses_legacy_chat_completions_with_separate_reply():
    from openai import AsyncOpenAI
    from app.services.llm_service_open_ai import LLMService

    async def run():
        def respond(request):
            assert request.method == "POST"
            assert request.url.path == "/v1/chat/completions"
            body = json.loads(request.content)
            assert body["model"] == "gpt-4.1-mini"
            assert body["response_format"]["json_schema"]["name"] == "agreement_decision"
            instructions, input_data = body["messages"]
            assert instructions["role"] == "system"
            assert "agreement_classification" in instructions["content"]
            assert "Yes, please" not in instructions["content"]
            assert input_data["role"] == "user"
            assert json.loads(input_data["content"]) == {
                "assistant_question": "Does the delivery address look right?",
                "user_reply": "Yes, please",
            }
            return httpx.Response(200, json={
                "id": "completion", "model": "gpt-4.1-mini", "object": "chat.completion", "created": 0,
                "choices": [{"index": 0, "finish_reason": "stop", "message": {
                    "role": "assistant", "content": '{"decision":"AGREE"}',
                }}],
            })

        async with AsyncOpenAI(api_key="test", http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
        )) as client:
            decision = await LLMService(model="gpt-4.1-mini", client=client).classify_agreement(
                "Yes, please", "Does the delivery address look right?",
            )
            assert decision.decision == "AGREE"

    asyncio.run(run())
