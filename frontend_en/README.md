# Bugsy Insights Dashboard

Standalone Next.js admin dashboard for inspecting Bugsy conversation data from Postgres only.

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

- This module is read-only.
- It does not import or modify `main_server`.
- It does not use Redis.
