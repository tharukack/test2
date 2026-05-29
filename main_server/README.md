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

## Run the Server (local)

```bash
uvicorn app.main:app --reload --port 8091
```

## WebSocket Endpoint
Connect your client to:
```
ws://localhost:8091/ws
```

Send JSON messages like:
```json
{ "device_id": "abc123", "text": "start recording" }
```

# Docker Compose (Latest Intergration)

Build and run all services:

```bash
docker-compose up --build
```

- App URL: http://localhost:8091
- API docs: http://localhost:8091/docs
- WebSocket: ws://localhost:8091/ws
- pgAdmin: http://localhost:5051


## PG admin settings
- PG admin host: db



## comands
wscat -c wss://bugsy.staging.heartbug.com.au/ws

docker compose -f docker-compose-gpu.yml up




## Stats

sudo apt install -y glances
glances
watch -n 1 nvidia-smi
docker stats


## load test
python3 main_server/tests/stress/e2e_ws_load_test.py --no-prompt
python3 main_server/tests/stress/e2e_ws_load_test.py --prompt

## Semantic Cache FAISS Index

Semantic response cache rows are stored in Postgres, then loaded into an in-memory FAISS index for fast runtime lookup.

```env
SEMANTIC_CACHE_FAISS_RELOAD_ON_START=true
SEMANTIC_CACHE_FAISS_REFRESH_INTERVAL_S=300
SEMANTIC_CACHE_FAISS_TOP_K=8
```

## Performance Traces

Enable server-side turn timing in `main_server/.env`:

```env
PERFORMANCE_TRACE_ENABLED=true
PERFORMANCE_TRACE_DIR=performance_logs
PERFORMANCE_TRACE_FILE=turn_performance.jsonl
PERFORMANCE_TRACE_INCLUDE_TEXT=false
```

Export JSONL traces to CSV:

```bash
python3 main_server/app/scripts/export_performance_traces.py \
  --input main_server/performance_logs/turn_performance.jsonl \
  --output main_server/performance_logs/turn_performance.csv
```

The default export is a focused performance report. Use `--all-columns` when you need every raw span column.
Add `--delete-input` to remove the JSONL trace file after a successful CSV export.

Create a readable route/phase summary from the CSV:

```bash
python3 main_server/app/scripts/summarize_performance_traces.py \
  --input main_server/performance_logs/turn_performance.csv \
  --output main_server/performance_logs/turn_performance_report.md
```

OpenAI timing columns use this naming:

- `*_wait_ms`: semaphore wait before the OpenAI request starts.
- `*_request_ms`: actual OpenAI request/lifecycle time.
- `*_first_token_ms`: time from OpenAI request start to first streamed token.
- `*_stream_read_ms`: time spent waiting for streamed OpenAI chunks, excluding most caller-side work.


## export logs
python3 main_server/app/scripts/export_performance_traces.py   --input main_server/performance_logs/turn_performance.jsonl   --output main_server/performance_logs/turn_performance.csv   --delete-input

python main_server/app/scripts/export_performance_traces.py   --input main_server/performance_logs/turn_performance.jsonl   --output main_server/performance_logs/turn_performance.csv   --delete-input

## download
scp ubuntu@bugsy.staging.heartbug.com.au:/home/ubuntu/bugsy-mcp-server/main_server/performance_logs/turn_performance.csv .
scp ubuntu@bugsy.staging.heartbug.com.au:/home/ubuntu/bugsy-mcp-server/main_server/performance_logs/turn_performance_report.md .


## openai load test

python3 main_server/tests/stress/openai_clean_load_test.py \
  --concurrent-users 25 \
  --rounds 2

python3 main_server/tests/stress/openai_clean_load_test.py \
  --concurrent-users 25 \
  --requests 100

python3 main_server/tests/stress/openai_response_stream_load_test.py \
  --concurrent-users 25 \
  --rounds 2


## run grafana

docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d