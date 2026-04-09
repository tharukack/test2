
CREATE TABLE IF NOT EXISTS conversation_sessions (
  session_id     UUID PRIMARY KEY,
  patient_id     TEXT NOT NULL,
  device_id      TEXT,
  started_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ended_at       TIMESTAMPTZ,
  status         TEXT NOT NULL DEFAULT 'active',
  app_version    TEXT,
  model_name     TEXT
);

CREATE TABLE IF NOT EXISTS conversation_turns (
  turn_id              UUID PRIMARY KEY,
  session_id           UUID NOT NULL REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
  request_id           TEXT NOT NULL,
  patient_id           TEXT NOT NULL,
  raw_query            TEXT NOT NULL,
  cleaned_queries      JSONB,
  normalized_queries   JSONB,
  classification       JSONB,
  is_small_talk        BOOLEAN NOT NULL DEFAULT FALSE,
  needs_web_search     BOOLEAN NOT NULL DEFAULT FALSE,
  kb_item_ids          JSONB,
  calming_response     TEXT,
  small_talk_response  TEXT,
  final_response_text  TEXT,
  status               TEXT NOT NULL DEFAULT 'started',
  created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at           TIMESTAMPTZ,
  completed_at         TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS conversation_messages (
  message_id     UUID PRIMARY KEY,
  session_id     UUID NOT NULL REFERENCES conversation_sessions(session_id) ON DELETE CASCADE,
  turn_id        UUID REFERENCES conversation_turns(turn_id) ON DELETE SET NULL,
  patient_id     TEXT NOT NULL,
  role           TEXT NOT NULL,
  text           TEXT NOT NULL,
  synced_with_hb BOOLEAN NOT NULL DEFAULT FALSE,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS user_data (
  patient_id           TEXT PRIMARY KEY,
  first_name           TEXT,
  last_name            TEXT,
  enrollment_end_date  TEXT,
  mobile_os            TEXT,
  app_version          TEXT,
  mobile_os_version    TEXT,
  updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_conversation_sessions_patient_time
  ON conversation_sessions (patient_id, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_conversation_turns_patient_time
  ON conversation_turns (patient_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_conversation_turns_session_time
  ON conversation_turns (session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_conversation_turns_request
  ON conversation_turns (request_id);

CREATE INDEX IF NOT EXISTS idx_conversation_messages_session_time
  ON conversation_messages (session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_conversation_messages_turn
  ON conversation_messages (turn_id);
