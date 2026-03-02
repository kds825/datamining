"""
LLM 서비스 — OpenAI 호환 API 단일 클라이언트 (런타임 오버라이드 지원)

.env의 LLM_API_KEY, LLM_MODEL, LLM_BASE_URL 3개만 바꾸면
OpenAI / Gemini / Anthropic / Ollama / LM Studio 즉시 전환.
Streamlit 사이드바에서 런타임 오버라이드도 가능.
"""
from __future__ import annotations

import logging
from typing import Any, AsyncGenerator

from config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_DEFAULT = (
    "당신은 한국 기업 투자 분석 전문가입니다. "
    "재무제표, 사업보고서, 시장 데이터를 기반으로 정확하고 통찰력 있는 분석을 제공합니다. "
    "모든 답변을 한국어로 작성하십시오."
)


class LLMService:
    """OpenAI 호환 API 단일 클라이언트. 런타임 오버라이드 지원."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> None:
        from openai import AsyncOpenAI

        self.api_key = api_key or settings.LLM_API_KEY
        self.model = model or settings.LLM_MODEL
        self.base_url = base_url or settings.LLM_BASE_URL
        self.max_tokens = max_tokens or settings.LLM_MAX_TOKENS
        self.temperature = temperature if temperature is not None else settings.LLM_TEMPERATURE

        self.client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=300.0,
        )
        logger.info(f"LLM 연결: model={self.model}, base_url={self.base_url}")

    async def generate(self, prompt: str, system_prompt: str = "") -> str:
        """프롬프트에 대한 응답 생성."""
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt or SYSTEM_PROMPT_DEFAULT},
            {"role": "user", "content": prompt},
        ]

        response = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        return response.choices[0].message.content or ""

    async def generate_stream(
        self, prompt: str, system_prompt: str = ""
    ) -> AsyncGenerator[str, None]:
        """Streamlit 스트리밍용 async generator."""
        messages: list[dict[str, str]] = [
            {"role": "system", "content": system_prompt or SYSTEM_PROMPT_DEFAULT},
            {"role": "user", "content": prompt},
        ]

        stream = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            stream=True,
        )

        async for chunk in stream:
            delta = chunk.choices[0].delta
            if delta.content:
                yield delta.content


def get_llm_service(**overrides: Any) -> LLMService:
    """LLM 서비스 인스턴스 반환. 런타임 오버라이드 가능."""
    return LLMService(**overrides)
