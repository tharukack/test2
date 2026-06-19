# HeartBug Bugsy System Overview

## 1. Purpose

This document describes the high-level Bugsy server system architecture and the detailed runtime behavior for audio transcription. The mobile app sends short audio chunks, currently expected to be approximately 5 seconds each, and the server forwards those chunks to the ASR worker through Redis streams before running the normal Bugsy intent and response pipeline.

## 2. Full System Diagram

```mermaid
flowchart LR
    mobile["HeartBug Mobile App<br/>iOS / Android"]
    bugsy["Bugsy Main Server<br/>FastAPI WebSocket /ws"]
    auth["HeartBug Auth API<br/>access token validation"]
    openai["OpenAI<br/>cleaning, classification, response"]
    kb["Knowledge Base<br/>hybrid / FAISS / BM25"]
    asrRedis["ASR Redis<br/>asr:input / asr:output"]
    asrWorker["ASR Worker<br/>NeMo model, CPU/GPU"]
    appRedis["App State Redis<br/>sessions, temp chat"]
    dbRedis["DB Write Redis<br/>async write stream"]
    dbWriter["DB Writer Worker<br/>batched persistence"]
    pg["PostgreSQL + pgvector<br/>sessions, turns, messages, cache"]
    dashboard["Bugsy Dashboard<br/>http://bugsy.staging.heartbug.com.au:3001"]
    grafana["Grafana<br/>http://bugsy.staging.heartbug.com.au:3000"]

    mobile <-->|"WebSocket JSON + audio bytes"| bugsy
    bugsy -->|"validate bearer token"| auth
    bugsy <-->|"session state / temp chat"| appRedis
    bugsy -->|"XADD audio chunks"| asrRedis
    asrWorker -->|"XREADGROUP audio chunks"| asrRedis
    asrWorker -->|"XADD transcripts"| asrRedis
    bugsy -->|"read ASR outputs"| asrRedis
    bugsy <-->|"search context"| kb
    bugsy <-->|"LLM calls"| openai
    bugsy -->|"queue write events"| dbRedis
    dbWriter -->|"consume write events"| dbRedis
    dbWriter -->|"write durable records"| pg
    dashboard -->|"read conversations/status"| pg
    grafana -->|"server and service metrics"| bugsy
```

## 3. Runtime Components

| Component | Responsibility |
| --- | --- |
| Mobile app | Opens the authenticated WebSocket, sends patient/connectivity data, sends text queries or audio chunks, receives streamed responses and action messages |
| Bugsy main server | Handles WebSocket sessions, routes text/audio inputs, coordinates ASR, classifies intent, streams responses, triggers mobile actions |
| ASR Redis | Transport between the main server and transcription worker using `asr:input` and `asr:output` streams |
| ASR worker | Reads audio chunks, decodes PCM16/WAV, runs NeMo ASR, publishes transcript text per chunk |
| App State Redis | Stores active session state, temp chat state, and active WebSocket-related runtime state |
| DB Write Redis | Buffers database write events so WebSocket response latency is not blocked by database writes |
| DB writer worker | Consumes DB write events in batches and persists them to PostgreSQL |
| PostgreSQL + pgvector | Stores sessions, turns, messages, cache records, and searchable/vector-backed data |
| Knowledge base | Supplies HeartBug-specific answers for device, recording, sticker, privacy, support, and general product questions |
| OpenAI | Cleans ASR/text, classifies intents, generates general responses, and handles web-search-backed responses when enabled |
| Bugsy dashboard | Internal dashboard for chat history, Bugsy status, and interaction review |
| Grafana | Infrastructure and performance monitoring |

## 4. WebSocket Session Lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant M as Mobile App
    participant S as Bugsy Main Server
    participant A as Auth API
    participant R as App State Redis
    participant P as PostgreSQL

    M->>S: Connect to /ws with Authorization: Bearer token
    S->>A: Validate access token
    A-->>S: Valid / invalid
    S-->>M: STATUS "Welcome to Bugsy Server"
    S-->>M: REQUEST_PATIENT_INFO
    M->>S: PROCESS_PATIENT_INFO
    S->>R: Store patient profile in session
    S->>P: Upsert basic user data
    M->>S: PROCESS_CONNECTIVITY_DATA when needed
    S->>R: Store latest connectivity state
