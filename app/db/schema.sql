
-- root turn
CREATE TABLE IF NOT EXISTS conversation_turns (
  turn_id           UUID PRIMARY KEY,
  request_id        TEXT NOT NULL,
  patient_id        TEXT NOT NULL,
  device_id         TEXT,
  session_id        TEXT,

  raw_query         TEXT NOT NULL,
  cleaned_queries    JSONB,
  normalized_queries JSONB,

  is_small_talk     BOOLEAN DEFAULT FALSE,
  needs_web_search  BOOLEAN DEFAULT FALSE,

  classification    JSONB,
  calming_response  TEXT,
  small_talk_response TEXT,
  llm_response      TEXT,


  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ
);

-- normalized queries
CREATE TABLE IF NOT EXISTS normalized_queries (
  norm_id     UUID PRIMARY KEY,
  turn_id     UUID NOT NULL REFERENCES conversation_turns(turn_id) ON DELETE CASCADE,
  norm_text   TEXT NOT NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- kb search runs
CREATE TABLE IF NOT EXISTS kb_search_runs (
  search_id     UUID PRIMARY KEY,
  turn_id       UUID NOT NULL REFERENCES conversation_turns(turn_id) ON DELETE CASCADE,
  norm_id       UUID REFERENCES normalized_queries(norm_id) ON DELETE CASCADE,

  query_text    TEXT NOT NULL,
  results_ids       JSONB,
  results_questions       JSONB,
  results_scores       JSONB,

  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);



-- helpful indexes (optional but good)
CREATE INDEX IF NOT EXISTS idx_turn_patient_time
  ON conversation_turns (patient_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_norm_turn
  ON normalized_queries (turn_id);

CREATE INDEX IF NOT EXISTS idx_search_turn
  ON kb_search_runs (turn_id);

CREATE INDEX IF NOT EXISTS idx_search_norm
  ON kb_search_runs (norm_id);