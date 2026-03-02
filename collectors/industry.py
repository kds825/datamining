"""산업 통계 데이터 수집기."""

from __future__ import annotations

from typing import Any

from .base import BaseCollector
from config import settings
from models.schemas import (
    CollectorStatus,
    IndustryData,
    IndustryResult,
)


# KSIC(한국표준산업분류) 대분류 → KOSIS 테이블 매핑
INDUSTRY_TABLE_MAP: dict[str, dict[str, str]] = {
    "제조업": {"tbl_id": "DT_1B003", "org_id": "101"},
    "정보통신업": {"tbl_id": "DT_1B003", "org_id": "101"},
    "금융보험업": {"tbl_id": "DT_1B003", "org_id": "101"},
    "건설업": {"tbl_id": "DT_1B003", "org_id": "101"},
    "도소매업": {"tbl_id": "DT_1B003", "org_id": "101"},
}


class IndustryCollector(BaseCollector):
    """KOSIS(통계청) 기반 산업 통계 수집기."""

    KOSIS_BASE_URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do"

    @property
    def name(self) -> str:
        return "IndustryCollector"

    async def collect(self, context: dict[str, Any]) -> IndustryResult:
        """산업 통계 데이터를 수집한다.

        context 필요 키:
            - industry (str): 산업명 (예: "반도체", "제조업")
            - industry_code (str, optional): KSIC 코드
        """
        industry = context.get("industry", "")
        industry_code = context.get("industry_code", "")

        self.update_status(
            CollectorStatus.RUNNING, f"{industry} 산업 데이터 수집"
        )

        result = IndustryResult(
            industry_name=industry,
            industry_code=industry_code,
        )

        # KOSIS API가 있으면 통계청 데이터 수집
        if settings.KOSIS_API_KEY:
            kosis_data = await self._fetch_kosis(industry, industry_code)
            result.data_points.extend(kosis_data)

        # KOSIS 키 없어도 기본 산업 분류 정보 제공
        if not result.data_points:
            result.data_points = self._get_fallback_indicators(industry)

        self.update_status(
            CollectorStatus.COMPLETED,
            f"산업 데이터 {len(result.data_points)}건 수집",
            len(result.data_points),
        )
        return result

    async def _fetch_kosis(
        self, industry: str, industry_code: str
    ) -> list[IndustryData]:
        """KOSIS OpenAPI로 산업 통계 조회."""
        # 산업 매핑 확인
        table_info = None
        for key, val in INDUSTRY_TABLE_MAP.items():
            if key in industry:
                table_info = val
                break
        if not table_info:
            table_info = {"tbl_id": "DT_1B003", "org_id": "101"}

        params = {
            "method": "getList",
            "apiKey": settings.KOSIS_API_KEY,
            "itmId": "T10+",
            "objL1": "ALL",
            "objL2": "",
            "objL3": "",
            "objL4": "",
            "objL5": "",
            "objL6": "",
            "objL7": "",
            "objL8": "",
            "format": "json",
            "jsonVD": "Y",
            "prdSe": "Y",
            "startPrdDe": "2020",
            "endPrdDe": "2025",
            "orgId": table_info["org_id"],
            "tblId": table_info["tbl_id"],
        }

        data = await self._request(self.KOSIS_BASE_URL, params=params)
        if not data or not isinstance(data, list):
            return []

        results: list[IndustryData] = []
        for item in data:
            results.append(IndustryData(
                indicator=item.get("ITM_NM", ""),
                value=item.get("DT", ""),
                unit=item.get("UNIT_NM", ""),
                period=item.get("PRD_DE", ""),
                source="KOSIS",
            ))
        return results

    @staticmethod
    def _get_fallback_indicators(industry: str) -> list[IndustryData]:
        """API 없이 제공하는 기본 산업 지표 프레임."""
        indicators = [
            "시장 규모 (억원)",
            "전년대비 성장률 (%)",
            "사업체 수",
            "종사자 수",
            "매출액 상위 기업",
        ]
        return [
            IndustryData(
                indicator=ind,
                value="자료 필요",
                unit="",
                period="",
                source=f"수동 입력 필요 ({industry})",
            )
            for ind in indicators
        ]
