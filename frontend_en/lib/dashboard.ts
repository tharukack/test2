import { getDb } from "@/lib/db";
import { getHindsightTokenUsage } from "@/lib/hindsight-metrics";
import {
  ChatsFilterOptions,
  DashboardFilters,
  DashboardOverview,
  InsightsPayload,
  ManualEndSessionResult,
  OpenAITokenUsageEntry,
  SessionDetail,
  SessionListItem,
  SessionListResult,
  SummaryMetrics,
  UserListItem,
} from "@/lib/types";

type SqlParts = {
  whereSql: string;
  params: unknown[];
};

const USER_DISPLAY_SQL = `COALESCE(NULLIF(BTRIM(CONCAT_WS(' ', ud.first_name, ud.last_name)), ''), s.patient_id)`;
const USER_DISPLAY_AGG_SQL = `MAX(${USER_DISPLAY_SQL})`;
const MANUAL_END_ELIGIBILITY_MS = 48 * 60 * 60 * 1000;
const MANUAL_END_ELIGIBLE_SQL = `(s.ended_at IS NULL AND s.started_at <= NOW() - INTERVAL '48 hours')`;
const TIME_RANGE_INTERVALS: Partial<Record<DashboardFilters["timeRange"], string>> = {
  last_hour: "1 hour",
  last_3_hours: "3 hours",
  last_6_hours: "6 hours",
  last_12_hours: "12 hours",
  last_day: "1 day",
  last_3_days: "3 days",
  last_week: "7 days",
  last_two_weeks: "14 days",
  last_month: "1 month",
  last_three_months: "3 months",
  last_year: "1 year",
};

function buildSessionFilters(filters: DashboardFilters): SqlParts {
  const conditions: string[] = [];
  const params: unknown[] = [];
  let index = 1;

  const relativeInterval = TIME_RANGE_INTERVALS[filters.timeRange];
  if (relativeInterval) {
    conditions.push(`s.started_at >= NOW() - $${index++}::interval`);
    params.push(relativeInterval);
    conditions.push("s.started_at <= NOW()");
  } else {
    conditions.push(`s.started_at >= $${index++}::date`);
    params.push(filters.from);
    conditions.push(`s.started_at < ($${index++}::date + interval '1 day')`);
    params.push(filters.to);
  }

  if (filters.patientId) {
    conditions.push(`s.patient_id ILIKE $${index++}`);
    params.push(`%${filters.patientId}%`);
  }

  if (filters.sessionId) {
    conditions.push(`s.session_id::text ILIKE $${index++}`);
    params.push(`%${filters.sessionId}%`);
  }

  if (filters.deviceId) {
    conditions.push(`COALESCE(s.device_id, '') ILIKE $${index++}`);
    params.push(`%${filters.deviceId}%`);
  }

  if (filters.status) {
    conditions.push(`s.status = $${index++}`);
    params.push(filters.status);
  }

  if (filters.isSmallTalk) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        WHERE t.session_id = s.session_id
          AND t.is_small_talk = $${index++}
      )
    `);
    params.push(filters.isSmallTalk === "true");
  }

  if (filters.needsWebSearch) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        WHERE t.session_id = s.session_id
          AND t.needs_web_search = $${index++}
      )
    `);
    params.push(filters.needsWebSearch === "true");
  }

  if (filters.syncedWithHb) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_messages m
        WHERE m.session_id = s.session_id
          AND m.synced_with_hb = $${index++}
      )
    `);
    params.push(filters.syncedWithHb === "true");
  }

  if (filters.intent) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(t.classification, '[]'::jsonb)) item
        WHERE t.session_id = s.session_id
          AND COALESCE(item->>'intent', '') ILIKE $${index++}
      )
    `);
    params.push(`%${filters.intent}%`);
  }

  if (filters.category) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(t.classification, '[]'::jsonb)) item
        WHERE t.session_id = s.session_id
          AND COALESCE(item->>'category', '') ILIKE $${index++}
      )
    `);
    params.push(`%${filters.category}%`);
  }

  if (filters.subcategory) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(t.classification, '[]'::jsonb)) item
        WHERE t.session_id = s.session_id
          AND COALESCE(item->>'subcategory', '') ILIKE $${index++}
      )
    `);
    params.push(`%${filters.subcategory}%`);
  }

  if (filters.responseSource) {
    conditions.push(`
      EXISTS (
        SELECT 1
        FROM conversation_turns t
        WHERE t.session_id = s.session_id
          AND COALESCE(t.response_source, '') ILIKE $${index++}
      )
    `);
    params.push(`%${filters.responseSource}%`);
  }

  return {
    whereSql: conditions.length ? `WHERE ${conditions.join(" AND ")}` : "",
    params,
  };
}

function mapSessionRow(row: Record<string, unknown>): SessionListItem {
  const startedAt = String(row.started_at);
  const endedAt = row.ended_at ? String(row.ended_at) : null;
  const startedAtMs = Date.parse(startedAt);
  const canEndManually =
    typeof row.can_end_manually === "boolean"
      ? row.can_end_manually
      : !endedAt && !Number.isNaN(startedAtMs) && Date.now() - startedAtMs >= MANUAL_END_ELIGIBILITY_MS;

  return {
    sessionId: String(row.session_id),
    patientId: String(row.patient_id),
    userDisplayName: String(row.user_display_name ?? row.patient_id),
    deviceId: row.device_id ? String(row.device_id) : null,
    startedAt,
    endedAt,
    status: String(row.status),
    durationSeconds: Number(row.duration_seconds ?? 0),
    turnCount: Number(row.turn_count ?? 0),
    messageCount: Number(row.message_count ?? 0),
    lastMessageAt: row.last_message_at ? String(row.last_message_at) : null,
    smallTalkTurns: Number(row.small_talk_turns ?? 0),
    webSearchTurns: Number(row.web_search_turns ?? 0),
    semanticCacheTurns: Number(row.semantic_cache_turns ?? 0),
    smallTalkCacheTurns: Number(row.small_talk_cache_turns ?? 0),
    canEndManually,
  };
}

function safeRate(numerator: number, denominator: number): number {
  if (!denominator) {
    return 0;
  }
  return (numerator / denominator) * 100;
}

