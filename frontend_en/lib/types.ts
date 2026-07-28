export type DashboardFilters = {
  from: string;
  to: string;
  timeRange:
    | "all"
    | "last_hour"
    | "last_3_hours"
    | "last_6_hours"
    | "last_12_hours"
    | "last_day"
    | "last_3_days"
    | "last_week"
    | "last_two_weeks"
    | "last_month"
    | "last_three_months"
    | "last_year";
  patientId: string;
  sessionId: string;
  deviceId: string;
  status: string;
  isSmallTalk: string;
  needsWebSearch: string;
  syncedWithHb: string;
  intent: string;
  category: string;
  subcategory: string;
  responseSource: string;
  page: number;
  pageSize: number;
  sortBy: "started_at" | "ended_at" | "patient_id" | "status";
  sortDir: "asc" | "desc";
};

export type SummaryMetrics = {
  totals: {
    totalSessions: number;
    openSessions: number;
    endedSessions: number;
    totalTurns: number;
    totalMessages: number;
    distinctPatients: number;
    smallTalkTurns: number;
    webSearchTurns: number;
    syncedMessages: number;
    avgSessionDurationSeconds: number;
    avgTurnsPerSession: number;
  };
  trends: {
    sessions: Array<{ day: string; value: number }>;
    turns: Array<{ day: string; value: number }>;
    messages: Array<{ day: string; value: number }>;
  };
};

export type DashboardOverview = {
  kpis: {
    activeUsers: number;
    activeSessions: number;
    totalChats: number;
    totalTurns: number;
    avgTurnProcessingSeconds: number;
    webSearchRate: number;
    webSearchTurns: number;
    cleanResponseHitRate: number;
    cleanResponseTurns: number;
    cleanRetryRate: number;
    cleanRetryTurns: number;
    cleanRepairedRate: number;
    cleanRepairedTurns: number;
    cleanReaskRate: number;
    cleanReaskTurns: number;
    finalLlmHitRate: number;
    finalLlmTurns: number;
    agreementHitRate: number;
    agreementTurns: number;
    totalMessages: number;
    kbHitRate: number;
    smallTalkRate: number;
    cacheHitRate: number;
    cacheHitTurns: number;
    semanticCacheRate: number;
    smallTalkCacheRate: number;
    openAiPromptTokens: number;
    openAiCompletionTokens: number;
    openAiTotalTokens: number;
    openAiCachedPromptTokens: number;
    openAiUncachedPromptTokens: number;
    openAiReasoningTokens: number;
    openAiCacheHitRate: number;
  };
  trends: {
    chats: Array<{ day: string; value: number }>;
    messages: Array<{ day: string; value: number }>;
    turns: Array<{ day: string; value: number }>;
  };
  distributions: {
    status: Array<{ label: string; value: number }>;
    os: Array<{ label: string; value: number }>;
    appVersions: Array<{ label: string; value: number }>;
    responseSources: Array<{ label: string; value: number }>;
  };
};

export type SessionListItem = {
  sessionId: string;
  patientId: string;
  userDisplayName: string;
  deviceId: string | null;
  startedAt: string;
  endedAt: string | null;
  status: string;
  durationSeconds: number;
  turnCount: number;
  messageCount: number;
  lastMessageAt: string | null;
  smallTalkTurns: number;
  webSearchTurns: number;
  semanticCacheTurns: number;
  smallTalkCacheTurns: number;
  canEndManually: boolean;
};

export type ManualEndSessionResult =
  | { status: "ended"; session: SessionListItem }
  | { status: "not_found" }
  | { status: "already_ended" }
  | { status: "too_new" };

export type UserOption = {
  value: string;
  label: string;
};

export type ChatsFilterOptions = {
  users: UserOption[];
  devices: string[];
};

export type SessionListResult = {
  items: SessionListItem[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
};

export type VoiceFeedSummary = {
  voiceFeedId: string;
  entryCount: number;
  lastReceivedAt: string;
};

export type VoiceFeedEntry = {
  entryId: string;
  voiceFeedId: string;
  requestId: string;
  transcription: string;
  clientTimestampMs: number | null;
  receivedAt: string;
  transcribedAt: string;
};

export type SessionMessage = {
  messageId: string;
  turnId: string | null;
  patientId: string;
  role: string;
  text: string;
  syncedWithHb: boolean;
  createdAt: string;
};

export type ClassificationItem = {
  intent: string;
  category: string;
  subcategory: string;
  confidence: number;
};

export type OpenAITokenUsageEntry = {
  phase: string;
  model: string;
  prompt_cache_key: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cached_prompt_tokens: number;
  uncached_prompt_tokens: number;
  reasoning_tokens: number;
  accepted_prediction_tokens: number;
  rejected_prediction_tokens: number;
};

export type SessionTurn = {
  turnId: string;
  requestId: string;
  patientId: string;
  rawQuery: string;
  cleanedQueries: string[] | null;
  normalizedQueries: string[] | null;
  classification: ClassificationItem[] | null;
  isSmallTalk: boolean;
  needsWebSearch: boolean;
  kbItemIds: string[] | null;
  calmingResponse: string | null;
  smallTalkResponse: string | null;
  finalResponseText: string | null;
  responseSource: string | null;
  cleanRetry: boolean;
  cleanRepaired: boolean;
  cleanReask: boolean;
  semanticCacheHit: boolean;
  semanticCacheScore: number | null;
  semanticCacheMode: string | null;
  semanticCacheIds: string[] | null;
  semanticCacheCombinerModel: string | null;
  smallTalkCacheHit: boolean;
  smallTalkCacheScore: number | null;
  openaiPromptTokens: number;
  openaiCompletionTokens: number;
  openaiTotalTokens: number;
  openaiCachedPromptTokens: number;
  openaiUncachedPromptTokens: number;
  openaiReasoningTokens: number;
  openaiTokenUsage: OpenAITokenUsageEntry[];
  status: string;
  createdAt: string;
  updatedAt: string | null;
  completedAt: string | null;
  durationSeconds: number | null;
};

export type SessionDetail = {
  session: SessionListItem;
  messages: SessionMessage[];
  turns: SessionTurn[];
  insights: {
    messageRoleCounts: Array<{ label: string; value: number }>;
    intentCounts: Array<{ label: string; value: number }>;
    categoryCounts: Array<{ label: string; value: number }>;
    subcategoryCounts: Array<{ label: string; value: number }>;
    responseSourceCounts: Array<{ label: string; value: number }>;
    kbHitRate: number;
    webSearchRate: number;
    smallTalkRate: number;
    semanticCacheRate: number;
    smallTalkCacheRate: number;
  };
};

export type InsightsPayload = {
  distributions: {
    sessionStatus: Array<{ label: string; value: number }>;
    messageRoles: Array<{ label: string; value: number }>;
    intents: Array<{ label: string; value: number }>;
    categories: Array<{ label: string; value: number }>;
    subcategories: Array<{ label: string; value: number }>;
    responseSources: Array<{ label: string; value: number }>;
  };
  rates: {
    smallTalkRate: number;
    webSearchRate: number;
    kbHitRate: number;
    syncedWithHbRate: number;
    semanticCacheRate: number;
    smallTalkCacheRate: number;
  };
};

export type UserListItem = {
  patientId: string;
  firstName: string | null;
  lastName: string | null;
  displayName: string;
  enrollmentEndDate: string | null;
  mobileOs: string | null;
  appVersion: string | null;
  mobileOsVersion: string | null;
  isActive: boolean;
  sessionCount: number;
  deviceCount: number;
  lastSessionAt: string | null;
};
