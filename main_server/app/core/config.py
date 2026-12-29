import os
from typing import Optional
from dotenv import load_dotenv
from urllib.parse import quote_plus

load_dotenv()

class Config:
    ENV = os.getenv("ENV", "dev").lower()
    LOG_LEVEL = os.getenv(
        "LOG_LEVEL",
        "WARNING" if ENV == "prod" else "INFO",
    ).upper()

    # Database
    DB_NAME = os.getenv("DB_NAME", "heartbug")
    DB_USER = os.getenv("DB_USER", "postgres")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "1234")
    DB_HOST = os.getenv("DB_HOST", "localhost")
    DB_PORT = os.getenv("DB_PORT", "5432")
    DB_ADMIN = os.getenv("DB_USER", "postgres")

    # Embedding model
    EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-large-en-v1.5")

    OPEN_AI_KEY = os.getenv("OPEN_AI_KEY", "")
    OPEN_AI_REALTIME_MODEL = os.getenv("OPEN_AI_REALTIME_MODEL", "gpt-realtime-2.1-mini")
    TTS_BACKEND = os.getenv("TTS_BACKEND", "pocket").strip().lower()
    KOKORO_TTS_VOICE = os.getenv("KOKORO_TTS_VOICE", "af_heart").strip()
    GOOGLE_TTS_API_KEY = os.getenv("GOOGLE_TTS_API_KEY", "").strip()
    POCKET_TTS_URL = os.getenv("POCKET_TTS_URL", "http://pocket_tts:8090")
    OPEN_AI_MODEL = os.getenv("OPEN_AI_MODEL", "")
    OPEN_AI_MAX_CONCURRENT = int(os.getenv("OPEN_AI_MAX_CONCURRENT", "50"))
    OPEN_AI_CLEAN_MAX_CONCURRENT = int(
        os.getenv("OPEN_AI_CLEAN_MAX_CONCURRENT", str(OPEN_AI_MAX_CONCURRENT))
    )
    OPEN_AI_RESPONSE_MAX_CONCURRENT = int(
        os.getenv("OPEN_AI_RESPONSE_MAX_CONCURRENT", str(OPEN_AI_MAX_CONCURRENT))
    )
    OPEN_AI_WEB_MAX_CONCURRENT = int(os.getenv("OPEN_AI_WEB_MAX_CONCURRENT", "10"))
    OPEN_AI_CLEAN_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_CLEAN_PROMPT_CACHE_KEY", "bugsy-clean-v1")
    OPEN_AI_RESPONSE_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_RESPONSE_PROMPT_CACHE_KEY", "bugsy-response-v1")
    OPEN_AI_WEB_SEARCH_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_WEB_SEARCH_PROMPT_CACHE_KEY", "bugsy-web-search-v1")
    OPEN_AI_WEB_RESPONSE_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_WEB_RESPONSE_PROMPT_CACHE_KEY", "bugsy-web-response-v1")
    OPEN_AI_AGREEMENT_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_AGREEMENT_PROMPT_CACHE_KEY", "bugsy-agreement-v1")
    OPEN_AI_COMBINABLE_ANSWER_PROMPT_CACHE_KEY = os.getenv("OPEN_AI_COMBINABLE_ANSWER_PROMPT_CACHE_KEY", "bugsy-combinable-answer-v1")

    # Semantic response cache
    SEMANTIC_CACHE_ENABLED = os.getenv("SEMANTIC_CACHE_ENABLED", "true").lower() == "true"
    SEMANTIC_CACHE_MIN_SCORE = float(os.getenv("SEMANTIC_CACHE_MIN_SCORE", "0.92"))
    SEMANTIC_CACHE_TTL_DAYS = int(os.getenv("SEMANTIC_CACHE_TTL_DAYS", "30"))
    SEMANTIC_CACHE_VERSION = os.getenv("SEMANTIC_CACHE_VERSION", "v1")
    SEMANTIC_CACHE_PROMPT_VERSION = os.getenv("SEMANTIC_CACHE_PROMPT_VERSION", "bugsy-response-v1")
    SEMANTIC_CACHE_KB_VERSION = os.getenv("SEMANTIC_CACHE_KB_VERSION", "hybrid-v1")
    SEMANTIC_CACHE_FAISS_RELOAD_ON_START = os.getenv("SEMANTIC_CACHE_FAISS_RELOAD_ON_START", "true").lower() == "true"
    SEMANTIC_CACHE_FAISS_REFRESH_INTERVAL_S = int(os.getenv("SEMANTIC_CACHE_FAISS_REFRESH_INTERVAL_S", "300"))
    SEMANTIC_CACHE_FAISS_TOP_K = int(os.getenv("SEMANTIC_CACHE_FAISS_TOP_K", "8"))
    MULTI_INTENT_CACHE_COMBINE_ENABLED = os.getenv("MULTI_INTENT_CACHE_COMBINE_ENABLED", "true").lower() == "true"
    MULTI_INTENT_CACHE_MAX_ITEMS = int(os.getenv("MULTI_INTENT_CACHE_MAX_ITEMS", "4"))
    LOCAL_COMBINER_BASE_URL = os.getenv("LOCAL_COMBINER_BASE_URL", "http://local_llm_combiner:8000/v1")
    LOCAL_COMBINER_MODEL = os.getenv("LOCAL_COMBINER_MODEL", "unsloth/Qwen3.5-2B-GGUF:UD-Q4_K_XL")
    LOCAL_COMBINER_API_KEY = os.getenv("LOCAL_COMBINER_API_KEY", "EMPTY")
    LOCAL_COMBINER_TIMEOUT_S = float(os.getenv("LOCAL_COMBINER_TIMEOUT_S", "20"))
    LOCAL_COMBINER_MAX_TOKENS = int(os.getenv("LOCAL_COMBINER_MAX_TOKENS", "80"))
    LOCAL_COMBINER_TEMPERATURE = float(os.getenv("LOCAL_COMBINER_TEMPERATURE", "0.0"))
    LOCAL_COMBINER_MAX_RESPONSE_CHARS = int(os.getenv("LOCAL_COMBINER_MAX_RESPONSE_CHARS", "1600"))
    LOCAL_COMBINER_MAX_CONCURRENCY = int(os.getenv("LOCAL_COMBINER_MAX_CONCURRENCY", "1"))

    # Server-side performance tracing
    PERFORMANCE_TRACE_ENABLED = os.getenv("PERFORMANCE_TRACE_ENABLED", "false").lower() == "true"
    PERFORMANCE_TRACE_DIR = os.getenv("PERFORMANCE_TRACE_DIR", "performance_logs")
    PERFORMANCE_TRACE_FILE = os.getenv("PERFORMANCE_TRACE_FILE", "turn_performance.jsonl")
    PERFORMANCE_TRACE_INCLUDE_TEXT = os.getenv("PERFORMANCE_TRACE_INCLUDE_TEXT", "false").lower() == "true"
    DB_WRITE_FLUSH_MS = int(os.getenv("DB_WRITE_FLUSH_MS", "500"))

    # Durable per-patient memory (Hindsight)
    MEMORY_RETAIN_ENABLED = os.getenv("MEMORY_RETAIN_ENABLED", "false").lower() == "true"
    MEMORY_RECALL_ENABLED = os.getenv("MEMORY_RECALL_ENABLED", "false").lower() == "true"
    MEMORY_PROMPT_INJECTION_ENABLED = os.getenv(
        "MEMORY_PROMPT_INJECTION_ENABLED", "false"
    ).lower() == "true"
    MEMORY_HINDSIGHT_URL = os.getenv("MEMORY_HINDSIGHT_URL", "http://hindsight:8888")
    MEMORY_HINDSIGHT_API_KEY = os.getenv("MEMORY_HINDSIGHT_API_KEY", "")
    MEMORY_BANK_HMAC_SECRET = os.getenv("MEMORY_BANK_HMAC_SECRET", "")
    MEMORY_INTERNAL_API_KEY = os.getenv("MEMORY_INTERNAL_API_KEY", "")
    MEMORY_INTERNAL_ALLOWED_CIDRS = os.getenv(
        "MEMORY_INTERNAL_ALLOWED_CIDRS",
        "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
    )
    MEMORY_PRE_RECALL_TIMEOUT_S = float(os.getenv("MEMORY_PRE_RECALL_TIMEOUT_S", "0.3"))
    MEMORY_POST_RECALL_TIMEOUT_S = float(os.getenv("MEMORY_POST_RECALL_TIMEOUT_S", "0.6"))
    MEMORY_DISPATCH_BATCH_SIZE = int(os.getenv("MEMORY_DISPATCH_BATCH_SIZE", "10"))
    MEMORY_DISPATCH_MAX_CONCURRENT = int(os.getenv("MEMORY_DISPATCH_MAX_CONCURRENT", "3"))
    MEMORY_DISPATCH_POLL_S = float(os.getenv("MEMORY_DISPATCH_POLL_S", "1.0"))
    MEMORY_MAX_RETRIES = int(os.getenv("MEMORY_MAX_RETRIES", "12"))
    MEMORY_RETENTION_GRACE_DAYS = int(os.getenv("MEMORY_RETENTION_GRACE_DAYS", "30"))
    MEMORY_PURGE_INTERVAL_S = int(os.getenv("MEMORY_PURGE_INTERVAL_S", "21600"))
    MEMORY_METRICS_PORT = int(os.getenv("MEMORY_METRICS_PORT", "9101"))

    SMALL_TALK_CACHE_ENABLED = os.getenv("SMALL_TALK_CACHE_ENABLED", "true").lower() == "true"
    SMALL_TALK_CACHE_MAX_WORDS = int(os.getenv("SMALL_TALK_CACHE_MAX_WORDS", "8"))
    SMALL_TALK_CACHE_FUZZY_SCORE = float(os.getenv("SMALL_TALK_CACHE_FUZZY_SCORE", "92"))
    SMALL_TALK_CACHE_MIN_SCORE = float(os.getenv("SMALL_TALK_CACHE_MIN_SCORE", "0.96"))
    SMALL_TALK_CACHE_TOP_K = int(os.getenv("SMALL_TALK_CACHE_TOP_K", "3"))
    SMALL_TALK_CACHE_TTL_DAYS = int(os.getenv("SMALL_TALK_CACHE_TTL_DAYS", "30"))
    SMALL_TALK_CACHE_VERSION = os.getenv("SMALL_TALK_CACHE_VERSION", "v1")
    SMALL_TALK_CACHE_PROMPT_VERSION = os.getenv("SMALL_TALK_CACHE_PROMPT_VERSION", "bugsy-clean-v1")

    # Auth
    AUTH_REFRESH_TOKEN_URL = os.getenv(
        "AUTH_REFRESH_TOKEN_URL",
        "https://api-qa.heartbug.com.au/api/v1/auth/refresh-token",
    )
    AUTH_PATIENT_DETAILS_URL = os.getenv(
        "AUTH_PATIENT_DETAILS_URL", AUTH_REFRESH_TOKEN_URL.rsplit("/auth/", 1)[0] + "/patients/details",
    )
    AUTH_TIMEOUT_S = float(os.getenv("AUTH_TIMEOUT_S", "10.0"))
    AUTH_TEST_BYPASS_TOKEN = os.getenv("AUTH_TEST_BYPASS_TOKEN","")

    # WebSocket pre-auth handshake rate limiting
    WS_PRE_AUTH_RATE_LIMIT_ENABLED = os.getenv("WS_PRE_AUTH_RATE_LIMIT_ENABLED", "true").lower() == "true"
    WS_PRE_AUTH_RATE_LIMIT_PER_MINUTE = int(os.getenv("WS_PRE_AUTH_RATE_LIMIT_PER_MINUTE", "30"))

    #KB_DIRS
    KB_DIR=os.getenv("KB_DIR", "knowledge_base/hybrid")
    INDEX_DIR=os.getenv("INDEX_DIR", "knowledge_base/faiss_data")


    @property
    def db_url(self):
        pwd = quote_plus(self.DB_PASSWORD)
        return f"postgresql://{self.DB_USER}:{pwd}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def sqlalchemy_db_url(self):
        return self.db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

    #Transcription Worker

    ASR_REDIS_HOST=os.getenv("ASR_REDIS_HOST", os.getenv("REDIS_HOST", "redis"))
    ASR_REDIS_PORT=int(os.getenv("ASR_REDIS_PORT", os.getenv("REDIS_PORT", "6379")))
    APP_REDIS_HOST=os.getenv("APP_REDIS_HOST", "redis")
    APP_REDIS_PORT=int(os.getenv("APP_REDIS_PORT", "6379"))
    DB_WRITE_REDIS_HOST=os.getenv("DB_WRITE_REDIS_HOST", APP_REDIS_HOST)
    DB_WRITE_REDIS_PORT=int(os.getenv("DB_WRITE_REDIS_PORT", str(APP_REDIS_PORT)))
    ASR_INPUT_STREAM_KEY=os.getenv("ASR_INPUT_STREAM_KEY", "asr:input")
    ASR_OUTPUT_STREAM_KEY=os.getenv("ASR_OUTPUT_STREAM_KEY", "asr:output")

    ASR_READ_BLOCK_MS=int(os.getenv("ASR_READ_BLOCK_MS", "2000"))
    ASR_TIMEOUT_S=float(os.getenv("ASR_TIMEOUT_S", "30.0"))
