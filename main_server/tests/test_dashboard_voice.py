import asyncio
import base64
from contextlib import AsyncExitStack, asynccontextmanager
import hmac
import json
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect
from websockets.protocol import State

from app.api import websocket_handler as voice
from app.services.dashboard_voice_ticket import PROTOCOL
from app.services import realtime_session_cache
from app.services.realtime_session_cache import RealtimeSessionCache
from app.services.voice_session import Turn, VoiceSession


ORIGIN = "https://dashboard.example.test"
SECRET = "a-dummy-signing-key-for-tests-only"


def ticket(origin=ORIGIN, seconds=45):
    data = json.dumps({"origin": origin, "nonce": str(uuid4()), "exp": int(time()) + seconds}).encode()
    payload = base64.urlsafe_b64encode(data).rstrip(b"=")
    signature = hmac.digest(SECRET.encode(), b"bugsy-dashboard-test.v1." + payload, "sha256").hex()
    return payload.decode() + "." + signature


class FakeRedis:
    def __init__(self):
        self.used = set()

    async def set(self, key, value, *, nx, ex):
        assert nx and 0 < ex <= 50
        if key in self.used:
            return False
        self.used.add(key)
        return True


def test_dashboard_test_ticket_is_single_use_and_isolated(monkeypatch):
    app = FastAPI()
    app.include_router(voice.router)
    app.state.app_redis = FakeRedis()
    monkeypatch.setattr(voice.config, "AUTH_TEST_BYPASS_TOKEN", SECRET)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    patient_auth = AsyncMock(side_effect=AssertionError("Dashboard reached patient auth"))
    monkeypatch.setattr(voice.auth, "authorized_patient_context", patient_auth)
    recorder = AsyncMock(spec=voice.logger_db)
    monkeypatch.setattr(voice, "logger_db", recorder)
    opened = []
    turn = Turn(1, transcript="Hello", usage=[{"total_tokens": 12}])

    @asynccontextmanager
    async def open_realtime(*args, log_test_content):
        assert log_test_content is True
        opened.append(True)
        yield object()

    async def run(ws, realtime, session_id, context, save_turn, save_local, *, dashboard_test, pause_barge_in):
        assert dashboard_test is True
        assert pause_barge_in is True
        assert context == {"preferred_name": "Alex"}
        assert session_id in voice.LIVE_RECORDED_SESSIONS
        recorder.start_session.assert_awaited_once_with(session_id, "test:dashboard")
        await save_turn(turn)
        await save_local("Synthetic local transcript.")
        await ws.send_json({"type": "session.ready"})

    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)
    client = TestClient(app)

    def connect(candidate, origin=ORIGIN, mode="voice"):
        with client.websocket_connect("/ws", subprotocols=[PROTOCOL], headers={"Origin": origin}) as ws:
            assert ws.accepted_subprotocol == PROTOCOL
            ws.send_json({"type": "session.start", "version": 2, "ticket": candidate,
                          "mode": mode, "patientId": "unrelated", "pauseBargeIn": True})
            return ws.receive_json()

    signed = ticket()
    assert connect(signed) == {"type": "session.ready"}
    for value, origin, mode in [
        (signed, ORIGIN, "voice"),
        (ticket(), "https://other.example.test", "voice"),
        (ticket(seconds=-1), ORIGIN, "voice"),
        (ticket(), ORIGIN, "sync"),
        (SECRET, ORIGIN, "voice"),
    ]:
        with pytest.raises(WebSocketDisconnect) as rejected:
            connect(value, origin, mode)
        assert rejected.value.code == 4403
    assert len(opened) == 1
    patient_auth.assert_not_awaited()
    session_id, patient_id = recorder.start_session.await_args.args
    assert patient_id == "test:dashboard"
    recorder.start_session.assert_awaited_once()
    recorder.save_realtime_turn.assert_awaited_once_with(session_id, patient_id, turn)
    recorder.add_messages.assert_awaited_once_with([{
        "session_id": session_id, "patient_id": patient_id, "role": "assistant", "text": "Synthetic local transcript.",
    }])
    recorder.finish_session.assert_awaited_once_with(session_id)
    assert session_id not in voice.LIVE_RECORDED_SESSIONS
    recorder.get_unsynced_messages.assert_not_awaited()


