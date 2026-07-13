# Bugsy WebSocket API

This document describes the WebSocket request and response types implemented by the main server.

Source of truth in code:

- `main_server/app/api/websocket_handler.py`
- `main_server/app/models/message_model.py`

## Establishing a Connection

The WebSocket endpoint is:

```text
ws://localhost:8091/ws
```

For deployed environments that use TLS, use `wss://` with the same `/ws` path.

The client must send a bearer access token in the WebSocket handshake:

```http
Authorization: Bearer <access_token>
```

Example with a header-capable JavaScript client such as Node.js `ws`:

```js
import WebSocket from "ws";

const socket = new WebSocket("ws://localhost:8091/ws", {
  headers: {
    Authorization: `Bearer ${accessToken}`,
  },
});
```

Browser WebSocket APIs do not allow custom headers directly. In those clients, use the platform-specific authenticated WebSocket wrapper or native mobile WebSocket API that supports headers.

Example with Python:

```py
import websockets

headers = {"Authorization": f"Bearer {access_token}"}
ws = await websockets.connect("ws://localhost:8091/ws", additional_headers=headers)
```

If authentication fails before the socket is accepted, the server closes the connection:

| Close code | Reason |
| --- | --- |
| `4401` | Missing, invalid, or unauthorized bearer token |
| `4408` | Too many pre-auth connection attempts from the same client IP |

After a successful connection, the server immediately sends two JSON responses:

1. `status` with `"Welcome to Bugsy Server"`.
2. `request_patient_info`, asking the client to send patient details.

The client should then send `process_patient_info`. The client should also send `process_connectivity_data` when requested by the server or when the app/device connectivity state changes.

## Frame Types

The server accepts:

| Frame type | Purpose |
| --- | --- |
| Text JSON frame | All control, text query, metadata, acknowledgement, and sync messages |
| Binary frame | Audio bytes for the immediately preceding `process_audio` or `process_audio_agreement` metadata frame |

For audio, each chunk is sent as two WebSocket frames:

1. JSON metadata frame: `process_audio` or `process_audio_agreement`.
2. Binary audio frame: raw audio bytes for that chunk.

Binary audio frames without pending metadata are ignored by the server.

## Client Request Envelope

All JSON requests use this envelope:

```json
{
  "type": "process_query",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "timestamp": 1710000000000,
  "data": {}
}
```

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `type` | string | Yes | One of the client request types below |
| `requestId` | string | Yes | Usually a UUID. Reused across all chunks for one audio utterance |
| `patientId` | string | Yes in practice | Used to create/update the session and ASR session |
| `deviceId` | string | Recommended | Stored with session/turn data |
| `timestamp` | integer | No | Unix epoch milliseconds. Server assigns one if omitted |
| `data` | object | Depends on `type` | Request-specific payload |

## Client Request Types

| Type | Data shape | Response behavior |
| --- | --- | --- |
| `process_query` | `{ "transcription": string }` | Runs the text query pipeline. Usually returns streamed `process_query_stream` responses or a direct action response |
| `process_audio` | `{ "isFinal": boolean, "chunkIndex": integer }` | Stores metadata for the next binary audio frame. The final chunk triggers ASR and then the normal query pipeline |
| `process_audio_agreement` | `{ "isFinal": boolean, "chunkIndex": integer, "questionAsked": string }` | Stores metadata for the next binary audio frame. The final chunk classifies the answer as an agreement response |
| `process_patient_info` | `PatientInfo` | Stores patient profile data in the session and database. No direct response |
| `process_connectivity_data` | `ConnectivityData` | Stores current connectivity data. If the server was waiting for connectivity, continues the pending query |
| `add_to_history` | `{ "message": string }` | Adds a mobile-provided assistant message to history. No direct response |
| `sync_transcription` | Omit or `{}` | Returns `process_sync_transcription` with unsynced messages |
| `ack_state_user_speaking` | Omit or `{}` | Updates server logs/state only. No direct response |
| `ack_state_bugsy_speaking_response` | Omit or `{}` | Marks the previous assistant response as spoken and resets current transcription state. No direct response |
| `ack_state_stop_bugsy` | Omit or `{}` | Clears current transcription state. No direct response |

### `PatientInfo`

```json
{
  "firstName": "Jane",
  "lastName": "Citizen",
  "preferredName": "Jane",
  "dob": "1970-01-01",
  "enrollmentEndDate": "2026-12-31",
  "referringDoctorName": "Dr Smith",
  "referringDoctorClinicName": "Heart Clinic",
  "referringDoctorClinicMobile": "+61000000000",
  "mobileOs": "ios",
  "appVersion": "1.0.0",
  "mobileOsVersion": "18.0"
}
```

The server sets these fields internally when patient info is received:

| Field | Notes |
| --- | --- |
| `todaysDate` | Current server date in ISO format |
| `remainingMonitoringPeriod` | Days between `enrollmentEndDate` and current server date |

### `ConnectivityData`

```json
{
  "isBluetoothConnected": true,
  "isInternetConnected": true,
  "isLeadsConnected": true,
  "isBugDeviceConnected": true
}
```

## Server Response Envelope

All JSON responses use this envelope:

