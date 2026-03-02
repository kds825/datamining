"""데이터 수집 결과 스키마."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


# ── 상태 ──────────────────────────────────────────────

class CollectorStatus(str, Enum):
    PENDING = "대기"
    RUNNING = "수집 중"
    COMPLETED = "완료"
    FAILED = "실패"


class CollectorProgress(BaseModel):
    collector_name: str
    status: CollectorStatus = CollectorStatus.PENDING
    message: str = ""
    items_collected: int = 0


# ── DART 관련 ─────────────────────────────────────────

class CompanyInfo(BaseModel):
    """기업 개황."""
    corp_code: str = ""
    corp_name: str = ""
    stock_code: str = ""
    ceo_nm: str = ""
    corp_cls: str = ""          # Y:유가, K:코스닥, N:코넥스, E:기타
    est_dt: str = ""            # 설립일
    acc_mt: str = ""            # 결산월
    adres: str = ""             # 주소
    hm_url: str = ""            # 홈페이지
    induty_code: str = ""       # 업종코드


class FinancialStatement(BaseModel):
    """재무제표 항목."""
    rcept_no: str = ""          # 접수번호
    bsns_year: str = ""         # 사업연도
    account_nm: str = ""        # 계정명
    thstrm_amount: str = ""     # 당기금액
    frmtrm_amount: str = ""     # 전기금액
    bfefrmtrm_amount: str = ""  # 전전기금액
    sj_nm: str = ""             # 재무제표구분 (BS/IS/CF)
    ord: str = ""               # DART 공시 순서


class Disclosure(BaseModel):
    """공시 정보."""
    rcept_no: str = ""
    rcept_dt: str = ""
    report_nm: str = ""
    corp_name: str = ""
    flr_nm: str = ""            # 공시제출인
    rm: str = ""                # 비고


class YearlyFinancials(BaseModel):
    """연도별 재무제표."""
    bsns_year: str = ""
    reprt_code: str = ""
    financials: list[FinancialStatement] = Field(default_factory=list)


class DartResult(BaseModel):
    """DART 수집 결과."""
    company_info: CompanyInfo | None = None
    financials: list[FinancialStatement] = Field(default_factory=list)
    multi_year_financials: list[YearlyFinancials] = Field(default_factory=list)
    disclosures: list[Disclosure] = Field(default_factory=list)
    major_shareholders: list[dict[str, Any]] = Field(default_factory=list)
    executives: list[dict[str, Any]] = Field(default_factory=list)
    business_description: str = ""
    business_description_rcept_no: str = ""
    bsns_year: str = ""             # 실제 사용된 사업연도
    reprt_code: str = ""            # 보고서코드
    disclosure_bgn_de: str = ""     # 공시 조회 시작일 (YYYYMMDD)
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )


# ── 시장 데이터 ──────────────────────────────────────

class StockPrice(BaseModel):
    """일별 주가."""
    date: str
    open: float = 0
    high: float = 0
    low: float = 0
    close: float = 0
    volume: int = 0


class Valuation(BaseModel):
    """밸류에이션 지표."""
    per: float | None = None
    pbr: float | None = None
    eps: float | None = None
    bps: float | None = None
    dividend_yield: float | None = None
    market_cap: float | None = None  # 억원


class MarketResult(BaseModel):
    """시장 데이터 수집 결과."""
    stock_code: str = ""
    corp_name: str = ""
    prices: list[StockPrice] = Field(default_factory=list)
    valuation: Valuation | None = None
    sector_peers: list[dict[str, Any]] = Field(default_factory=list)
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )


# ── 뉴스 ─────────────────────────────────────────────

class NewsArticle(BaseModel):
    """뉴스 기사."""
    title: str = ""
    description: str = ""
    link: str = ""
    pub_date: str = ""
    source: str = ""


class NewsResult(BaseModel):
    """뉴스 수집 결과."""
    query: str = ""
    articles: list[NewsArticle] = Field(default_factory=list)
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )


# ── 산업 ─────────────────────────────────────────────

class IndustryData(BaseModel):
    """산업 통계 데이터."""
    indicator: str = ""
    value: str = ""
    unit: str = ""
    period: str = ""
    source: str = ""


class IndustryResult(BaseModel):
    """산업 데이터 수집 결과."""
    industry_name: str = ""
    industry_code: str = ""
    data_points: list[IndustryData] = Field(default_factory=list)
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )


# ── 홈페이지 분석 ───────────────────────────────────

class HomepageResult(BaseModel):
    """홈페이지 분석 결과."""
    url: str = ""
    title: str = ""
    meta_description: str = ""
    meta_keywords: str = ""
    headings: list[str] = Field(default_factory=list)
    nav_items: list[str] = Field(default_factory=list)
    main_text: str = ""
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )


# ── 통합 결과 ────────────────────────────────────────

class CollectionResult(BaseModel):
    """전체 수집 결과."""
    company_name: str
    dart: DartResult | None = None
    market: MarketResult | None = None
    news: NewsResult | None = None
    industry: IndustryResult | None = None
    homepage: HomepageResult | None = None
    errors: list[str] = Field(default_factory=list)
    collected_at: str = Field(
        default_factory=lambda: datetime.now().isoformat()
    )