function normalizeSeriesRows(rows: Array<Record<string, unknown>>) {
  return rows.map((row) => ({
    day: String(row.day),
    value: Number(row.value),
  }));
}

function countTopValues<T extends { label: string; value: number }>(items: T[]) {
  return items.sort((a, b) => b.value - a.value).slice(0, 8);
}

function mapMessageRow(row: Record<string, unknown>): SessionDetail["messages"][number] {
  return {
    messageId: String(row.message_id),
    turnId: row.turn_id ? String(row.turn_id) : null,
    patientId: String(row.patient_id),
    role: String(row.role),
    text: String(row.text),
    syncedWithHb: Boolean(row.synced_with_hb),
    createdAt: String(row.created_at),
  };
}

function mapTurnRow(row: Record<string, unknown>): SessionDetail["turns"][number] {
  const openaiTokenUsage: OpenAITokenUsageEntry[] = Array.isArray(row.openai_token_usage)
    ? row.openai_token_usage.map((entry) => {
        // Early Realtime turns stored the provider's usage object directly.
        if (typeof entry.input_tokens !== "number") return entry;
        const input = entry.input_tokens;
        const cached = entry.input_token_details?.cached_tokens ?? 0;
        const output = entry.output_tokens ?? 0;
        return {
          phase: "realtime_response",
          model: "",
          prompt_cache_key: "",
          prompt_tokens: input,
          cached_prompt_tokens: cached,
          uncached_prompt_tokens: Math.max(0, input - cached),
          completion_tokens: output,
          total_tokens: entry.total_tokens ?? input + output,
          reasoning_tokens: entry.output_token_details?.reasoning_tokens ?? 0,
          accepted_prediction_tokens: 0,
          rejected_prediction_tokens: 0,
        };
      })
    : [];

  return {
    turnId: String(row.turn_id),
    requestId: String(row.request_id),
    patientId: String(row.patient_id),
    rawQuery: String(row.raw_query),
    cleanedQueries: (row.cleaned_queries as string[] | null) ?? null,
    normalizedQueries: (row.normalized_queries as string[] | null) ?? null,
    classification: (row.classification as SessionDetail["turns"][number]["classification"]) ?? null,
    isSmallTalk: Boolean(row.is_small_talk),
    needsWebSearch: Boolean(row.needs_web_search),
    kbItemIds: (row.kb_item_ids as string[] | null) ?? null,
    calmingResponse: row.calming_response ? String(row.calming_response) : null,
    smallTalkResponse: row.small_talk_response ? String(row.small_talk_response) : null,
    finalResponseText: row.final_response_text ? String(row.final_response_text) : null,
    responseSource: row.response_source ? String(row.response_source) : null,
    cleanRetry: Boolean(row.clean_retry),
    cleanRepaired: Boolean(row.clean_repaired),
    cleanReask: Boolean(row.clean_reask),
    semanticCacheHit: Boolean(row.semantic_cache_hit),
    semanticCacheScore: row.semantic_cache_score == null ? null : Number(row.semantic_cache_score),
    semanticCacheMode: row.semantic_cache_mode ? String(row.semantic_cache_mode) : null,
    semanticCacheIds: Array.isArray(row.semantic_cache_ids) ? row.semantic_cache_ids.map(String) : null,
    semanticCacheCombinerModel: row.semantic_cache_combiner_model ? String(row.semantic_cache_combiner_model) : null,
    smallTalkCacheHit: Boolean(row.small_talk_cache_hit),
    smallTalkCacheScore: row.small_talk_cache_score == null ? null : Number(row.small_talk_cache_score),
    openaiPromptTokens: Number(row.openai_prompt_tokens ?? 0),
    openaiCompletionTokens: Number(row.openai_completion_tokens ?? 0),
    openaiTotalTokens: Number(row.openai_total_tokens ?? 0),
    openaiCachedPromptTokens: Number(row.openai_cached_prompt_tokens ?? 0),
    openaiUncachedPromptTokens: Number(row.openai_uncached_prompt_tokens ?? 0),
    openaiReasoningTokens: Number(row.openai_reasoning_tokens ?? 0),
    openaiTokenUsage,
    status: String(row.status),
    createdAt: String(row.created_at),
    updatedAt: row.updated_at ? String(row.updated_at) : null,
    completedAt: row.completed_at ? String(row.completed_at) : null,
    durationSeconds: row.duration_seconds === null ? null : Number(row.duration_seconds),
  };
}

function buildSessionInsights(
  messages: SessionDetail["messages"],
  turns: SessionDetail["turns"],
): SessionDetail["insights"] {
  const messageRoleMap = new Map<string, number>();
  for (const message of messages) {
    messageRoleMap.set(message.role, (messageRoleMap.get(message.role) ?? 0) + 1);
  }

  const intentMap = new Map<string, number>();
  const categoryMap = new Map<string, number>();
  const subcategoryMap = new Map<string, number>();
  const responseSourceMap = new Map<string, number>();

  for (const turn of turns) {
    const source = turn.responseSource || "unknown";
    responseSourceMap.set(source, (responseSourceMap.get(source) ?? 0) + 1);

    for (const item of turn.classification ?? []) {
      intentMap.set(item.intent, (intentMap.get(item.intent) ?? 0) + 1);
      categoryMap.set(item.category, (categoryMap.get(item.category) ?? 0) + 1);
      subcategoryMap.set(item.subcategory, (subcategoryMap.get(item.subcategory) ?? 0) + 1);
    }
  }

  return {
    messageRoleCounts: countTopValues(Array.from(messageRoleMap.entries()).map(([label, value]) => ({ label, value }))),
    intentCounts: countTopValues(Array.from(intentMap.entries()).map(([label, value]) => ({ label, value }))),
    categoryCounts: countTopValues(Array.from(categoryMap.entries()).map(([label, value]) => ({ label, value }))),
    subcategoryCounts: countTopValues(Array.from(subcategoryMap.entries()).map(([label, value]) => ({ label, value }))),
    responseSourceCounts: countTopValues(
      Array.from(responseSourceMap.entries()).map(([label, value]) => ({ label, value })),
    ),
    kbHitRate: safeRate(turns.filter((turn) => (turn.kbItemIds?.length ?? 0) > 0).length, turns.length),
    webSearchRate: safeRate(turns.filter((turn) => turn.needsWebSearch).length, turns.length),
    smallTalkRate: safeRate(turns.filter((turn) => turn.isSmallTalk).length, turns.length),
    semanticCacheRate: safeRate(turns.filter((turn) => turn.semanticCacheHit).length, turns.length),
    smallTalkCacheRate: safeRate(turns.filter((turn) => turn.smallTalkCacheHit).length, turns.length),
  };
}

