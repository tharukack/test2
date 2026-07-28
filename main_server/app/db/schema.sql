CREATE EXTENSION IF NOT EXISTS vector;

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

CREATE TABLE IF NOT EXISTS semantic_response_cache (
  cache_id               UUID PRIMARY KEY,
  normalized_query       TEXT NOT NULL,
  normalized_query_hash  TEXT NOT NULL,
  final_response_text    TEXT NOT NULL,
  combinable_answer      TEXT,
  embedding              vector(1024) NOT NULL,
  intent                 TEXT NOT NULL,
  category               TEXT NOT NULL,
  subcategory            TEXT NOT NULL DEFAULT '',
  kb_item_ids            JSONB,
  embedding_model        TEXT NOT NULL,
  cache_version          TEXT NOT NULL,
  prompt_version         TEXT NOT NULL,
  kb_version             TEXT NOT NULL,
  active                 BOOLEAN NOT NULL DEFAULT TRUE,
  expires_at             TIMESTAMPTZ NOT NULL,
  hit_count              INTEGER NOT NULL DEFAULT 0,
  last_hit_at            TIMESTAMPTZ,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at             TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS small_talk_response_cache (
  cache_id               UUID PRIMARY KEY,
  query_text             TEXT NOT NULL,
  normalized_query       TEXT NOT NULL,
  normalized_query_hash  TEXT NOT NULL,
  response_text          TEXT NOT NULL,
  embedding              vector(1024) NOT NULL,
  small_talk_type        TEXT NOT NULL,
  intent                 TEXT NOT NULL,
  category               TEXT NOT NULL,
  subcategory            TEXT NOT NULL DEFAULT '',
  embedding_model        TEXT NOT NULL,
  cache_version          TEXT NOT NULL,
  prompt_version         TEXT NOT NULL,
  active                 BOOLEAN NOT NULL DEFAULT TRUE,
  expires_at             TIMESTAMPTZ NOT NULL,
  hit_count              INTEGER NOT NULL DEFAULT 0,
  last_hit_at            TIMESTAMPTZ,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at             TIMESTAMPTZ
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
  clean_retry          BOOLEAN NOT NULL DEFAULT FALSE,
  clean_repaired       BOOLEAN NOT NULL DEFAULT FALSE,
  clean_reask          BOOLEAN NOT NULL DEFAULT FALSE,
  kb_item_ids          JSONB,
  calming_response     TEXT,
  small_talk_response  TEXT,
  final_response_text  TEXT,
  response_source      TEXT,
  semantic_cache_hit   BOOLEAN NOT NULL DEFAULT FALSE,
  semantic_cache_id    UUID REFERENCES semantic_response_cache(cache_id) ON DELETE SET NULL,
  semantic_cache_score DOUBLE PRECISION,
  semantic_cache_mode  TEXT,
  semantic_cache_ids   JSONB,
  semantic_cache_combiner_model TEXT,
  small_talk_cache_hit   BOOLEAN NOT NULL DEFAULT FALSE,
  small_talk_cache_id    UUID REFERENCES small_talk_response_cache(cache_id) ON DELETE SET NULL,
  small_talk_cache_score DOUBLE PRECISION,
  openai_prompt_tokens   INTEGER NOT NULL DEFAULT 0,
  openai_completion_tokens INTEGER NOT NULL DEFAULT 0,
  openai_total_tokens    INTEGER NOT NULL DEFAULT 0,
  openai_cached_prompt_tokens INTEGER NOT NULL DEFAULT 0,
  openai_uncached_prompt_tokens INTEGER NOT NULL DEFAULT 0,
  openai_reasoning_tokens INTEGER NOT NULL DEFAULT 0,
  openai_token_usage     JSONB,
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

CREATE TABLE IF NOT EXISTS voice_feed_entries (
  entry_id            UUID PRIMARY KEY,
  voice_feed_id       TEXT NOT NULL,
  request_id          TEXT NOT NULL,
  transcription       TEXT NOT NULL,
  client_timestamp_ms BIGINT,
  received_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  transcribed_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT uq_voice_feed_entries_feed_request UNIQUE (voice_feed_id, request_id)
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

CREATE INDEX IF NOT EXISTS idx_semantic_response_cache_lookup_meta
  ON semantic_response_cache (
    intent,
    category,
    subcategory,
    embedding_model,
    cache_version,
    prompt_version,
    kb_version
  );

CREATE INDEX IF NOT EXISTS idx_semantic_response_cache_active_expiry
  ON semantic_response_cache (active, expires_at);

CREATE UNIQUE INDEX IF NOT EXISTS uq_semantic_response_cache_identity
  ON semantic_response_cache (
    normalized_query_hash,
    intent,
    category,
    subcategory,
    embedding_model,
    cache_version,
    prompt_version,
    kb_version
  );

CREATE INDEX IF NOT EXISTS idx_semantic_response_cache_embedding
  ON semantic_response_cache
  USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS idx_small_talk_response_cache_lookup_meta
  ON small_talk_response_cache (
    small_talk_type,
    embedding_model,
    cache_version,
    prompt_version
  );

CREATE INDEX IF NOT EXISTS idx_small_talk_response_cache_active_expiry
  ON small_talk_response_cache (active, expires_at);

CREATE UNIQUE INDEX IF NOT EXISTS uq_small_talk_response_cache_identity
  ON small_talk_response_cache (
    normalized_query_hash,
    small_talk_type,
    embedding_model,
    cache_version,
    prompt_version
  );

CREATE INDEX IF NOT EXISTS idx_small_talk_response_cache_embedding
  ON small_talk_response_cache
  USING hnsw (embedding vector_cosine_ops);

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

CREATE INDEX IF NOT EXISTS idx_voice_feed_entries_feed_time
  ON voice_feed_entries (voice_feed_id, received_at DESC);
