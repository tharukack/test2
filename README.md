# FastAPI WebSocket Server (MVP)

## Setup

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

## WebSocket Endpoint
Connect your client to:
```
ws://localhost:8080/ws
```

Send JSON messages like:
```json
{ "device_id": "abc123", "text": "start recording" }
```
