# FastAPI WebSocket Server (MVP)

## Install Dependencies

- fastapi
- uvicorn
- httpx
- pydantic
- python-dotenv
- colorlog
- asyncpg
- psycopg2-binary
- numpy
- sentence-transformers
- faiss-cpu
- onnxruntime
- torch
- transformers
- joblib
- tqdm
- openai
- requests

Quick one-liner (minimal commands):

```bash
pip install fastapi uvicorn httpx pydantic python-dotenv colorlog asyncpg psycopg2-binary numpy sentence-transformers faiss-cpu onnxruntime torch transformers joblib tqdm openai requests
```

System prerequisite: PostgreSQL (server + client tools) for the DB features.

## Run the Server

```bash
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