function buildSessionDetail(
  sessionRow: Record<string, unknown>,
  messages: SessionDetail["messages"],
  turns: SessionDetail["turns"],
): SessionDetail {
  return {
    session: mapSessionRow(sessionRow),
    messages,
    turns,
    insights: buildSessionInsights(messages, turns),
  };
}

async function getTrendSeries(
  table: "conversation_sessions" | "conversation_turns" | "conversation_messages",
  dateColumn: "started_at" | "created_at",
  filters: DashboardFilters,
  options?: { completedTurnsOnly?: boolean },
) {
  const db = getDb();

  if (table === "conversation_sessions") {
    const { whereSql, params } = buildSessionFilters(filters);
    const result = await db.query(
      `
        SELECT to_char(date_trunc('day', s.${dateColumn}), 'YYYY-MM-DD') AS day, COUNT(*)::int AS value
        FROM ${table} s
        ${whereSql}
        GROUP BY 1
        ORDER BY 1
      `,
      params,
    );
    return normalizeSeriesRows(result.rows);
  }

  const { whereSql, params } = buildSessionFilters(filters);
  const alias = table === "conversation_turns" ? "t" : "m";
  const joinTable = table === "conversation_turns" ? "conversation_turns" : "conversation_messages";

  const result = await db.query(
    `
      SELECT to_char(date_trunc('day', ${alias}.${dateColumn}), 'YYYY-MM-DD') AS day, COUNT(*)::int AS value
      FROM ${joinTable} ${alias}
      INNER JOIN conversation_sessions s ON s.session_id = ${alias}.session_id
      ${whereSql}
      ${table === "conversation_turns" && options?.completedTurnsOnly ? "AND t.final_response_text IS NOT NULL" : ""}
      GROUP BY 1
      ORDER BY 1
    `,
    params,
  );

  return normalizeSeriesRows(result.rows);
}

export async function getSummary(filters: DashboardFilters): Promise<SummaryMetrics> {
  const db = getDb();
  const { whereSql, params } = buildSessionFilters(filters);

  const summaryResult = await db.query(
    `
      WITH filtered_sessions AS (
        SELECT s.*
        FROM conversation_sessions s
        ${whereSql}
      ),
      filtered_turns AS (
        SELECT t.*
        FROM conversation_turns t
        INNER JOIN filtered_sessions s ON s.session_id = t.session_id
      ),
      filtered_messages AS (
        SELECT m.*
        FROM conversation_messages m
        INNER JOIN filtered_sessions s ON s.session_id = m.session_id
      )
      SELECT
        (SELECT COUNT(*)::int FROM filtered_sessions) AS total_sessions,
        (SELECT COUNT(*)::int FROM filtered_sessions WHERE ended_at IS NULL OR status = 'active') AS open_sessions,
        (SELECT COUNT(*)::int FROM filtered_sessions WHERE ended_at IS NOT NULL AND status <> 'active') AS ended_sessions,
        (SELECT COUNT(*)::int FROM filtered_turns) AS total_turns,
        (SELECT COUNT(*)::int FROM filtered_messages) AS total_messages,
        (SELECT COUNT(DISTINCT patient_id)::int FROM filtered_sessions) AS distinct_patients,
        (SELECT COUNT(*)::int FROM filtered_turns WHERE is_small_talk = TRUE) AS small_talk_turns,
        (SELECT COUNT(*)::int FROM filtered_turns WHERE needs_web_search = TRUE) AS web_search_turns,
        (SELECT COUNT(*)::int FROM filtered_messages WHERE synced_with_hb = TRUE) AS synced_messages,
        COALESCE((
          SELECT AVG(EXTRACT(EPOCH FROM (ended_at - started_at)))
          FROM filtered_sessions
          WHERE ended_at IS NOT NULL
        ), 0)::float AS avg_session_duration_seconds,
        COALESCE((
          SELECT COUNT(*)::float / NULLIF((SELECT COUNT(*) FROM filtered_sessions), 0)
          FROM filtered_turns
        ), 0)::float AS avg_turns_per_session
    `,
    params,
  );

  const row = summaryResult.rows[0];
  const [sessions, turns, messages] = await Promise.all([
    getTrendSeries("conversation_sessions", "started_at", filters),
    getTrendSeries("conversation_turns", "created_at", filters),
    getTrendSeries("conversation_messages", "created_at", filters),
  ]);

  return {
    totals: {
      totalSessions: Number(row.total_sessions),
      openSessions: Number(row.open_sessions),
      endedSessions: Number(row.ended_sessions),
      totalTurns: Number(row.total_turns),
      totalMessages: Number(row.total_messages),
      distinctPatients: Number(row.distinct_patients),
      smallTalkTurns: Number(row.small_talk_turns),
      webSearchTurns: Number(row.web_search_turns),
      syncedMessages: Number(row.synced_messages),
      avgSessionDurationSeconds: Number(row.avg_session_duration_seconds),
      avgTurnsPerSession: Number(row.avg_turns_per_session),
    },
    trends: {
      sessions,
      turns,
      messages,
    },
  };
}