def test_only_dashboard_receives_confirmed_interruption_caption():
    import asyncio

    async def run():
        mobile = type("Socket", (), {"send_json": AsyncMock()})()
        turn = Turn(7)
        turn.phrases = [(960, "Fully heard."), (1920, "Queued.")]
        turn.played = 980
        session = VoiceSession(mobile, None, None, None, None, uuid4(), {}, None, None, dashboard_test=True)
        await session.cancel_audio(turn)
        mobile.send_json.assert_awaited_once_with(
            {"type": "audio.cancel", "rid": "7", "turn": 7, "text": "Fully heard."}
        )

    asyncio.run(run())


def test_mobile_seeds_only_selected_patient_fields_before_voice_ready(monkeypatch):
    app = FastAPI()
    app.state.realtime_sessions = RealtimeSessionCache()
    app.include_router(voice.router)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    authorized = AsyncMock(return_value={"preferred_name": "Verified"})
    monkeypatch.setattr(voice.auth, "authorized_patient_context", authorized)
    monkeypatch.setattr(voice.logger_db, "start_session", AsyncMock())
    monkeypatch.setattr(voice.logger_db, "finish_session", AsyncMock())
    realtime = SimpleNamespace(add_text=AsyncMock(), reusable=False)

    @asynccontextmanager
    async def open_realtime(*args):
        yield realtime

    async def run(
        ws, realtime, session_id, context, save_turn, save_local, *, lookup_patient, pause_barge_in, demo_resume_token,
    ):
        assert pause_barge_in is False
        assert demo_resume_token is None
        assert realtime.add_text.await_count == 1
        assert context["preferred_name"] == "Alex"
        assert context["clinic_phone"] == "+61 2 5550 0100"
        assert context["monitoring_end_date"] == "2026-12-30"
        assert await lookup_patient() == {"preferred_name": "Verified"}
        await ws.send_json({"type": "session.ready"})

    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)
    with TestClient(app).websocket_connect("/ws", headers={"Authorization": "Bearer fixture"}) as ws:
        ws.send_json({"type": "session.start", "version": 2, "mode": "voice",
                      "patientId": "p1", "patientInfo": True})
        request = ws.receive_json()
        assert request["type"] == "request_patient_info"
        authorized.assert_awaited_once_with("fixture", "p1")
        assert not realtime.add_text.await_count

        packet = {
            "type": "process_patient_info", "requestId": request["requestId"],
            "patientId": "p1", "deviceId": "device-test",
            "data": {
                "firstName": "Alex", "lastName": "Example", "preferredName": "Alex",
                "dob": "1990-01-01", "enrollmentEndDate": "2026-12-30",
                "referringDoctorName": "Dr Example", "referringDoctorClinicName": "Example clinic",
                "referringDoctorClinicMobile": "+61 2 5550 0100",
                "mobileOs": "iOS", "appVersion": "3.0", "mobileOsVersion": "18",
                "additionalField": {"value": None},
            },
        }
        ws.send_json(packet)
        assert ws.receive_json() == {"type": "session.ready"}

    role, content = realtime.add_text.await_args.args
    assert role == "user"
    prefix, payload = content.split("\n", 1)
    assert prefix == "APP_PATIENT_CONTEXT"
    assert json.loads(payload) == {
        "firstName": "Alex",
        "lastName": "Example",
        "preferredName": "Alex",
        "dob": "1990-01-01",
        "enrollmentEndDate": "2026-12-30",
        "referringDoctorName": "Dr Example",
        "referringDoctorClinicMobile": "+61 2 5550 0100",
    }


