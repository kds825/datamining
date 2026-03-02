"""Collector 베이스 클래스."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from config import settings
from models.schemas import CollectorProgress, CollectorStatus


class BaseCollector(ABC):
    """모든 Collector의 추상 베이스 클래스."""

    def __init__(self) -> None:
        self.progress = CollectorProgress(
            collector_name=self.name,
            status=CollectorStatus.PENDING,
        )
        self._client: httpx.AsyncClient | None = None

    @property
    @abstractmethod
    def name(self) -> str:
        """Collector 이름."""
        ...

    @abstractmethod
    async def collect(self, context: dict[str, Any]) -> Any:
        """데이터 수집 실행.

        Args:
            context: 수집에 필요한 정보 (company_name, stock_code 등)

        Returns:
            수집 결과 모델 인스턴스
        """
        ...

    def update_status(
        self, status: CollectorStatus, message: str = "", count: int = 0
    ) -> None:
        self.progress.status = status
        self.progress.message = message
        if count:
            self.progress.items_collected = count

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=settings.REQUEST_TIMEOUT,
                follow_redirects=True,
            )
        return self._client

    async def _request(
        self,
        url: str,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> dict | list | None:
        """HTTP GET 요청 with 재시도."""
        import asyncio

        client = await self._get_client()
        last_error = None

        for attempt in range(settings.MAX_RETRIES):
            try:
                resp = await client.get(url, params=params, headers=headers)
                resp.raise_for_status()
                return resp.json()
            except (httpx.HTTPError, Exception) as e:
                last_error = e
                if attempt < settings.MAX_RETRIES - 1:
                    await asyncio.sleep(
                        settings.RETRY_DELAY * (attempt + 1)
                    )

        self.update_status(
            CollectorStatus.FAILED,
            f"요청 실패: {url} - {last_error}",
        )
        return None

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
