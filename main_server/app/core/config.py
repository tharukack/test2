import os
from typing import Optional
from dotenv import load_dotenv
from urllib.parse import quote_plus

load_dotenv()

class Config:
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
    OPEN_AI_MODEL = os.getenv("OPEN_AI_MODEL", "")
    OPEN_AI_MAX_CONCURRENT = int(os.getenv("OPEN_AI_MAX_CONCURRENT", "50"))
    OPEN_AI_WEB_MAX_CONCURRENT = int(os.getenv("OPEN_AI_WEB_MAX_CONCURRENT", "10"))

    # Auth
    AUTH_REFRESH_TOKEN_URL = os.getenv(
        "AUTH_REFRESH_TOKEN_URL",
        "https://api-qa.heartbug.com.au/api/v1/auth/refresh-token",
    )
    AUTH_TIMEOUT_S = float(os.getenv("AUTH_TIMEOUT_S", "10.0"))
    AUTH_TEST_BYPASS_TOKEN = os.getenv("AUTH_TEST_BYPASS_TOKEN","")

    #KB_DIRS
    KB_DIR=os.getenv("KB_DIR", "knowledge_base/hybrid")
    INDEX_DIR=os.getenv("INDEX_DIR", "knowledge_base/faiss_data")


    @property
    def db_url(self):
        pwd = quote_plus(self.DB_PASSWORD)
        return f"postgresql://{self.DB_USER}:{pwd}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    #Transcription Worker

    ASR_REDIS_HOST=os.getenv("ASR_REDIS_HOST", os.getenv("REDIS_HOST", "redis"))
    ASR_REDIS_PORT=int(os.getenv("ASR_REDIS_PORT", os.getenv("REDIS_PORT", "6379")))
    APP_REDIS_HOST=os.getenv("APP_REDIS_HOST", "redis")
    APP_REDIS_PORT=int(os.getenv("APP_REDIS_PORT", "6379"))
    ASR_INPUT_STREAM_KEY=os.getenv("ASR_INPUT_STREAM_KEY", "asr:input")
    ASR_OUTPUT_STREAM_KEY=os.getenv("ASR_OUTPUT_STREAM_KEY", "asr:output")

    ASR_READ_BLOCK_MS=int(os.getenv("ASR_READ_BLOCK_MS", "2000"))
    ASR_TIMEOUT_S=float(os.getenv("ASR_TIMEOUT_S", "30.0"))