export async function getConversations(filters: DashboardFilters): Promise<SessionListResult> {
  const db = getDb();
  const { whereSql, params } = buildSessionFilters(filters);
  const offset = (filters.page - 1) * filters.pageSize;
  const sortField = {
    started_at: "s.started_at",
    ended_at: "s.ended_at",
    patient_id: "s.patient_id",
    status: "s.status",
  }[filters.sortBy];

  const countResult = await db.query(
    `
      SELECT COUNT(*)::int AS total
      FROM conversation_sessions s
      ${whereSql}
    `,
    params,
  );

  const rowsResult = await db.query(
    `
      SELECT
        s.session_id,
        s.patient_id,
        ${USER_DISPLAY_AGG_SQL} AS user_display_name,
        s.device_id,
        s.started_at,
        s.ended_at,
        s.status,
        ${MANUAL_END_ELIGIBLE_SQL} AS can_end_manually,
        COALESCE(EXTRACT(EPOCH FROM (COALESCE(s.ended_at, NOW()) - s.started_at)), 0)::float AS duration_seconds,
        COUNT(DISTINCT t.turn_id)::int AS turn_count,
        COUNT(DISTINCT m.message_id)::int AS message_count,
        MAX(m.created_at) AS last_message_at,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.is_small_talk = TRUE)::int AS small_talk_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.needs_web_search = TRUE)::int AS web_search_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.semantic_cache_hit = TRUE)::int AS semantic_cache_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.small_talk_cache_hit = TRUE)::int AS small_talk_cache_turns
      FROM conversation_sessions s
      LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
      LEFT JOIN conversation_turns t ON t.session_id = s.session_id
      LEFT JOIN conversation_messages m ON m.session_id = s.session_id
      ${whereSql}
      GROUP BY s.session_id
      ORDER BY ${sortField} ${filters.sortDir.toUpperCase()}, s.started_at DESC
      LIMIT $${params.length + 1}
      OFFSET $${params.length + 2}
    `,
    [...params, filters.pageSize, offset],
  );

  const total = Number(countResult.rows[0]?.total ?? 0);

  return {
    items: rowsResult.rows.map((row) => mapSessionRow(row)),
    total,
    page: filters.page,
    pageSize: filters.pageSize,
    totalPages: Math.max(1, Math.ceil(total / filters.pageSize)),
  };
}

export async function getConversationDetail(sessionId: string): Promise<SessionDetail | null> {
  const db = getDb();
  const sessionResult = await db.query(
    `
      SELECT
        s.session_id,
        s.patient_id,
        ${USER_DISPLAY_AGG_SQL} AS user_display_name,
        s.device_id,
        s.started_at,
        s.ended_at,
        s.status,
        ${MANUAL_END_ELIGIBLE_SQL} AS can_end_manually,
        COALESCE(EXTRACT(EPOCH FROM (COALESCE(s.ended_at, NOW()) - s.started_at)), 0)::float AS duration_seconds,
        COUNT(DISTINCT t.turn_id)::int AS turn_count,
        COUNT(DISTINCT m.message_id)::int AS message_count,
        MAX(m.created_at) AS last_message_at,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.is_small_talk = TRUE)::int AS small_talk_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.needs_web_search = TRUE)::int AS web_search_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.semantic_cache_hit = TRUE)::int AS semantic_cache_turns,
        COUNT(DISTINCT t.turn_id) FILTER (WHERE t.small_talk_cache_hit = TRUE)::int AS small_talk_cache_turns
      FROM conversation_sessions s
      LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
      LEFT JOIN conversation_turns t ON t.session_id = s.session_id
      LEFT JOIN conversation_messages m ON m.session_id = s.session_id
      WHERE s.session_id = $1::uuid
      GROUP BY s.session_id
    `,
    [sessionId],
  );

  const sessionRow = sessionResult.rows[0];
  if (!sessionRow) {
    return null;
  }

  const [messagesResult, turnsResult] = await Promise.all([
    db.query(
      `
        SELECT
          message_id,
          turn_id,
          patient_id,
          role,
          text,
          synced_with_hb,
          created_at
        FROM conversation_messages
        WHERE session_id = $1::uuid
        ORDER BY
          created_at ASC,
          CASE role
            WHEN 'user' THEN 0
            WHEN 'assistant' THEN 1
            ELSE 2
          END ASC,
          message_id ASC
      `,
      [sessionId],
    ),
    db.query(
      `
        SELECT
          turn_id,
          request_id,
          patient_id,
          raw_query,
          cleaned_queries,
          normalized_queries,
          classification,
          is_small_talk,
          needs_web_search,
          kb_item_ids,
          calming_response,
          small_talk_response,
          final_response_text,
          response_source,
          clean_retry,
          clean_repaired,
          clean_reask,
          semantic_cache_hit,
          semantic_cache_score,
          semantic_cache_mode,
          semantic_cache_ids,
          semantic_cache_combiner_model,
          small_talk_cache_hit,
          small_talk_cache_score,
          openai_prompt_tokens,
          openai_completion_tokens,
          openai_total_tokens,
          openai_cached_prompt_tokens,
          openai_uncached_prompt_tokens,
          openai_reasoning_tokens,
          openai_token_usage,
          status,
          created_at,
          updated_at,
          completed_at,
          CASE
            WHEN completed_at IS NULL THEN NULL
            ELSE EXTRACT(EPOCH FROM (completed_at - created_at))
          END::float AS duration_seconds
        FROM conversation_turns
        WHERE session_id = $1::uuid
        ORDER BY created_at ASC
      `,
      [sessionId],
    ),
  ]);

  const messages = messagesResult.rows.map(mapMessageRow);
  const turns = turnsResult.rows.map(mapTurnRow);

  return buildSessionDetail(sessionRow, messages, turns);
}