```

The main server expects the mobile client to keep the WebSocket alive and to send the current patient data and connectivity data when requested. Patient data is used for profile/enrollment answers. Connectivity data is used to decide whether actions such as manual recording or live heart trace should be offered.

## 5. Audio Chunk Flow

The mobile app is responsible for splitting microphone audio into approximately 5-second chunks. The server does not measure the chunk duration itself. It trusts the metadata supplied by the mobile app:

- `requestId` identifies the utterance.
- `patientId` is used as the ASR `session_id`.
- `chunkIndex` preserves chunk order.
- `isFinal` marks the final chunk for that utterance.
- The current server path labels audio as `pcm16` when pushing it to ASR Redis.

For each chunk, the mobile app sends two WebSocket frames:

1. A JSON metadata frame with type `process_audio`.
2. A binary frame containing the raw audio bytes for that chunk.

```mermaid
sequenceDiagram
    autonumber
    participant M as Mobile App
    participant S as Bugsy Main Server
    participant AR as ASR Redis
    participant W as ASR Worker
    participant L as ASR Output Listener
    participant U as Utterance Registry
    participant Q as Bugsy Query Pipeline

    loop For each approx. 5s audio chunk
        M->>S: PROCESS_AUDIO metadata<br/>chunkIndex, isFinal
        M->>S: binary audio bytes
        S->>AR: XADD asr:input<br/>session_id, utterance_id, chunk_index, is_final, audio_b64
        W->>AR: XREADGROUP asr:input
        W->>W: Decode PCM16/WAV and transcribe chunk
        W->>AR: XADD asr:output<br/>same IDs + text
        L->>AR: XREAD asr:output
        L->>U: update_chunk(chunkIndex, text)
        alt output is final chunk
            L->>U: mark utterance done
        end
    end

    alt mobile marked final chunk
        S->>U: await_final(requestId, timeout)
        U-->>S: merged transcript in chunkIndex order
        S->>S: normalize fillers + keyword correction
        S->>Q: submit transcript to Bugsy pipeline
    end
```

## 6. Audio Chunk Processing Details

| Step | Behavior |
| --- | --- |
| Metadata receipt | `PROCESS_AUDIO` or `PROCESS_AUDIO_AGREEMENT` stores pending metadata for the next binary WebSocket frame |
| Binary receipt | The server pairs the binary frame with the pending metadata; bytes without metadata are dropped |
| Redis enqueue | The server base64-encodes the audio and writes it to `asr:input` |
| ASR batching | The ASR worker reads from `asr:input` with a consumer group and batches up to its configured batch limits |
| Decode | The worker supports `pcm16` and `wav`; current main-server client sends `pcm16` |
| Transcription | The worker runs the NeMo ASR model and produces text for each chunk |
| Redis output | The worker writes transcript events to `asr:output` with the same `session_id`, `utterance_id`, `chunk_index`, and `is_final` |
| Merge | The main server ASR listener stores chunk text in memory and merges text ordered by `chunkIndex` |
| Finalization | When the final chunk output arrives, the waiting server task receives the merged text and runs the normal Bugsy pipeline |
| Timeout | If the merged final transcript is not available before `ASR_TIMEOUT_S`, the audio turn fails and is logged |

Default timing/configuration currently includes:

| Setting | Default |
| --- | --- |
| ASR input stream | `asr:input` |
| ASR output stream | `asr:output` |
| ASR wait timeout | `30` seconds |
| Active utterance registry TTL | `600` seconds |
| ASR Redis local port | `6380` |

## 7. Text and Intent Pipeline After Transcription

Once the full transcript is available, audio follows the same path as a text query.

```mermaid
flowchart TD
    input["Text query or merged ASR transcript"]
    prep["Prepare turn<br/>commit previous temp history<br/>clear temp state"]
    queue["QueryManager<br/>one active query per patient"]
    startTurn["Start DB turn"]
    smallCache["Small-talk cache lookup"]
    clean["OpenAI clean + classify"]
    priority["Priority intent routing"]
    action["Direct mobile action<br/>recording / stickers / heart trace / dialer / reminder"]
    connectivity["Connectivity check request<br/>wait for mobile status"]
    semantic["Semantic response cache"]
    kbSearch["Knowledge-base search"]
    llm["OpenAI response stream"]
    web["OpenAI web-search response<br/>when enabled and allowed"]
    stream["Stream response/action to mobile"]
    db["Queue DB write events"]

    input --> prep --> queue --> startTurn --> smallCache
    smallCache -->|"hit"| stream
    smallCache -->|"miss"| clean --> priority
    priority -->|"supported command"| action --> stream
    priority -->|"connectivity needed"| connectivity
    priority -->|"general response"| semantic
    semantic -->|"hit"| stream
    semantic -->|"miss"| kbSearch --> llm --> stream
    clean -->|"web search needed"| web --> stream
    stream --> db
