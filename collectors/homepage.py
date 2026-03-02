"""기업 홈페이지 분석 수집기."""

from __future__ import annotations

from typing import Any

from .base import BaseCollector
from models.schemas import CollectorStatus, HomepageResult


class HomepageCollector(BaseCollector):
    """기업 홈페이지를 파싱하여 주요 정보를 추출한다."""

    @property
    def name(self) -> str:
        return "HomepageCollector"

    async def collect(self, context: dict[str, Any]) -> HomepageResult:
        """홈페이지 HTML을 파싱하여 메타 정보, 네비게이션, 주요 텍스트를 추출.

        context 필요 키:
            - homepage_url (str): 홈페이지 URL
        """
        url = context.get("homepage_url", "")
        result = HomepageResult(url=url)

        if not url:
            self.update_status(CollectorStatus.COMPLETED, "홈페이지 URL 없음")
            return result

        # URL 정규화
        if not url.startswith(("http://", "https://")):
            url = "http://" + url

        self.update_status(CollectorStatus.RUNNING, f"홈페이지 분석 중: {url}")

        try:
            client = await self._get_client()
            resp = await client.get(url, follow_redirects=True, timeout=15)
            resp.raise_for_status()
            html = resp.text
        except Exception as e:
            self.update_status(CollectorStatus.FAILED, f"홈페이지 접속 실패: {e}")
            return result

        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "lxml")
        except ImportError:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html, "html.parser")

        # title
        if soup.title and soup.title.string:
            result.title = soup.title.string.strip()

        # meta 태그
        meta_desc = soup.find("meta", attrs={"name": "description"})
        if meta_desc and meta_desc.get("content"):
            result.meta_description = meta_desc["content"].strip()

        meta_kw = soup.find("meta", attrs={"name": "keywords"})
        if meta_kw and meta_kw.get("content"):
            result.meta_keywords = meta_kw["content"].strip()

        # h1, h2 헤딩
        headings = []
        for tag in soup.find_all(["h1", "h2"], limit=30):
            text = tag.get_text(strip=True)
            if text:
                headings.append(f"[{tag.name}] {text}")
        result.headings = headings

        # nav 구조
        nav_items = []
        for nav in soup.find_all("nav"):
            for a_tag in nav.find_all("a", limit=30):
                text = a_tag.get_text(strip=True)
                if text and len(text) < 50:
                    nav_items.append(text)
        # nav 태그가 없으면 헤더 영역의 링크 탐색
        if not nav_items:
            header = soup.find("header")
            if header:
                for a_tag in header.find_all("a", limit=20):
                    text = a_tag.get_text(strip=True)
                    if text and len(text) < 50:
                        nav_items.append(text)
        result.nav_items = list(dict.fromkeys(nav_items))  # 중복 제거

        # 주요 텍스트 (body에서 스크립트/스타일 제거 후 추출)
        for tag in soup.find_all(["script", "style", "noscript"]):
            tag.decompose()

        body = soup.find("body")
        if body:
            text = body.get_text(separator="\n", strip=True)
            # 빈 줄 정리
            import re
            text = re.sub(r"\n{3,}", "\n\n", text)
            result.main_text = text[:10000]

        self.update_status(CollectorStatus.COMPLETED, "홈페이지 분석 완료")
        return result