export async function getConversationDetails(sessionIds: string[]): Promise<SessionDetail[]> {
  const uniqueSessionIds = Array.from(new Set(sessionIds.filter(Boolean)));
  if (uniqueSessionIds.length === 0) {
    return [];
  }

  const db = getDb();
  const [sessionsResult, messagesResult, turnsResult] = await Promise.all([
    db.query(
      `
        SELECT
          s.session_id,
          s.patient_id,
          ${USER_DISPLAY_AGG_SQL} AS user_display_name,
          s.device_id,
          s.started_at,
          s.ended_at,
          s.status,
          ${MANUAL_END_ELIGIBLE_SQL} AS can_end_manually,
          COALESCE(EXTRACT(EPOCH FROM (COALESCE(s.ended_at, NOW()) - s.started_at)), 0)::float AS duration_seconds,
          COUNT(DISTINCT t.turn_id)::int AS turn_count,
          COUNT(DISTINCT m.message_id)::int AS message_count,
          MAX(m.created_at) AS last_message_at,
          COUNT(DISTINCT t.turn_id) FILTER (WHERE t.is_small_talk = TRUE)::int AS small_talk_turns,
          COUNT(DISTINCT t.turn_id) FILTER (WHERE t.needs_web_search = TRUE)::int AS web_search_turns,
          COUNT(DISTINCT t.turn_id) FILTER (WHERE t.semantic_cache_hit = TRUE)::int AS semantic_cache_turns,
          COUNT(DISTINCT t.turn_id) FILTER (WHERE t.small_talk_cache_hit = TRUE)::int AS small_talk_cache_turns
        FROM conversation_sessions s
        LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
        LEFT JOIN conversation_turns t ON t.session_id = s.session_id
        LEFT JOIN conversation_messages m ON m.session_id = s.session_id
        WHERE s.session_id = ANY($1::uuid[])
        GROUP BY s.session_id
      `,
      [uniqueSessionIds],
    ),
    db.query(
      `
        SELECT
          session_id,
          message_id,
          turn_id,
          patient_id,
          role,
          text,
          synced_with_hb,
          created_at
        FROM conversation_messages
        WHERE session_id = ANY($1::uuid[])
        ORDER BY
          session_id ASC,
          created_at ASC,
          CASE role
            WHEN 'user' THEN 0
            WHEN 'assistant' THEN 1
            ELSE 2
          END ASC,
          message_id ASC
      `,
      [uniqueSessionIds],
    ),
    db.query(
      `
        SELECT
          session_id,
          turn_id,
          request_id,
          patient_id,
          raw_query,
          cleaned_queries,
          normalized_queries,
          classification,
          is_small_talk,
          needs_web_search,
          kb_item_ids,
          calming_response,
          small_talk_response,
          final_response_text,
          response_source,
          clean_retry,
          clean_repaired,
          clean_reask,
          semantic_cache_hit,
          semantic_cache_score,
          semantic_cache_mode,
          semantic_cache_ids,
          semantic_cache_combiner_model,
          small_talk_cache_hit,
          small_talk_cache_score,
          openai_prompt_tokens,
          openai_completion_tokens,
          openai_total_tokens,
          openai_cached_prompt_tokens,
          openai_uncached_prompt_tokens,
          openai_reasoning_tokens,
          openai_token_usage,
          status,
          created_at,
          updated_at,
          completed_at,
          CASE
            WHEN completed_at IS NULL THEN NULL
            ELSE EXTRACT(EPOCH FROM (completed_at - created_at))
          END::float AS duration_seconds
        FROM conversation_turns
        WHERE session_id = ANY($1::uuid[])
        ORDER BY session_id ASC, created_at ASC
      `,
      [uniqueSessionIds],
    ),
  ]);

  const messagesBySession = new Map<string, SessionDetail["messages"]>();
  for (const row of messagesResult.rows) {
    const sessionId = String(row.session_id);
    const messages = messagesBySession.get(sessionId) ?? [];
    messages.push(mapMessageRow(row));
    messagesBySession.set(sessionId, messages);
  }

  const turnsBySession = new Map<string, SessionDetail["turns"]>();
  for (const row of turnsResult.rows) {
    const sessionId = String(row.session_id);
    const turns = turnsBySession.get(sessionId) ?? [];
    turns.push(mapTurnRow(row));
    turnsBySession.set(sessionId, turns);
  }

  const detailsBySession = new Map<string, SessionDetail>();
  for (const row of sessionsResult.rows) {
    const sessionId = String(row.session_id);
    detailsBySession.set(
      sessionId,
      buildSessionDetail(row, messagesBySession.get(sessionId) ?? [], turnsBySession.get(sessionId) ?? []),
    );
  }

  return sessionIds.flatMap((sessionId) => {
    const detail = detailsBySession.get(sessionId);
    return detail ? [detail] : [];
  });
}

export async function endConversationSessionManually(sessionId: string): Promise<ManualEndSessionResult> {
  const db = getDb();
  const updateResult = await db.query(
    `
      UPDATE conversation_sessions s
      SET
        status = 'ended',
        ended_at = NOW()
      WHERE s.session_id = $1::uuid
        AND s.ended_at IS NULL
        AND s.started_at <= NOW() - INTERVAL '48 hours'
      RETURNING
        s.session_id,
        s.patient_id,
        NULL::text AS user_display_name,
        s.device_id,
        s.started_at,
        s.ended_at,
        s.status,
        FALSE AS can_end_manually,
        COALESCE(EXTRACT(EPOCH FROM (s.ended_at - s.started_at)), 0)::float AS duration_seconds,
        0::int AS turn_count,
        0::int AS message_count,
        NULL::timestamptz AS last_message_at,
        0::int AS small_talk_turns,
        0::int AS web_search_turns,
        0::int AS semantic_cache_turns,
        0::int AS small_talk_cache_turns
    `,
    [sessionId],
  );

  const updatedRow = updateResult.rows[0];
  if (updatedRow) {
    return { status: "ended", session: mapSessionRow(updatedRow) };
  }

  const sessionResult = await db.query(
    `
      SELECT
        session_id,
        started_at,
        ended_at
      FROM conversation_sessions
      WHERE session_id = $1::uuid
    `,
    [sessionId],
  );

  const existing = sessionResult.rows[0];
  if (!existing) {
    return { status: "not_found" };
  }

  if (existing.ended_at) {
    return { status: "already_ended" };
  }

  return { status: "too_new" };
}