```

## 8. Supported Bugsy Output Types

The main server can respond to the mobile app with streamed text or direct action messages.

| Response type | Purpose |
| --- | --- |
| `process_query_stream` | Streams spoken/text response chunks back to the app |
| `process_manual_rec` | Tells the app to start manual recording, including any captured symptoms |
| `process_sticker_order` | Tells the app to open the sticker order flow |
| `process_show_heart` | Tells the app to show the live "See My Heart" trace |
| `process_reconnect_reminder` | Tells the app to create or cancel a reconnect reminder |
| `process_open_dialer` | Tells the app to open the HeartBug, clinic, or emergency dialer option |
| `process_connect_human` | Tells the app to start the human assistance path |
| `process_connectivity_filler` | Requests/indicates that the app should provide fresh connectivity status |
| `process_web_filler` | Sends a filler response while web-search-backed response generation is running |
| `process_false_speech` | Indicates no usable transcript was detected |
| `process_agreement` | Returns agreement/confirmation classification for follow-up yes/no style audio |
| `process_end_talk` | Tells the app Bugsy should stop speaking |
| `process_sync_transcription` | Sends unsynced chat messages back to the app |

## 9. Persistence and Dashboard Flow

```mermaid
flowchart LR
    server["Bugsy Main Server"]
    dbRedis["DB Write Redis Stream"]
    worker["DB Writer Worker"]
    pg["PostgreSQL"]
    dashboard["Bugsy Dashboard"]

    server -->|"start turn, classifications, messages, cache hits, final response"| dbRedis
    worker -->|"batched transaction writes"| pg
    dashboard -->|"conversation/status queries"| pg
```

The main WebSocket path queues most durable writes instead of blocking the user response. The DB writer consumes those events, writes them to PostgreSQL, and acknowledges the Redis stream messages. The internal dashboard reads persisted conversation/session data from the database.

## 10. Operational Notes

- The mobile app should send audio metadata immediately before the corresponding binary chunk.
- The final chunk must use the same `requestId` as earlier chunks for the same utterance.
- The ASR worker preserves `session_id`, `utterance_id`, `chunk_index`, and `is_final` in its output so the main server can match transcripts correctly.
- The server starts an async wait task when it receives a final audio chunk, so the WebSocket receive loop can continue.
- If the ASR output is empty, the server returns `process_false_speech`.
- If the user asks about connectivity, the server may pause the response path, send `process_connectivity_filler`, store the pending LLM output, and continue only after the mobile app sends `process_connectivity_data`.
- Chat history is initially held as temporary history and committed when the app confirms Bugsy has spoken or when the session closes.
- Performance tracing can record ASR wait time, OpenAI time, cache behavior, response timing, and DB enqueue timing when enabled.
