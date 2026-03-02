"""뉴스 데이터 수집기."""

from __future__ import annotations

import html
import re
from typing import Any

from .base import BaseCollector
from config import settings
from models.schemas import (
    CollectorStatus,
    NewsArticle,
    NewsResult,
)


class NewsCollector(BaseCollector):
    """네이버 뉴스 검색 API 기반 수집기."""

    NAVER_SEARCH_URL = "https://openapi.naver.com/v1/search/news.json"

    @property
    def name(self) -> str:
        return "NewsCollector"

    async def collect(self, context: dict[str, Any]) -> NewsResult:
        """기업/산업 관련 뉴스를 수집한다.

        context 필요 키:
            - company_name (str): 기업명
            - news_keywords (list[str], optional): 추가 검색 키워드
            - news_count (int, optional): 수집 건수 (기본: 30)
        """
        company_name = context.get("company_name", "")
        extra_keywords = context.get("news_keywords", [])
        count = context.get("news_count", 30)

        self.update_status(
            CollectorStatus.RUNNING, f"{company_name} 뉴스 수집 시작"
        )

        # 검색 쿼리 조합
        queries = [company_name]
        for kw in extra_keywords:
            queries.append(f"{company_name} {kw}")

        all_articles: list[NewsArticle] = []
        seen_links: set[str] = set()

        for query in queries:
            articles = await self._search_naver(query, count)
            for article in articles:
                if article.link not in seen_links:
                    seen_links.add(article.link)
                    all_articles.append(article)

        result = NewsResult(query=company_name, articles=all_articles)
        self.update_status(
            CollectorStatus.COMPLETED,
            f"뉴스 {len(all_articles)}건 수집 완료",
            len(all_articles),
        )
        return result

    async def _search_naver(
        self, query: str, display: int = 30
    ) -> list[NewsArticle]:
        """네이버 뉴스 검색 API 호출."""
        if not settings.NAVER_CLIENT_ID or not settings.NAVER_CLIENT_SECRET:
            return await self._fallback_search(query, display)

        data = await self._request(
            self.NAVER_SEARCH_URL,
            params={
                "query": query,
                "display": str(min(display, 100)),
                "sort": "date",
            },
            headers={
                "X-Naver-Client-Id": settings.NAVER_CLIENT_ID,
                "X-Naver-Client-Secret": settings.NAVER_CLIENT_SECRET,
            },
        )
        if not data:
            return []

        return [
            NewsArticle(
                title=self._clean_html(item.get("title", "")),
                description=self._clean_html(item.get("description", "")),
                link=item.get("originallink", item.get("link", "")),
                pub_date=item.get("pubDate", ""),
                source="네이버뉴스",
            )
            for item in data.get("items", [])
        ]

    async def _fallback_search(
        self, query: str, display: int = 30
    ) -> list[NewsArticle]:
        """네이버 API 키가 없을 때 Google News RSS 대체."""
        import urllib.parse

        encoded = urllib.parse.quote(query)
        url = f"https://news.google.com/rss/search?q={encoded}&hl=ko&gl=KR&ceid=KR:ko"

        client = await self._get_client()
        try:
            resp = await client.get(url)
            resp.raise_for_status()
        except Exception:
            return []

        return self._parse_rss(resp.text, max_items=display)

    def _parse_rss(self, xml_text: str, max_items: int = 30) -> list[NewsArticle]:
        """RSS XML 파싱."""
        import xml.etree.ElementTree as ET

        articles: list[NewsArticle] = []
        try:
            root = ET.fromstring(xml_text)
            for item in root.iter("item"):
                if len(articles) >= max_items:
                    break
                articles.append(NewsArticle(
                    title=self._clean_html(item.findtext("title") or ""),
                    description=self._clean_html(item.findtext("description") or ""),
                    link=item.findtext("link") or "",
                    pub_date=item.findtext("pubDate") or "",
                    source=item.findtext("source") or "Google News",
                ))
        except ET.ParseError:
            pass
        return articles

    @staticmethod
    def _clean_html(text: str) -> str:
        """HTML 태그 및 엔티티 제거."""
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        return text.strip()