export async function getInsights(filters: DashboardFilters): Promise<InsightsPayload> {
  const db = getDb();
  const { whereSql, params } = buildSessionFilters(filters);

  const [sessionStatusResult, messageRoleResult, classificationResult, responseSourceResult, rateResult] = await Promise.all([
    db.query(
      `
        SELECT s.status AS label, COUNT(*)::int AS value
        FROM conversation_sessions s
        ${whereSql}
        GROUP BY s.status
        ORDER BY value DESC, label ASC
      `,
      params,
    ),
    db.query(
      `
        SELECT m.role AS label, COUNT(*)::int AS value
        FROM conversation_messages m
        INNER JOIN conversation_sessions s ON s.session_id = m.session_id
        ${whereSql}
        GROUP BY m.role
        ORDER BY value DESC, label ASC
      `,
      params,
    ),
    db.query(
      `
        SELECT
          COALESCE(item->>'intent', 'UNKNOWN') AS intent,
          COALESCE(item->>'category', 'UNKNOWN') AS category,
          COALESCE(item->>'subcategory', 'UNKNOWN') AS subcategory
        FROM conversation_turns t
        INNER JOIN conversation_sessions s ON s.session_id = t.session_id
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(t.classification, '[]'::jsonb)) item
        ${whereSql}
      `,
      params,
    ),
    db.query(
      `
        SELECT COALESCE(NULLIF(t.response_source, ''), 'unknown') AS label, COUNT(*)::int AS value
        FROM conversation_turns t
        INNER JOIN conversation_sessions s ON s.session_id = t.session_id
        ${whereSql}
        GROUP BY 1
        ORDER BY value DESC, label ASC
        LIMIT 12
      `,
      params,
    ),
    db.query(
      `
        WITH filtered_sessions AS (
          SELECT s.session_id
          FROM conversation_sessions s
          ${whereSql}
        ),
        filtered_turns AS (
          SELECT t.*
          FROM conversation_turns t
          INNER JOIN filtered_sessions s ON s.session_id = t.session_id
        ),
        filtered_messages AS (
          SELECT m.*
          FROM conversation_messages m
          INNER JOIN filtered_sessions s ON s.session_id = m.session_id
        )
        SELECT
          COUNT(*) FILTER (WHERE is_small_talk = TRUE)::int AS small_talk_turns,
          COUNT(*) FILTER (WHERE needs_web_search = TRUE)::int AS web_search_turns,
          COUNT(*) FILTER (WHERE COALESCE(jsonb_array_length(kb_item_ids), 0) > 0)::int AS kb_hit_turns,
          COUNT(*) FILTER (WHERE semantic_cache_hit = TRUE)::int AS semantic_cache_turns,
          COUNT(*) FILTER (WHERE small_talk_cache_hit = TRUE)::int AS small_talk_cache_turns,
          (SELECT COUNT(*)::int FROM filtered_turns) AS total_turns,
          (SELECT COUNT(*) FILTER (WHERE synced_with_hb = TRUE)::int FROM filtered_messages) AS synced_messages,
          (SELECT COUNT(*)::int FROM filtered_messages) AS total_messages
        FROM filtered_turns
      `,
      params,
    ),
  ]);

  const countMap = (key: "intent" | "category" | "subcategory") => {
    const map = new Map<string, number>();
    for (const row of classificationResult.rows) {
      const label = String(row[key]);
      map.set(label, (map.get(label) ?? 0) + 1);
    }
    return Array.from(map.entries())
      .map(([label, value]) => ({ label, value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 12);
  };

  const rateRow = rateResult.rows[0] ?? {};
  const totalTurns = Number(rateRow.total_turns ?? 0);
  const totalMessages = Number(rateRow.total_messages ?? 0);

  return {
    distributions: {
      sessionStatus: sessionStatusResult.rows.map((row) => ({
        label: String(row.label),
        value: Number(row.value),
      })),
      messageRoles: messageRoleResult.rows.map((row) => ({
        label: String(row.label),
        value: Number(row.value),
      })),
      intents: countMap("intent"),
      categories: countMap("category"),
      subcategories: countMap("subcategory"),
      responseSources: responseSourceResult.rows.map((row) => ({
        label: String(row.label),
        value: Number(row.value),
      })),
    },
    rates: {
      smallTalkRate: safeRate(Number(rateRow.small_talk_turns ?? 0), totalTurns),
      webSearchRate: safeRate(Number(rateRow.web_search_turns ?? 0), totalTurns),
      kbHitRate: safeRate(Number(rateRow.kb_hit_turns ?? 0), totalTurns),
      syncedWithHbRate: safeRate(Number(rateRow.synced_messages ?? 0), totalMessages),
      semanticCacheRate: safeRate(Number(rateRow.semantic_cache_turns ?? 0), totalTurns),
      smallTalkCacheRate: safeRate(Number(rateRow.small_talk_cache_turns ?? 0), totalTurns),
    },
  };
}

export async function getDashboardOverview(filters: DashboardFilters): Promise<DashboardOverview> {
  const db = getDb();
  const { whereSql, params } = buildSessionFilters(filters);

  const [result, statusResult, osResult, appVersionResult, responseSourceResult, chats, messages, turns, hindsightTokens] = await Promise.all([
    db.query(
    `
      WITH filtered_sessions AS (
        SELECT s.*
        FROM conversation_sessions s
        ${whereSql}
      ),
      filtered_turns AS (
        SELECT t.*
        FROM conversation_turns t
        INNER JOIN filtered_sessions s ON s.session_id = t.session_id
      ),
      metric_turns AS (
        SELECT *
        FROM filtered_turns
        WHERE final_response_text IS NOT NULL
          AND LOWER(COALESCE(response_source, '')) <> 'mobile'
      )
      SELECT
        (
          SELECT COUNT(DISTINCT patient_id)::int
          FROM filtered_sessions
          WHERE status = 'active' OR ended_at IS NULL
        ) AS active_users,
        (
          SELECT COUNT(*)::int
          FROM filtered_sessions
          WHERE status = 'active' OR ended_at IS NULL
        ) AS active_sessions,
        (SELECT COUNT(*)::int FROM filtered_sessions) AS total_chats,
        (SELECT COUNT(*)::int FROM metric_turns) AS total_turns,
        COALESCE(
          (
            SELECT AVG(EXTRACT(EPOCH FROM (completed_at - created_at)))
            FROM metric_turns
            WHERE completed_at IS NOT NULL
          ),
          0
        )::float AS avg_turn_processing_seconds,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE needs_web_search = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS web_search_rate,
        (
          SELECT COUNT(*) FILTER (WHERE needs_web_search = TRUE)::int
          FROM metric_turns
        ) AS web_search_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (
                WHERE cleaned_queries IS NOT NULL
                  AND COALESCE(small_talk_cache_hit, FALSE) = FALSE
              )::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS clean_response_hit_rate,
        (
          SELECT COUNT(*) FILTER (
            WHERE cleaned_queries IS NOT NULL
              AND COALESCE(small_talk_cache_hit, FALSE) = FALSE
          )::int
          FROM metric_turns
        ) AS clean_response_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE COALESCE(clean_retry, FALSE) = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS clean_retry_rate,
        (
          SELECT COUNT(*) FILTER (WHERE COALESCE(clean_retry, FALSE) = TRUE)::int
          FROM metric_turns
        ) AS clean_retry_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE COALESCE(clean_repaired, FALSE) = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS clean_repaired_rate,
        (
          SELECT COUNT(*) FILTER (WHERE COALESCE(clean_repaired, FALSE) = TRUE)::int
          FROM metric_turns
        ) AS clean_repaired_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE COALESCE(clean_reask, FALSE) = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS clean_reask_rate,
        (
          SELECT COUNT(*) FILTER (WHERE COALESCE(clean_reask, FALSE) = TRUE)::int
          FROM metric_turns
        ) AS clean_reask_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (
                WHERE response_source = 'general_llm'
              )::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS final_llm_hit_rate,
        (
          SELECT COUNT(*) FILTER (WHERE response_source = 'general_llm')::int
          FROM metric_turns
        ) AS final_llm_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (
                WHERE response_source = 'agreement_response'
              )::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS agreement_hit_rate,
        (
          SELECT COUNT(*) FILTER (WHERE response_source = 'agreement_response')::int
          FROM metric_turns
        ) AS agreement_turns,
        (SELECT COUNT(*)::int FROM conversation_messages m INNER JOIN filtered_sessions s ON s.session_id = m.session_id) AS total_messages,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE COALESCE(jsonb_array_length(kb_item_ids), 0) > 0)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS kb_hit_rate,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE is_small_talk = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS small_talk_rate,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE semantic_cache_hit = TRUE OR small_talk_cache_hit = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS cache_hit_rate,
        (
          SELECT COUNT(*) FILTER (WHERE semantic_cache_hit = TRUE OR small_talk_cache_hit = TRUE)::int
          FROM metric_turns
        ) AS cache_hit_turns,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE semantic_cache_hit = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS semantic_cache_rate,
        COALESCE(
          (
            (
              SELECT COUNT(*) FILTER (WHERE small_talk_cache_hit = TRUE)::float
              FROM metric_turns
            ) / NULLIF((SELECT COUNT(*)::float FROM metric_turns), 0)
          ) * 100,
          0
        )::float AS small_talk_cache_rate,
        COALESCE((
          SELECT SUM(openai_prompt_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_prompt_tokens,
        COALESCE((
          SELECT SUM(openai_completion_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_completion_tokens,
        COALESCE((
          SELECT SUM(openai_total_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_total_tokens,
        COALESCE((
          SELECT SUM(openai_cached_prompt_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_cached_prompt_tokens,
        COALESCE((
          SELECT SUM(openai_uncached_prompt_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_uncached_prompt_tokens,
        COALESCE((
          SELECT SUM(openai_reasoning_tokens)
          FROM metric_turns
        ), 0)::bigint AS openai_reasoning_tokens,
        COALESCE(
          (
            (
              SELECT SUM(openai_cached_prompt_tokens)::float
              FROM metric_turns
            ) / NULLIF((
              SELECT SUM(openai_prompt_tokens)::float
              FROM metric_turns
            ), 0)
          ) * 100,
          0
        )::float AS openai_cache_hit_rate
    `,
    params,
  ),
    db.query(
      `
        SELECT s.status AS label, COUNT(*)::int AS value
        FROM conversation_sessions s
        ${whereSql}
        GROUP BY s.status
        ORDER BY value DESC, label ASC
      `,
      params,
    ),
    db.query(
      `
        SELECT COALESCE(NULLIF(ud.mobile_os, ''), 'unknown') AS label, COUNT(DISTINCT s.patient_id)::int AS value
        FROM conversation_sessions s
        LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
        ${whereSql}
        GROUP BY 1
        ORDER BY value DESC, label ASC
        LIMIT 8
      `,
      params,
    ),
    db.query(
      `
        SELECT COALESCE(NULLIF(ud.app_version, ''), 'unknown') AS label, COUNT(DISTINCT s.patient_id)::int AS value
        FROM conversation_sessions s
        LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
        ${whereSql}
        GROUP BY 1
        ORDER BY value DESC, label ASC
        LIMIT 8
      `,
      params,
    ),
    db.query(
      `
        SELECT COALESCE(NULLIF(t.response_source, ''), 'unknown') AS label, COUNT(*)::int AS value
        FROM conversation_turns t
        INNER JOIN conversation_sessions s ON s.session_id = t.session_id
        ${whereSql}
        AND t.final_response_text IS NOT NULL
        GROUP BY 1
        ORDER BY value DESC, label ASC
        LIMIT 8
      `,
      params,
    ),
    getTrendSeries("conversation_sessions", "started_at", filters),
    getTrendSeries("conversation_messages", "created_at", filters),
    getTrendSeries("conversation_turns", "created_at", filters, { completedTurnsOnly: true }),
    getHindsightTokenUsage(filters),
  ]);

  const row = result.rows[0];

  return {
    kpis: {
      activeUsers: Number(row.active_users ?? 0),
      activeSessions: Number(row.active_sessions ?? 0),
      totalChats: Number(row.total_chats ?? 0),
      totalTurns: Number(row.total_turns ?? 0),
      avgTurnProcessingSeconds: Number(row.avg_turn_processing_seconds ?? 0),
      webSearchRate: Number(row.web_search_rate ?? 0),
      webSearchTurns: Number(row.web_search_turns ?? 0),
      cleanResponseHitRate: Number(row.clean_response_hit_rate ?? 0),
      cleanResponseTurns: Number(row.clean_response_turns ?? 0),
      cleanRetryRate: Number(row.clean_retry_rate ?? 0),
      cleanRetryTurns: Number(row.clean_retry_turns ?? 0),
      cleanRepairedRate: Number(row.clean_repaired_rate ?? 0),
      cleanRepairedTurns: Number(row.clean_repaired_turns ?? 0),
      cleanReaskRate: Number(row.clean_reask_rate ?? 0),
      cleanReaskTurns: Number(row.clean_reask_turns ?? 0),
      finalLlmHitRate: Number(row.final_llm_hit_rate ?? 0),
      finalLlmTurns: Number(row.final_llm_turns ?? 0),
      agreementHitRate: Number(row.agreement_hit_rate ?? 0),
      agreementTurns: Number(row.agreement_turns ?? 0),
      totalMessages: Number(row.total_messages ?? 0),
      kbHitRate: Number(row.kb_hit_rate ?? 0),
      smallTalkRate: Number(row.small_talk_rate ?? 0),
      cacheHitRate: Number(row.cache_hit_rate ?? 0),
      cacheHitTurns: Number(row.cache_hit_turns ?? 0),
      semanticCacheRate: Number(row.semantic_cache_rate ?? 0),
      smallTalkCacheRate: Number(row.small_talk_cache_rate ?? 0),
      openAiPromptTokens: Number(row.openai_prompt_tokens ?? 0),
      openAiCompletionTokens: Number(row.openai_completion_tokens ?? 0),
      openAiTotalTokens: Number(row.openai_total_tokens ?? 0),
      openAiCachedPromptTokens: Number(row.openai_cached_prompt_tokens ?? 0),
      openAiUncachedPromptTokens: Number(row.openai_uncached_prompt_tokens ?? 0),
      openAiReasoningTokens: Number(row.openai_reasoning_tokens ?? 0),
      openAiCacheHitRate: Number(row.openai_cache_hit_rate ?? 0),
      longTermMemoryInputTokens: hindsightTokens?.inputTokens ?? null,
      longTermMemoryCachedInputTokens: hindsightTokens?.cachedInputTokens ?? null,
      longTermMemoryOutputTokens: hindsightTokens?.outputTokens ?? null,
      longTermMemoryTotalTokens: hindsightTokens?.totalTokens ?? null,
    },
    trends: {
      chats,
      messages,
      turns,
    },
    distributions: {
      status: statusResult.rows.map((row) => ({ label: String(row.label), value: Number(row.value) })),
      os: osResult.rows.map((row) => ({ label: String(row.label), value: Number(row.value) })),
      appVersions: appVersionResult.rows.map((row) => ({ label: String(row.label), value: Number(row.value) })),
      responseSources: responseSourceResult.rows.map((row) => ({ label: String(row.label), value: Number(row.value) })),
    },
  };
}

export async function getChatsFilterOptions(filters: DashboardFilters): Promise<ChatsFilterOptions> {
  const db = getDb();
  const dateParams: unknown[] = [filters.from, filters.to];

  const usersResult = await db.query(
    `
      SELECT DISTINCT s.patient_id, COALESCE(NULLIF(BTRIM(CONCAT_WS(' ', ud.first_name, ud.last_name)), ''), s.patient_id) AS label
      FROM conversation_sessions s
      LEFT JOIN user_data ud ON ud.patient_id = s.patient_id
      WHERE s.started_at >= $1::date
        AND s.started_at < ($2::date + interval '1 day')
      ORDER BY label ASC
      LIMIT 500
    `,
    dateParams,
  );

  let devices: string[] = [];
  if (filters.patientId) {
    const devicesResult = await db.query(
      `
        SELECT DISTINCT device_id
        FROM conversation_sessions
        WHERE started_at >= $1::date
          AND started_at < ($2::date + interval '1 day')
          AND patient_id = $3
          AND device_id IS NOT NULL
          AND device_id <> ''
        ORDER BY device_id ASC
        LIMIT 200
      `,
      [...dateParams, filters.patientId],
    );
    devices = devicesResult.rows.map((row) => String(row.device_id));
  }

  return {
    users: usersResult.rows.map((row) => ({
      value: String(row.patient_id),
      label: String(row.label),
    })),
    devices,
  };
}

export async function getUsers(): Promise<UserListItem[]> {
  const db = getDb();
  const result = await db.query(
    `
      SELECT
        ud.patient_id,
        ud.first_name,
        ud.last_name,
        COALESCE(NULLIF(BTRIM(CONCAT_WS(' ', ud.first_name, ud.last_name)), ''), ud.patient_id) AS display_name,
        ud.enrollment_end_date,
        ud.mobile_os,
        ud.app_version,
        ud.mobile_os_version,
        COALESCE(BOOL_OR(s.status = 'active' OR s.ended_at IS NULL), FALSE) AS is_active,
        COUNT(DISTINCT s.session_id)::int AS session_count,
        COUNT(DISTINCT NULLIF(s.device_id, ''))::int AS device_count,
        MAX(s.started_at) AS last_session_at
      FROM user_data ud
      LEFT JOIN conversation_sessions s ON s.patient_id = ud.patient_id
      GROUP BY
        ud.patient_id,
        ud.first_name,
        ud.last_name,
        ud.enrollment_end_date,
        ud.mobile_os,
        ud.app_version,
        ud.mobile_os_version
      ORDER BY display_name ASC
    `,
  );

  return result.rows.map((row) => ({
    patientId: String(row.patient_id),
    firstName: row.first_name ? String(row.first_name) : null,
    lastName: row.last_name ? String(row.last_name) : null,
    displayName: String(row.display_name),
    enrollmentEndDate: row.enrollment_end_date ? String(row.enrollment_end_date) : null,
    mobileOs: row.mobile_os ? String(row.mobile_os) : null,
    appVersion: row.app_version ? String(row.app_version) : null,
    mobileOsVersion: row.mobile_os_version ? String(row.mobile_os_version) : null,
    isActive: Boolean(row.is_active),
    sessionCount: Number(row.session_count ?? 0),
    deviceCount: Number(row.device_count ?? 0),
    lastSessionAt: row.last_session_at ? String(row.last_session_at) : null,
  }));
}