```json
{
  "type": "process_query_stream",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "timestamp": 1710000000000,
  "data": {}
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `type` | string | One of the server response types below |
| `requestId` | string | Usually echoes the request ID. Initial handshake responses use fixed IDs |
| `timestamp` | integer | Unix epoch milliseconds |
| `data` | object or null | Response-specific payload |

## Server Response Types

| Type | Data shape | Meaning |
| --- | --- | --- |
| `status` | `{ "message": string }` | Connection welcome/status message |
| `request_patient_info` | `null` | Server asks the client to send `process_patient_info` |
| `process_query_stream` | `{ "chunk": string, "isFinal": boolean }` | Assistant text stream. Final frame uses `chunk: ""` and `isFinal: true` |
| `process_manual_rec` | `{ "message": string, "symptoms": string[] }` | Client should start manual recording. `symptoms` contains detected symptom names |
| `process_sticker_order` | `null` | Client should open/start the sticker order flow |
| `process_show_heart` | `null` | Client should show the heart trace screen |
| `process_web_filler` | `{ "message": string }` | Temporary filler before a web-search answer is streamed |
| `process_end_talk` | `null` | Client should stop assistant speech/talk flow |
| `process_false_speech` | `null` | Audio transcription was empty or false speech |
| `process_agreement` | `{ "message": string }` | Agreement classification result for `process_audio_agreement` |
| `process_connectivity_filler` | `{ "message": string }` | Server needs current connectivity before continuing. Client should reply with `process_connectivity_data` using the same `requestId` |
| `process_open_dialer` | `{ "message": "hb" \| "clinic" \| "emergency" }` | Client should open the matching dialer target |
| `process_connect_human` | `{ "isCommand": boolean }` | Human-assistance signal. `true` means execute command; `false` can be followed by normal query responses |
| `process_reconnect_reminder` | `{ "remindPeriod"?: string, "responseText"?: string, "cancel"?: boolean }` | Client should create or cancel a reconnect reminder |
| `process_sync_transcription` | `{ "messages": SyncTranscriptionMessage[] }` | Unsynced persisted transcript messages for the patient |

### `SyncTranscriptionMessage`

```json
{
  "id": "message-uuid",
  "role": "user",
  "text": "hello",
  "timestamp": "2026-07-08T01:23:45Z"
}
```

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | Persisted message ID |
| `role` | string | Mapped sync role, for example `user` or `assistant` |
| `text` | string | Message text |
| `timestamp` | string | ISO-8601 UTC timestamp |

## Examples

### Initial Patient Info

```json
{
  "type": "process_patient_info",
  "requestId": "1e031d9b-5515-45d3-afaf-b4a7090e7a13",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "data": {
    "firstName": "Jane",
    "lastName": "Citizen",
    "preferredName": "Jane",
    "dob": "1970-01-01",
    "enrollmentEndDate": "2026-12-31",
    "referringDoctorName": "Dr Smith",
    "referringDoctorClinicName": "Heart Clinic",
    "referringDoctorClinicMobile": "+61000000000",
    "mobileOs": "ios",
    "appVersion": "1.0.0",
    "mobileOsVersion": "18.0"
  }
}
```

### Text Query

Client request:

```json
{
  "type": "process_query",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "data": {
    "transcription": "Can you start a manual recording?"
  }
}
```

Possible direct action response:

```json
{
  "type": "process_manual_rec",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "timestamp": 1710000000000,
  "data": {
    "message": "",
    "symptoms": []
  }
}
```

Possible streamed response:

```json
{
  "type": "process_query_stream",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "timestamp": 1710000000000,
  "data": {
    "chunk": "Sure, I can help with that.",
    "isFinal": false
  }
}
```

Final stream marker:

```json
{
  "type": "process_query_stream",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "timestamp": 1710000000000,
  "data": {
    "chunk": "",
    "isFinal": true
  }
}
```

### Audio Query

For every audio chunk, send metadata first:

```json
{
  "type": "process_audio",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "data": {
    "chunkIndex": 0,
    "isFinal": false
  }
}
```

Then immediately send the binary audio bytes for that chunk.

For the last chunk, keep the same `requestId` and set `isFinal` to `true`:

```json
{
  "type": "process_audio",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "data": {
    "chunkIndex": 3,
    "isFinal": true
  }
}
```

After ASR completes, the server responds the same way as a text query.

### Connectivity Request/Response Flow

If the query requires current device connectivity, the server sends:

```json
{
  "type": "process_connectivity_filler",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "timestamp": 1710000000000,
  "data": {
    "message": ""
  }
}
```

The client should reply with:

```json
{
  "type": "process_connectivity_data",
  "requestId": "2d65d6d0-1b6b-43df-b768-69ef0f0ec08a",
  "patientId": "patient-123",
  "deviceId": "device-123",
  "data": {
    "isBluetoothConnected": true,
    "isInternetConnected": true,
    "isLeadsConnected": true,
    "isBugDeviceConnected": true
  }
}
```

The server then continues the pending query.

## Implementation Notes

- The server currently logs malformed JSON and continues without sending a stable error response.
- Unknown message types are not part of the public API contract.
- Most streamed query routes send a final `process_query_stream` frame with `isFinal: true`. In the current implementation, the general web-search route sends `process_web_filler` followed by `process_query_stream` chunks, but does not emit an explicit final stream marker.
- `requestId` should be treated as the correlation ID for a turn. Use the same `requestId` for all frames belonging to the same audio utterance or connectivity follow-up.
