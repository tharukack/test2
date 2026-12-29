# Bugsy voice server

The current HeartBug mobile app connects to the existing authenticated WSS `/ws` endpoint. Bugsy uses server-side Silero, the existing Parakeet transcription worker, OpenAI Realtime with text input and output, and server-side speech synthesis with Pocket TTS or Google Cloud Text-to-Speech. [Mobile WebSocket protocol](WEBSOCKET_API.md)

## Run on staging

Use synthetic HeartBug accounts with access to the corresponding test patients. Set `OPEN_AI_KEY` in `main_server/.env`. The Realtime model defaults to `gpt-realtime-2.1-mini`. Configure `AUTH_REFRESH_TOKEN_URL` for the same HeartBug environment as the mobile app. Bugsy derives `AUTH_PATIENT_DETAILS_URL` from it unless you set an explicit URL.

From the repo root, create the shared Docker network if it does not already exist. Start the current Parakeet deployment using its own `.env`. Use the GPU Compose file in place of the CPU file for an existing GPU deployment.

```bash
docker network inspect bugsy_net >/dev/null 2>&1 || docker network create bugsy_net
docker compose -f trans_worker/docker-compose-cpu.yml --env-file trans_worker/.env up -d --build
cd main_server
docker compose build app pocket_tts
```

On the first deploy, or after clearing the model caches, preload the embedding model and the configured local voice. The voice service reads the packaged KB and cached weights at runtime.

```bash
docker compose run --rm --no-deps app python -c 'from app.core.config import Config; from sentence_transformers import SentenceTransformer; SentenceTransformer(Config.EMBEDDING_MODEL, device="cpu")'
docker compose run --rm --no-deps -e HF_HUB_OFFLINE=0 pocket_tts python -m bugsy.synth preload
docker compose up -d
docker compose logs -f app pocket_tts
```

For the production Compose file, use the published API image with `docker-compose.prod.yml`. Apply the same preloads to its named caches. Keep Hindsight off for the voice deployment. The optional `memory` profile is available for existing Hindsight data and operations.

Open the same WSS URL in the current mobile build. Verify greetings, an approved KB answer, Patient Care, mobile action outcomes, and interrupting a long reply. Voice logs include route and tool outcomes, KB IDs and stage timings. The dashboard and transcript sync read the existing PostgreSQL data.

## Test the app’s Google voice

In `main_server/.env`, set:

```dotenv
TTS_BACKEND=google
GOOGLE_TTS_API_KEY=your-server-key
```

Google mode uses the app’s Australian English `en-AU-Chirp3-HD-Gacrux` voice and handset audio profile. The server sends each reply phrase to Google for synthesis and plays the resulting PCM through the same mobile and dashboard audio path.

On an already running staging stack, rebuild and recreate the app from `main_server` with `docker compose up -d --build --no-deps app`. Test on the dashboard or reconnect the mobile client.

### Local Kokoro TTS

Set these values in `main_server/.env`.

```dotenv
TTS_BACKEND=kokoro
KOKORO_TTS_VOICE=af_heart
```

Kokoro runs on the CPU and sends 24 kHz PCM to the same mobile and dashboard players. The existing `pocket_tts` Compose service runs the selected local voice and stores its weights in the existing cache. Build the worker and preload the voice before starting it with offline mode enabled.

```bash
docker compose build pocket_tts
docker compose run --rm --no-deps -e HF_HUB_OFFLINE=0 pocket_tts python -m bugsy.synth preload
docker compose up -d --wait pocket_tts
docker compose up -d --build --no-deps app
```

Reconnect the mobile app or dashboard to use the new voice. Run `docker compose run --rm --no-deps pocket_tts python -m bugsy.synth benchmark` on a test machine to measure time to first audio. To switch back to Pocket, set `TTS_BACKEND=pocket` and start the worker and app again. Use the preload command after selecting a voice that is missing from the cache.

## Pocket TTS voice cloning

On the Bugsy server, place a clean WAV recording of one consenting speaker at `main_server/voices/reference.wav`. Pocket uses up to the first 30 seconds. Sign in to Hugging Face and accept the [Pocket TTS model terms](https://huggingface.co/kyutai/pocket-tts).

Run these commands from `main_server`. If the stack uses `docker-compose.prod.yml`, add `-f docker-compose.prod.yml` after `docker compose` in every command and edit that Compose file for the mount below.

### Export the voice

```bash
docker compose build pocket_tts
docker compose run --rm --no-deps \
  -e HF_HUB_OFFLINE=0 \
  -e HF_TOKEN_PATH=/tmp/bugsy-hf/token \
  -v "$PWD/voices:/voice-export" \
  pocket_tts sh -c '
    hf auth login &&
    pocket-tts export-voice --language english \
      /voice-export/reference.wav /voice-export/bugsy.safetensors
  '
```

If a previous file mount created an empty directory named `voices/bugsy.safetensors`, run `rmdir voices/bugsy.safetensors` before exporting. The export container writes to `/voice-export` and the running worker reads the saved voice from `/voices`.

Sign in when prompted. The export creates `voices/bugsy.safetensors` and downloads the model weights into the worker’s existing cache. The login token is stored in the temporary container. [Pocket TTS voice export guide](https://kyutai-labs.github.io/pocket-tts/CLI%20Commands/export_voice/)

If login succeeds but Pocket reports that voice cloning is unavailable, check access to the [model repository](https://huggingface.co/kyutai/pocket-tts) with the account that issued the token. A fine-grained token needs read access to public gated repositories the account can access. [Hugging Face gated model access](https://huggingface.co/docs/hub/models-gated)

To see the original download error, add these commands after `hf auth login &&` inside the export command above. This revision matches the default English model in the current worker image.

```sh
hf auth whoami &&
hf download kyutai/pocket-tts languages/english/model.safetensors \
  --revision db04f0e653473e5c7333c69686ac92b7460b0c1d &&
```

### Load the voice in Bugsy

The standard Compose file mounts the voices directory read-only. For production, add the directory to the existing `pocket_tts.volumes` list.

```yaml
    volumes:
      - pocket_cache:/cache/huggingface
      - ./voices:/voices:ro
```

Set these values in `main_server/.env`.

```dotenv
TTS_BACKEND=pocket
TTS_VOICE=/voices/bugsy.safetensors
```

```bash
docker compose up -d --wait pocket_tts
docker compose up -d --no-deps app
docker compose logs -f pocket_tts app
```

Look for `Pocket TTS · /voices/bugsy.safetensors ready at 24 kHz`. Reconnect the dashboard or mobile app and try a greeting.

To use the 18.2M model, export with `--language english_18m_refl_2026-10` and set `TTS_MODEL: english_18m_refl_2026-10` under `pocket_tts.environment`. The export and worker must use the same model.

## Existing operations reference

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