"""데이터 수집 오케스트레이터.

기업명을 입력하면 모든 collector를 실행하여 통합 데이터를 반환한다.

Usage:
    import asyncio
    from Datamining.agent import DataminingAgent

    agent = DataminingAgent()
    result = asyncio.run(agent.run("삼성전자"))
    print(result.model_dump_json(indent=2))
"""

from __future__ import annotations

import asyncio
from typing import Any

from collectors.base import BaseCollector
from collectors.dart import DartCollector
from collectors.market import MarketCollector
from collectors.news import NewsCollector
from collectors.industry import IndustryCollector
from collectors.homepage import HomepageCollector
from models.schemas import CollectionResult, CollectorProgress


class DataminingAgent:
    """데이터 수집 에이전트. 모든 collector를 조율한다."""

    def __init__(self) -> None:
        self.dart = DartCollector()
        self.market = MarketCollector()
        self.news = NewsCollector()
        self.industry = IndustryCollector()
        self.homepage = HomepageCollector()

        self._collectors: list[BaseCollector] = [
            self.dart,
            self.market,
            self.news,
            self.industry,
            self.homepage,
        ]

    async def run(
        self,
        company_name: str,
        stock_code: str = "",
        industry: str = "",
        *,
        bsns_year: str = "",
        reprt_code: str = "",
        news_keywords: list[str] | None = None,
        progress_callback: Any = None,
    ) -> CollectionResult:
        """전체 데이터 수집 실행.

        Args:
            company_name: 기업명 (예: "삼성전자")
            stock_code: 종목코드 (예: "005930"). 비어있으면 DART에서 조회.
            industry: 산업명 (예: "반도체")
            bsns_year: 사업연도 (예: "2024"). 비어있으면 자동 탐색.
            reprt_code: 보고서코드 (예: "11014"=3Q). 비어있으면 자동 탐색.
            news_keywords: 추가 뉴스 검색어
            progress_callback: 진행상황 콜백 fn(collector_name, status, message)
        """
        result = CollectionResult(company_name=company_name)
        context = {
            "company_name": company_name,
            "stock_code": stock_code,
            "industry": industry,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
            "news_keywords": news_keywords or [],
        }

        # 1단계: DART 먼저 실행 (stock_code 확보용)
        self._notify(progress_callback, "DART", "수집 중")
        try:
            dart_result = await self.dart.collect(context)
            result.dart = dart_result

            # DART에서 종목코드 획득
            if not stock_code and dart_result.company_info:
                stock_code = dart_result.company_info.stock_code or ""
                context["stock_code"] = stock_code

            # 산업코드도 보강
            if not industry and dart_result.company_info:
                context["industry"] = dart_result.company_info.induty_code or ""

            # 홈페이지 URL 전달
            if dart_result.company_info and dart_result.company_info.hm_url:
                context["homepage_url"] = dart_result.company_info.hm_url
        except Exception as e:
            result.errors.append(f"DART 수집 실패: {e}")

        self._notify(progress_callback, "DART", "완료")

        # 2단계: 나머지 collector 병렬 실행
        async def _safe_collect(name: str, coro):
            try:
                self._notify(progress_callback, name, "수집 중")
                res = await coro
                self._notify(progress_callback, name, "완료")
                return res
            except Exception as e:
                result.errors.append(f"{name} 수집 실패: {e}")
                self._notify(progress_callback, name, f"실패: {e}")
                return None

        market_task = _safe_collect(
            "Market", self.market.collect(context)
        )
        news_task = _safe_collect(
            "News", self.news.collect(context)
        )
        industry_task = _safe_collect(
            "Industry", self.industry.collect(context)
        )
        homepage_task = _safe_collect(
            "Homepage", self.homepage.collect(context)
        )

        market_res, news_res, industry_res, homepage_res = await asyncio.gather(
            market_task, news_task, industry_task, homepage_task
        )

        if market_res:
            result.market = market_res
        if news_res:
            result.news = news_res
        if industry_res:
            result.industry = industry_res
        if homepage_res:
            result.homepage = homepage_res

        # 모든 collector 정리
        await self.close()

        return result

    def get_progress(self) -> list[CollectorProgress]:
        """현재 모든 collector의 진행 상황."""
        return [c.progress for c in self._collectors]

    async def close(self) -> None:
        """HTTP 클라이언트 정리."""
        for c in self._collectors:
            await c.close()

    @staticmethod
    def _notify(callback: Any, name: str, message: str) -> None:
        if callback:
            callback(name, message)
