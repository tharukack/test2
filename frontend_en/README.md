# Bugsy Insights Dashboard

Standalone Next.js admin dashboard for inspecting Bugsy conversation data from Postgres.

## Stack

- Next.js App Router
- Tailwind CSS
- shadcn/ui-style local components
- Recharts
- TanStack Table

## Run

```bash
npm install
npm run dev
```

Create a `.env.local` from `.env.example`.

## Environment

- `DATABASE_URL`: Postgres connection string for the Bugsy database
- `DB_SSL`: `true` to enable SSL for Postgres, otherwise `false`
- `ADMIN_USERNAME`: dashboard login username
- `ADMIN_PASSWORD`: dashboard login password
- `SESSION_SECRET`: signing secret for the admin session cookie
- `SESSION_COOKIE_SECURE`: `true` for HTTPS, `false` for HTTP staging/local access
- `HOSTNAME`: bind host for the Next.js server, use `0.0.0.0` in Docker
- `PORT`: app port, defaults to `3000`
- `FRONTEND_PORT_LOCAL`: local published Docker port, defaults to `3001`

## Docker

Create a local `.env` file from `.env.example`, then run:

```bash
docker compose up --build
```

Default dashboard URL:

```text
http://localhost:3001
```

Notes for Docker usage:

- The compose file uses the external `bugsy_net` network so it can talk to the existing Postgres container.
- If you want to connect to the database container from Docker, set `DATABASE_URL` host to the Docker service/container name on that network, not `localhost`.
- Example Docker DB host:

```text
postgresql://heartbug_user:1234@bugsy_postgres:5432/heartbug
```

## Notes

- The dashboard reads conversation analytics from Postgres.
- The long-term-memory token KPI reads Hindsight's system-wide
  `retain_extract_facts` counters from Prometheus. It follows the selected time range but is
  intentionally not filterable by patient or session because memory metrics contain no patient IDs.
- The manual session end action updates `conversation_sessions` for eligible sessions.
- It does not import or modify `main_server`.
- It does not use Redis.
- Conversation detail views include turn response source and semantic/small-talk cache metadata when those columns are available.

## Voice test

Open **Voice test** in the signed-in dashboard. Set the dashboard server's `AUTH_TEST_BYPASS_TOKEN` to the existing value in `main_server/.env`. The test ticket signer requires a random value of at least 32 characters. Set `BUGSY_VOICE_TEST_WS_URL` to the browser-accessible Bugsy `/ws` endpoint, for example `wss://bugsy.example.com/ws` or `ws://localhost:8091/ws`. Open the dashboard over HTTPS or localhost for microphone access.

The dashboard uses the same Silero, Parakeet, OpenAI Realtime, local KB, and Pocket TTS pipeline as the mobile app. A short-lived, single-use dashboard ticket opens a synthetic session. Mobile tool calls use simulated app outcomes, and the dashboard keeps test transcripts in the page.
