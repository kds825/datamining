"""DART OpenAPI 데이터 수집기.

DART API docs: https://opendart.fss.or.kr/guide/main.do
"""

from __future__ import annotations

import zipfile
import io
import xml.etree.ElementTree as ET
from typing import Any

from .base import BaseCollector
from config import settings
from models.schemas import (
    CollectorStatus,
    CompanyInfo,
    DartResult,
    Disclosure,
    FinancialStatement,
    YearlyFinancials,
)
from storage import cache


class DartCollector(BaseCollector):
    """DART(전자공시시스템) 데이터 수집기."""

    _corp_code_map: dict[str, str] | None = None

    @property
    def name(self) -> str:
        return "DartCollector"

    async def collect(self, context: dict[str, Any]) -> DartResult:
        """기업의 DART 데이터를 수집한다.

        context 필요 키:
            - company_name (str): 기업명
            - bsns_year (str, optional): 사업연도 (기본: 직전년도)
            - reprt_code (str, optional): 보고서코드 (기본: 11011 = 사업보고서)
        """
        company_name = context.get("company_name", "")
        self.update_status(CollectorStatus.RUNNING, f"{company_name} DART 수집 시작")

        result = DartResult()

        # 1) corp_code 조회
        corp_code = await self._resolve_corp_code(company_name)
        if not corp_code:
            self.update_status(
                CollectorStatus.FAILED,
                f"기업코드를 찾을 수 없습니다: {company_name}",
            )
            return result

        # 2) 기업 개황
        result.company_info = await self._fetch_company_info(corp_code)

        # 3) 기준일: 사용자 선택 우선, 없으면 자동 탐색
        user_year = context.get("bsns_year", "")
        user_reprt = context.get("reprt_code", "")
        if user_year and user_reprt:
            bsns_year, reprt_code = user_year, user_reprt
        else:
            bsns_year, reprt_code = await self._find_latest_report(corp_code)
        result.bsns_year = bsns_year
        result.reprt_code = reprt_code

        result.multi_year_financials = await self._fetch_multi_year_financials(
            corp_code, int(bsns_year), reprt_code, 3
        )
        # 호환성: financials = 최신연도 데이터
        if result.multi_year_financials:
            result.financials = result.multi_year_financials[0].financials

        # 3-1) 사업의 내용 (직전 사업보고서 역방향 탐색)
        biz_desc, rcept_no = await self._fetch_business_description(
            corp_code, int(bsns_year)
        )
        result.business_description = biz_desc
        result.business_description_rcept_no = rcept_no

        # 4) 최근 공시
        from datetime import datetime, timedelta
        bgn_de = (datetime.now() - timedelta(days=365)).strftime("%Y%m%d")
        result.disclosure_bgn_de = bgn_de
        result.disclosures = await self._fetch_disclosures(corp_code)

        # 5) 대주주 현황
        result.major_shareholders = await self._fetch_major_shareholders(
            corp_code, bsns_year, reprt_code
        )
        if not result.major_shareholders and bsns_year != context.get("bsns_year"):
            pass  # 이미 fallback 연도 사용 중

        # 6) 임원 현황
        result.executives = await self._fetch_executives(
            corp_code, bsns_year, reprt_code
        )

        total = (
            len(result.financials)
            + len(result.disclosures)
            + len(result.major_shareholders)
            + len(result.executives)
        )
        self.update_status(CollectorStatus.COMPLETED, "DART 수집 완료", total)
        return result

    # ── 내부 메서드 ─────────────────────────────────

    def _default_year(self) -> str:
        from datetime import datetime
        return str(datetime.now().year - 1)

    async def _resolve_corp_code(self, company_name: str) -> str | None:
        """기업명 → corp_code 변환. 기업코드 XML을 다운로드하여 매핑."""
        if DartCollector._corp_code_map is None:
            cached = cache.get("dart_corp_codes")
            if cached:
                DartCollector._corp_code_map = cached
            else:
                DartCollector._corp_code_map = await self._download_corp_codes()
                if DartCollector._corp_code_map:
                    cache.put("dart_corp_codes", DartCollector._corp_code_map)

        if DartCollector._corp_code_map:
            # 정확한 매칭
            code = DartCollector._corp_code_map.get(company_name)
            if code:
                return code
            # 법인 접미사 제거 후 매칭: 삼성전자(주), (주)삼성전자 등
            import re
            clean = re.sub(r"\(주\)|\(유\)|주식회사|\s", "", company_name)
            for name, code in DartCollector._corp_code_map.items():
                clean_name = re.sub(r"\(주\)|\(유\)|주식회사|\s", "", name)
                if clean == clean_name or clean in clean_name or clean_name in clean:
                    return code
        return None

    async def _download_corp_codes(self) -> dict[str, str]:
        """DART에서 기업코드 ZIP 다운로드 후 파싱."""
        client = await self._get_client()
        try:
            resp = await client.get(
                f"{settings.DART_BASE_URL}/corpCode.xml",
                params={"crtfc_key": settings.DART_API_KEY},
            )
            resp.raise_for_status()
            zf = zipfile.ZipFile(io.BytesIO(resp.content))
            xml_name = zf.namelist()[0]
            tree = ET.parse(zf.open(xml_name))
            root = tree.getroot()

            mapping: dict[str, str] = {}
            for item in root.iter("list"):
                corp_name = (item.findtext("corp_name") or "").strip()
                corp_code = (item.findtext("corp_code") or "").strip()
                if corp_name and corp_code:
                    mapping[corp_name] = corp_code
            return mapping
        except Exception:
            return {}

    async def _fetch_company_info(self, corp_code: str) -> CompanyInfo | None:
        """기업 개황 조회."""
        data = await self._request(
            f"{settings.DART_BASE_URL}/company.json",
            params={"crtfc_key": settings.DART_API_KEY, "corp_code": corp_code},
        )
        if not data or data.get("status") != "000":
            return None
        return CompanyInfo(
            corp_code=data.get("corp_code", ""),
            corp_name=data.get("corp_name", ""),
            stock_code=data.get("stock_code", ""),
            ceo_nm=data.get("ceo_nm", ""),
            corp_cls=data.get("corp_cls", ""),
            est_dt=data.get("est_dt", ""),
            acc_mt=data.get("acc_mt", ""),
            adres=data.get("adres", ""),
            hm_url=data.get("hm_url", ""),
            induty_code=data.get("induty_code", ""),
        )

    async def _fetch_financials(
        self, corp_code: str, bsns_year: str, reprt_code: str,
        fs_div: str = "",
    ) -> list[FinancialStatement]:
        """단일회사 전체 재무제표 조회.

        fs_div: "CFS"=연결, "OFS"=별도. 빈 문자열이면 CFS 우선 → OFS fallback.
        """
        divisions = [fs_div] if fs_div else ["CFS", "OFS"]
        for div in divisions:
            data = await self._request(
                f"{settings.DART_BASE_URL}/fnlttSinglAcntAll.json",
                params={
                    "crtfc_key": settings.DART_API_KEY,
                    "corp_code": corp_code,
                    "bsns_year": bsns_year,
                    "reprt_code": reprt_code,
                    "fs_div": div,
                },
            )
            if data and data.get("status") == "000" and data.get("list"):
                return [
                    FinancialStatement(
                        rcept_no=item.get("rcept_no", ""),
                        bsns_year=item.get("bsns_year", ""),
                        account_nm=item.get("account_nm", ""),
                        thstrm_amount=item.get("thstrm_amount", ""),
                        frmtrm_amount=item.get("frmtrm_amount", ""),
                        bfefrmtrm_amount=item.get("bfefrmtrm_amount", ""),
                        sj_nm=item.get("sj_nm", ""),
                        ord=item.get("ord", ""),
                    )
                    for item in data.get("list", [])
                ]
        return []

    async def _fetch_disclosures(
        self, corp_code: str, page_count: int = 20
    ) -> list[Disclosure]:
        """최근 공시 목록 조회."""
        from datetime import datetime, timedelta

        bgn_de = (datetime.now() - timedelta(days=365)).strftime("%Y%m%d")
        data = await self._request(
            f"{settings.DART_BASE_URL}/list.json",
            params={
                "crtfc_key": settings.DART_API_KEY,
                "corp_code": corp_code,
                "bgn_de": bgn_de,
                "page_count": str(page_count),
            },
        )
        if not data or data.get("status") != "000":
            return []
        return [
            Disclosure(
                rcept_no=item.get("rcept_no", ""),
                rcept_dt=item.get("rcept_dt", ""),
                report_nm=item.get("report_nm", ""),
                corp_name=item.get("corp_name", ""),
                flr_nm=item.get("flr_nm", ""),
                rm=item.get("rm", ""),
            )
            for item in data.get("list", [])
        ]

    async def _fetch_major_shareholders(
        self, corp_code: str, bsns_year: str, reprt_code: str
    ) -> list[dict[str, Any]]:
        """최대주주 현황 조회."""
        data = await self._request(
            f"{settings.DART_BASE_URL}/hyslrSttus.json",
            params={
                "crtfc_key": settings.DART_API_KEY,
                "corp_code": corp_code,
                "bsns_year": bsns_year,
                "reprt_code": reprt_code,
            },
        )
        if not data or data.get("status") != "000":
            return []
        return data.get("list", [])

    async def _fetch_executives(
        self, corp_code: str, bsns_year: str, reprt_code: str
    ) -> list[dict[str, Any]]:
        """임원 현황 조회."""
        data = await self._request(
            f"{settings.DART_BASE_URL}/exctvSttus.json",
            params={
                "crtfc_key": settings.DART_API_KEY,
                "corp_code": corp_code,
                "bsns_year": bsns_year,
                "reprt_code": reprt_code,
            },
        )
        if not data or data.get("status") != "000":
            return []
        return data.get("list", [])

    async def _find_latest_report(self, corp_code: str) -> tuple[str, str]:
        """최신 보고서 자동 탐색. (bsns_year, reprt_code) 반환."""
        from datetime import datetime

        now = datetime.now()
        current_year = now.year

        # 올해: 3Q → 반기 → 1Q → 사업보고서
        this_year_order = ["11014", "11012", "11013", "11011"]
        # 작년: 사업보고서 → 3Q → 반기 → 1Q
        last_year_order = ["11011", "11014", "11012", "11013"]

        for reprt_code in this_year_order:
            result = await self._fetch_financials(corp_code, str(current_year), reprt_code)
            if result:
                return str(current_year), reprt_code

        for reprt_code in last_year_order:
            result = await self._fetch_financials(corp_code, str(current_year - 1), reprt_code)
            if result:
                return str(current_year - 1), reprt_code

        # 2년 전 사업보고서 fallback
        result = await self._fetch_financials(corp_code, str(current_year - 2), "11011")
        if result:
            return str(current_year - 2), "11011"

        return str(current_year - 1), "11011"

    async def _fetch_multi_year_financials(
        self, corp_code: str, base_year: int, reprt_code: str,
        years: int = 3, fs_div: str = "",
    ) -> list[YearlyFinancials]:
        """같은 보고서 타입으로 여러 연도 재무제표 조회."""
        results: list[YearlyFinancials] = []
        for offset in range(years):
            year = base_year - offset
            fins = await self._fetch_financials(corp_code, str(year), reprt_code, fs_div=fs_div)
            if fins:
                results.append(YearlyFinancials(
                    bsns_year=str(year),
                    reprt_code=reprt_code,
                    financials=fins,
                ))
        return results

    async def _fetch_business_description(
        self, corp_code: str, base_year: int | None = None
    ) -> tuple[str, str]:
        """사업보고서의 '사업의 내용' 텍스트 추출. (text, rcept_no) 반환.

        base_year가 주어지면 해당 연도 직전 사업보고서를 역방향 탐색한다.
        - 선택된 보고서가 사업보고서(4Q)이면 해당 연도에서 검색
        - 그 외 분기이면 base_year - 1부터 역방향 3년 탐색
        """
        from datetime import datetime

        if base_year is None:
            base_year = datetime.now().year - 1

        # 역방향 탐색: base_year부터 최대 3년 전까지
        rcept_no = ""
        for offset in range(4):
            search_year = base_year - offset
            bgn_de = f"{search_year}0101"
            end_de = f"{search_year}1231"
            data = await self._request(
                f"{settings.DART_BASE_URL}/list.json",
                params={
                    "crtfc_key": settings.DART_API_KEY,
                    "corp_code": corp_code,
                    "pblntf_ty": "A",
                    "bgn_de": bgn_de,
                    "end_de": end_de,
                    "page_count": "10",
                },
            )
            if not data or data.get("status") != "000":
                continue

            for item in data.get("list", []):
                report_nm = item.get("report_nm", "")
                if "사업보고서" in report_nm and "[정정]" not in report_nm:
                    rcept_no = item.get("rcept_no", "")
                    break
            if rcept_no:
                break

        if not rcept_no:
            return "", ""

        # 2) document.xml API로 ZIP 다운로드
        client = await self._get_client()
        try:
            resp = await client.get(
                f"{settings.DART_BASE_URL}/document.xml",
                params={
                    "crtfc_key": settings.DART_API_KEY,
                    "rcept_no": rcept_no,
                },
            )
            resp.raise_for_status()

            zf = zipfile.ZipFile(io.BytesIO(resp.content))

            # 3) ZIP 내에서 "사업의 내용" 포함 파일 탐색
            target_text = ""
            for name in zf.namelist():
                if not name.lower().endswith(".xml"):
                    continue
                content = zf.read(name).decode("utf-8", errors="ignore")
                if "사업의 내용" in content:
                    # XML 태그 제거하여 텍스트 추출
                    import re
                    text = re.sub(r"<[^>]+>", " ", content)
                    text = re.sub(r"\s+", " ", text).strip()
                    target_text = text
                    break

            # 50,000자 제한
            if len(target_text) > 50000:
                target_text = target_text[:50000] + "\n... (50,000자 초과로 잘림)"

            return target_text, rcept_no

        except Exception:
            return "", rcept_no