def test_debug_bearer_opens_voice_without_heartbug_auth_or_patient_history(monkeypatch):
    app = FastAPI()
    app.include_router(voice.router)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    monkeypatch.setattr(voice.auth, "bypass_token", SECRET.encode())
    authorize = AsyncMock(return_value=None)
    monkeypatch.setattr(voice.auth, "authorized_patient_context", authorize)
    recorder = AsyncMock(spec=voice.logger_db)
    monkeypatch.setattr(voice, "logger_db", recorder)
    turn = Turn(1, transcript="Hello", usage=[{"total_tokens": 12}])

    real_session = uuid4()
    monkeypatch.setitem(voice.ACTIVE, "p1", real_session)
    realtime = type("Realtime", (), {"add_text": AsyncMock()})()

    @asynccontextmanager
    async def open_realtime(*args):
        yield realtime

    async def run(
        ws, realtime, session_id, context, save_turn, save_local, *, lookup_patient, pause_barge_in, demo_resume_token,
    ):
        assert pause_barge_in is False
        assert demo_resume_token is None
        assert context == {"preferred_name": "Test Patient"}
        assert lookup_patient is None
        assert session_id in voice.LIVE_RECORDED_SESSIONS
        recorder.start_session.assert_awaited_once_with(session_id, "test:debug-bearer")
        await save_turn(turn)
        await save_local("Synthetic test reply.")
        await ws.send_json({"type": "session.ready"})

    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer " + SECRET}
        with client.websocket_connect("/ws", headers=headers) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "voice",
                          "patientId": "p1", "patientInfo": True})
            request = ws.receive_json()
            assert request["type"] == "request_patient_info"
            ws.send_json({"type": "process_patient_info", "requestId": request["requestId"],
                          "data": {"preferredName": "Test Patient"}})
            assert ws.receive_json() == {"type": "session.ready"}
        assert voice.ACTIVE["p1"] == real_session
        packet = realtime.add_text.await_args.args[1]
        assert json.loads(packet.split("\n", 1)[1]) == {"preferredName": "Test Patient"}

        with client.websocket_connect("/ws", headers=headers) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "sync", "patientId": "p1"})
            assert ws.receive_json() == {"type": "history.messages", "messages": []}
            ws.send_json({"type": "history.received", "ids": [str(uuid4())]})

        authorize.assert_not_awaited()
        recorder.get_unsynced_messages.assert_not_awaited()
        recorder.mark_messages_synced.assert_not_awaited()
        session_id, patient_id = recorder.start_session.await_args.args
        assert patient_id == "test:debug-bearer"
        assert session_id != real_session
        recorder.start_session.assert_awaited_once()
        recorder.save_realtime_turn.assert_awaited_once_with(session_id, patient_id, turn)
        recorder.add_messages.assert_awaited_once_with([{
            "session_id": session_id, "patient_id": patient_id, "role": "assistant", "text": "Synthetic test reply.",
        }])
        recorder.finish_session.assert_awaited_once_with(session_id)
        assert session_id not in voice.LIVE_RECORDED_SESSIONS

        with client.websocket_connect("/ws", headers={"Authorization": "Bearer " + SECRET + "x"}) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "voice", "patientId": "p1"})
            with pytest.raises(WebSocketDisconnect) as rejected:
                ws.receive_json()
            assert rejected.value.code == 4401
        authorize.assert_awaited_once_with(SECRET + "x", "p1")



def test_mobile_peer_disconnect_during_final_close(monkeypatch):
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    monkeypatch.setattr(voice.auth, "is_test_bypass_token", lambda _: False)
    monkeypatch.setattr(voice.auth, "authorized_patient_context", AsyncMock(return_value={}))
    recorder = AsyncMock(spec=voice.logger_db)
    monkeypatch.setattr(voice, "logger_db", recorder)

    @asynccontextmanager
    async def open_realtime(*args):
        yield SimpleNamespace(reusable=False)

    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", AsyncMock())
    ws = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(realtime_sessions=RealtimeSessionCache())),
        headers={"authorization": "Bearer fixture"},
        client=None,
        scope={},
        accept=AsyncMock(),
        receive_text=AsyncMock(return_value=json.dumps({
            "type": "session.start", "version": 2, "mode": "voice", "patientId": "p1",
        })),
        close=AsyncMock(side_effect=WebSocketDisconnect(code=1006)),
    )

    asyncio.run(voice.websocket_endpoint(ws))

    ws.close.assert_awaited_once_with()
    session_id, patient_id = recorder.start_session.await_args.args
    assert patient_id == "p1"
    recorder.finish_session.assert_awaited_once_with(session_id)
    assert patient_id not in voice.ACTIVE
    assert session_id not in voice.LIVE_RECORDED_SESSIONS


