# Bugsy mobile voice WebSocket

Connect to the existing WSS `/ws` with the mobile access token in the `Authorization: Bearer …` header. The first frame identifies the requested patient and mode.

```json
{"type":"session.start","version":2,"patientId":"<patient-id>","mode":"voice","patientInfo":true,"pauseBargeIn":true}
```

Bugsy validates the token and verifies access through the HeartBug patient-details endpoint. The patient remains bound to this connection. When opening a new OpenAI session with `patientInfo: true`, the server sends `request_patient_info` before readiness. The app returns `process_patient_info` with the request's `requestId`, its `patientId` and `deviceId`, and the legacy patient, clinic and app fields in `data`. Before accepting microphone frames, Bugsy adds these fields from `data` to the Realtime conversation as reference data: `firstName`, `lastName`, `preferredName`, `dob`, `enrollmentEndDate`, `referringDoctorName`, and `referringDoctorClinicMobile`.

After the server returns `session.ready`, send binary frames of exactly 640 bytes each, containing 20 ms of little-endian PCM16 at 16 kHz mono. Keep sending while reply audio renders. The server detects speech boundaries and emits `user.speech.started` and `user.speech.ended` with the turn number.

## Debug bearer token

A bearer token that matches the server's `AUTH_TEST_BYPASS_TOKEN` starts a voice test without refreshing the token or querying HeartBug for patient details. The session can use the permitted fields provided in `process_patient_info`. Debug sessions have no patient history or server-side patient lookup, and debug transcript sync returns an empty batch.

For mobile demo resume, include `"demoResumeToken": null` in the first `session.start`. Keep the opaque `demoResumeToken` returned in `session.ready` in app memory, and send it with the same demo patient ID on reconnect. Each successful connection returns a replacement token. The server uses the existing 10-minute reuse window. Clients that omit the field start a fresh conversation.

## Playback and tools

- `audio.start` declares a reply ID `rid` as a decimal string. Each binary reply frame starts with an unsigned 64-bit reply ID and an unsigned 32-bit sample offset in network byte order, followed by little-endian PCM16 at 24 kHz mono. Report cumulative rendered samples with `{"type":"audio.played","rid":"1","samples":1920}`. The server sends `audio.done` once playback is acknowledged. On `audio.cancel`, flush the current reply.
- Clients that send `pauseBargeIn: true` support `audio.pause` and `audio.resume`. Both events carry the existing `rid`. Pause rendering and retain the queue, sample offset, and resampler state while the microphone keeps running. Resume the same reply if the candidate has no usable transcript. A confirmed interruption still sends `audio.cancel` before the new reply. Clients can omit the flag to use immediate cancellation.
- On `tool.call`, use the supplied `id`, `turn`, `name`, and `arguments` to invoke the current app handler. Reply with `{"type":"tool.result","id":"<id>","status":"opened","data":{}}`. Supported statuses are `opened`, `completed`, `declined`, `unavailable`, and `failed`. The server ignores stale or duplicate results.
- For `contact_clinic` and `emergency`, the app speaks the dialer prompt and sends it as `history.local` before returning the tool result. The server sends `session.ended` when the clinic dialer opens or after the app handles the emergency dialer request.
- For `stop`, the server streams the closing line and waits for its playback receipt before sending the tool call with empty arguments. If synthesis or playback fails, the server still sends the tool call. The app stops capture and returns the result. The server sends `session.ended` after a successful result.
- Send `{"type":"guidance","enabled":true}` for an active guided yes/no flow and clear it when the flow exits. Send local spoken messages with `history.local` and a `text` field. Send `session.end` to close the mobile voice connection.
- A verified patient who reconnects within 10 minutes can keep the live OpenAI conversation on the same backend process. The server authenticates each mobile connection and may reply with `session.ready` directly when reusing the conversation. Each mobile connection starts with fresh audio and tool state. After 10 minutes, or if OpenAI has closed the WebSocket, the server starts a new conversation. Dashboard connections start fresh.

## Transcript sync

Use the same handshake with `"mode":"sync"`. The server returns up to 100 records in `history.messages`. Acknowledge the IDs successfully stored on the app in `{"type":"history.received","ids":["<message-id>"]}`. The server marks only IDs in that batch as synced. Sync does not start a Realtime session.
