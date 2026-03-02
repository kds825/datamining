"""Datamining 모듈 설정."""

import os
from pydantic_settings import BaseSettings
from pydantic import Field


class DataminingSettings(BaseSettings):
    # DART OpenAPI
    DART_API_KEY: str = ""
    DART_BASE_URL: str = "https://opendart.fss.or.kr/api"

    # 뉴스 수집
    NAVER_CLIENT_ID: str = ""
    NAVER_CLIENT_SECRET: str = ""

    # KOSIS (통계청)
    KOSIS_API_KEY: str = ""

    # 캐시
    CACHE_DIR: str = Field(
        default_factory=lambda: os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "cache"
        )
    )
    CACHE_TTL_HOURS: int = 24

    # LLM
    LLM_API_KEY: str = "ollama"
    LLM_MODEL: str = "llama3.1:8b"
    LLM_BASE_URL: str = "http://localhost:11434/v1"
    LLM_MAX_TOKENS: int = 4096
    LLM_TEMPERATURE: float = 0.3

    # 수집 설정
    REQUEST_TIMEOUT: int = 30
    MAX_RETRIES: int = 3
    RETRY_DELAY: float = 1.0

    model_config = {
        "env_file": os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = DataminingSettings()