def test_authenticated_mobile_reuses_only_its_healthy_realtime_session(monkeypatch):
    now = 1000
    monkeypatch.setattr(realtime_session_cache, "monotonic", lambda: now)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    monkeypatch.setattr(voice.auth, "is_test_bypass_token", lambda _: False)
    authorized = AsyncMock(side_effect=lambda token, patient: (
        {"preferred_name": "Verified"} if token.startswith(patient + "-") else None
    ))
    monkeypatch.setattr(voice.auth, "authorized_patient_context", authorized)
    recorder = AsyncMock(spec=voice.logger_db)
    monkeypatch.setattr(voice, "logger_db", recorder)
    opened, closed, connections = [], [], []

    @asynccontextmanager
    async def lifespan(app):
        app.state.realtime_sessions = RealtimeSessionCache()
        try:
            yield
        finally:
            await app.state.realtime_sessions.aclose()

    @asynccontextmanager
    async def open_realtime(*args):
        disconnected = asyncio.Event()
        reader = asyncio.create_task(disconnected.wait())
        realtime = voice.RealtimeSession(SimpleNamespace(state=State.OPEN))
        realtime.reader = reader
        realtime.add_text = AsyncMock()
        realtime.disconnect = disconnected.set
        opened.append(realtime)
        try:
            yield realtime
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            closed.append(realtime)

    async def run(ws, realtime, session_id, context, save_turn, save_local, **kwargs):
        connections.append((realtime, session_id, context))
        await ws.send_json({"type": "session.ready"})
        await ws.receive()

    app = FastAPI(lifespan=lifespan)
    app.include_router(voice.router)
    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)

    def connect(client, patient, token, *, fresh, send_end=True):
        with client.websocket_connect("/ws", headers={"Authorization": f"Bearer {token}"}) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "voice",
                          "patientId": patient, "patientInfo": True})
            event = ws.receive_json()
            if fresh:
                assert event["type"] == "request_patient_info"
                ws.send_json({"type": "process_patient_info", "requestId": event["requestId"],
                              "data": {"preferredName": patient}})
                event = ws.receive_json()
            assert event == {"type": "session.ready"}
            if send_end:
                ws.send_json({"type": "session.end"})
                with pytest.raises(WebSocketDisconnect) as disconnected:
                    ws.receive_json()
                assert disconnected.value.code == 1000

    async def disconnect_provider(realtime):
        realtime.disconnect()
        await realtime.reader

    with TestClient(app) as client:
        connect(client, "p1", "p1-first", fresh=True, send_end=False)
        now += 599
        with pytest.raises(WebSocketDisconnect) as denied:
            connect(client, "p1", "p2-other", fresh=False)
        assert denied.value.code == 4401
        connect(client, "p2", "p2-other", fresh=True)
        connect(client, "p1", "p1-refreshed", fresh=False)
        assert [entry[0] for entry in connections] == [opened[0], opened[1], opened[0]]
        assert len({entry[1] for entry in connections}) == 3
        assert connections[2][2] == {"preferred_name": "p1"}
        opened[0].add_text.assert_awaited_once()

        now += 600
        connect(client, "p1", "p1-expired", fresh=True)
        assert connections[-1][0] is opened[2]
        assert opened[0] in closed

        client.portal.call(disconnect_provider, opened[2])
        connect(client, "p1", "p1-reset", fresh=True)
        assert connections[-1][0] is opened[3]
        assert opened[2] in closed

    assert len(closed) == len(opened) == 4
    assert authorized.await_count == 6


