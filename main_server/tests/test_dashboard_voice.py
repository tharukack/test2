import base64
from contextlib import asynccontextmanager
import hmac
import json
from time import time
from unittest.mock import AsyncMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.api import websocket_handler as voice
from app.services.dashboard_voice_ticket import PROTOCOL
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
    start_session = AsyncMock(side_effect=AssertionError("Dashboard reached patient history"))
    monkeypatch.setattr(voice.auth, "authorized_patient_context", patient_auth)
    monkeypatch.setattr(voice.logger_db, "start_session", start_session)
    opened = []

    @asynccontextmanager
    async def open_realtime(*args, log_test_content):
        assert log_test_content is True
        opened.append(True)
        yield object()

    async def run(ws, realtime, session_id, context, save_turn, save_local, *, dashboard_test):
        assert dashboard_test is True
        assert context == {"preferred_name": "Alex"}
        await save_turn(object())
        await save_local("Synthetic local transcript.")
        await ws.send_json({"type": "session.ready"})

    monkeypatch.setattr(voice.RealtimeSession, "open", open_realtime)
    monkeypatch.setattr(voice, "run_voice", run)
    client = TestClient(app)

    def connect(candidate, origin=ORIGIN, mode="voice"):
        with client.websocket_connect("/ws", subprotocols=[PROTOCOL], headers={"Origin": origin}) as ws:
            assert ws.accepted_subprotocol == PROTOCOL
            ws.send_json({"type": "session.start", "version": 2, "ticket": candidate,
                          "mode": mode, "patientId": "unrelated"})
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
    start_session.assert_not_awaited()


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
    app.include_router(voice.router)
    monkeypatch.setattr(voice.rate_limit, "enabled", False)
    authorized = AsyncMock(return_value={"preferred_name": "Verified"})
    monkeypatch.setattr(voice.auth, "authorized_patient_context", authorized)
    monkeypatch.setattr(voice.logger_db, "start_session", AsyncMock())
    monkeypatch.setattr(voice.logger_db, "finish_session", AsyncMock())
    realtime = type("Realtime", (), {"add_text": AsyncMock()})()

    @asynccontextmanager
    async def open_realtime(*args):
        yield realtime

    async def run(ws, realtime, session_id, context, save_turn, save_local, *, lookup_patient):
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
    database_calls = []
    for name in (
        "start_session", "finish_session", "save_realtime_turn", "add_messages",
        "get_unsynced_messages", "mark_messages_synced",
    ):
        operation = AsyncMock(side_effect=AssertionError(f"Debug route called {name}"))
        monkeypatch.setattr(voice.logger_db, name, operation)
        database_calls.append(operation)

    real_session = uuid4()
    monkeypatch.setitem(voice.ACTIVE, "p1", real_session)
    realtime = type("Realtime", (), {"add_text": AsyncMock()})()

    @asynccontextmanager
    async def open_realtime(*args):
        yield realtime

    async def run(ws, realtime, session_id, context, save_turn, save_local, *, lookup_patient):
        assert context == {"preferred_name": "Test Patient"}
        assert lookup_patient is None
        await save_turn(object())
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
        for operation in database_calls:
            operation.assert_not_awaited()

        with client.websocket_connect("/ws", headers={"Authorization": "Bearer " + SECRET + "x"}) as ws:
            ws.send_json({"type": "session.start", "version": 2, "mode": "voice", "patientId": "p1"})
            with pytest.raises(WebSocketDisconnect) as rejected:
                ws.receive_json()
            assert rejected.value.code == 4401
        authorize.assert_awaited_once_with(SECRET + "x", "p1")