def test_demo_voice_resume_is_bound_to_phone_token_and_patient(monkeypatch):
    now = 1000
    monkeypatch.setattr(realtime_session_cache, "monotonic", lambda: now)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    monkeypatch.setattr(voice.auth, "bypass_token", SECRET.encode())
    authorize = AsyncMock(return_value=None)
    monkeypatch.setattr(voice.auth, "authorized_patient_context", authorize)
    monkeypatch.setattr(voice, "logger_db", AsyncMock(spec=voice.logger_db))
    opened, connections = [], []

    @asynccontextmanager
    async def lifespan(app):
        app.state.realtime_sessions = RealtimeSessionCache()
        try:
            yield
        finally:
            await app.state.realtime_sessions.aclose()

    @asynccontextmanager
    async def open_realtime(*args):
        realtime = voice.RealtimeSession(SimpleNamespace(state=State.OPEN))
        realtime.reader = asyncio.create_task(asyncio.Event().wait())
        realtime.add_text = AsyncMock()
        opened.append(realtime)
        try:
            yield realtime
        finally:
            realtime.reader.cancel()
            await asyncio.gather(realtime.reader, return_exceptions=True)

    async def run(ws, realtime, session_id, context, save_turn, save_local, *, lookup_patient,
                  pause_barge_in, demo_resume_token):
        assert lookup_patient is None
        connections.append((realtime, context))
        await VoiceSession(
            ws, realtime, None, None, None, session_id, context, save_turn, save_local,
            demo_resume_token=demo_resume_token,
        ).run()

    app = FastAPI(lifespan=lifespan)
    app.include_router(voice.router)
    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)

    def connect(client, patient, resume_token, *, fresh, name=None):
        with client.websocket_connect("/ws", headers={"Authorization": f"Bearer {SECRET}"}) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "voice", "patientId": patient,
                          "patientInfo": True, "demoResumeToken": resume_token})
            event = ws.receive_json()
            if fresh:
                assert event["type"] == "request_patient_info"
                ws.send_json({"type": "process_patient_info", "requestId": event["requestId"],
                              "data": {"preferredName": name}})
                event = ws.receive_json()
            assert event["type"] == "session.ready"
            replacement = event["demoResumeToken"]
            assert len(replacement) == 43 and replacement != resume_token
            ws.send_json({"type": "session.end"})
            assert ws.receive_json() == {"type": "session.ended"}
            with pytest.raises(WebSocketDisconnect) as ended:
                ws.receive_json()
            assert ended.value.code == 1000
            return replacement

    with TestClient(app) as client:
        first = connect(client, "demo", None, fresh=True, name="Phone One")
        second = connect(client, "demo", None, fresh=True, name="Phone Two")
        assert first != second
        assert connections == [
            (opened[0], {"preferred_name": "Phone One"}),
            (opened[1], {"preferred_name": "Phone Two"}),
        ]

        connect(client, "different-demo", first, fresh=True, name="Other Patient")
        now += 599
        first_rotated = connect(client, "demo", first, fresh=False)
        assert connections[-1] == (opened[0], {"preferred_name": "Phone One"})
        opened[0].add_text.assert_awaited_once()

        connect(client, "demo", first, fresh=True, name="New Conversation")
        assert connections[-1][0] is not opened[0]
        connect(client, "demo", second, fresh=False)
        assert connections[-1] == (opened[1], {"preferred_name": "Phone Two"})

        now += 600
        connect(client, "demo", first_rotated, fresh=True, name="Expired Conversation")
        assert connections[-1][0] is not opened[0]
        authorize.assert_not_awaited()


def test_idle_realtime_closes_without_a_mobile_reconnect():
    async def run():
        closed = asyncio.Event()
        cache = RealtimeSessionCache(idle_seconds=0)
        reader = asyncio.create_task(asyncio.Event().wait())
        resources = AsyncExitStack()

        async def close_provider():
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            closed.set()

        resources.push_async_callback(close_provider)
        cache.keep("p1", SimpleNamespace(reader=reader), resources, {})
        try:
            await asyncio.wait_for(closed.wait(), 1)
            assert await cache.take("p1") is None
        finally:
            await cache.aclose()

    asyncio.run(run())
