"""시장 데이터 수집기 (yfinance + pykrx)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from .base import BaseCollector
from models.schemas import (
    CollectorStatus,
    MarketResult,
    StockPrice,
    Valuation,
)


class MarketCollector(BaseCollector):
    """주가 및 밸류에이션 데이터 수집기."""

    @property
    def name(self) -> str:
        return "MarketCollector"

    async def collect(self, context: dict[str, Any]) -> MarketResult:
        """시장 데이터를 수집한다.

        context 필요 키:
            - stock_code (str): 종목코드 (예: "005930")
            - corp_name (str, optional): 기업명
            - period_days (int, optional): 주가 조회 기간 (기본: 365)
        """
        stock_code = context.get("stock_code", "")
        corp_name = context.get("corp_name", context.get("company_name", ""))
        period_days = context.get("period_days", 365)

        self.update_status(
            CollectorStatus.RUNNING, f"{corp_name}({stock_code}) 시장 데이터 수집"
        )

        result = MarketResult(stock_code=stock_code, corp_name=corp_name)

        # yfinance로 주가 + 밸류에이션
        yf_prices, yf_valuation = await self._fetch_yfinance(
            stock_code, period_days
        )

        # pykrx로 보완
        krx_prices, krx_valuation = await self._fetch_pykrx(
            stock_code, period_days
        )

        # 병합: pykrx 우선(한국 데이터 정확도), yfinance 보완
        result.prices = krx_prices if krx_prices else yf_prices
        result.valuation = self._merge_valuation(krx_valuation, yf_valuation)

        self.update_status(
            CollectorStatus.COMPLETED,
            "시장 데이터 수집 완료",
            len(result.prices),
        )
        return result

    async def _fetch_yfinance(
        self, stock_code: str, period_days: int
    ) -> tuple[list[StockPrice], Valuation | None]:
        """yfinance로 주가 및 밸류에이션 수집."""
        try:
            import yfinance as yf
        except ImportError:
            return [], None

        def _sync_fetch():
            # 한국 주식 ticker 변환: 005930 → 005930.KS (유가증권) or .KQ (코스닥)
            ticker_ks = yf.Ticker(f"{stock_code}.KS")
            info = ticker_ks.info or {}

            # KS에서 못 찾으면 KQ 시도
            if not info.get("regularMarketPrice"):
                ticker_ks = yf.Ticker(f"{stock_code}.KQ")
                info = ticker_ks.info or {}

            # 주가
            end = datetime.now()
            start = end - timedelta(days=period_days)
            hist = ticker_ks.history(start=start.strftime("%Y-%m-%d"),
                                     end=end.strftime("%Y-%m-%d"))
            prices = []
            for date_idx, row in hist.iterrows():
                prices.append(StockPrice(
                    date=str(date_idx.date()),
                    open=round(row.get("Open", 0), 0),
                    high=round(row.get("High", 0), 0),
                    low=round(row.get("Low", 0), 0),
                    close=round(row.get("Close", 0), 0),
                    volume=int(row.get("Volume", 0)),
                ))

            # 밸류에이션
            market_cap_raw = info.get("marketCap", 0)
            valuation = Valuation(
                per=info.get("trailingPE"),
                pbr=info.get("priceToBook"),
                eps=info.get("trailingEps"),
                dividend_yield=info.get("dividendYield"),
                market_cap=round(market_cap_raw / 1e8, 1) if market_cap_raw else None,
            )
            return prices, valuation

        return await asyncio.to_thread(_sync_fetch)

    async def _fetch_pykrx(
        self, stock_code: str, period_days: int
    ) -> tuple[list[StockPrice], Valuation | None]:
        """pykrx로 KRX 직접 주가 수집."""
        try:
            from pykrx import stock as krx_stock
        except ImportError:
            return [], None

        def _sync_fetch():
            end = datetime.now()
            start = end - timedelta(days=period_days)
            start_str = start.strftime("%Y%m%d")
            end_str = end.strftime("%Y%m%d")

            # OHLCV
            try:
                df = krx_stock.get_market_ohlcv(start_str, end_str, stock_code)
            except Exception:
                return [], None

            prices = []
            for date_idx, row in df.iterrows():
                prices.append(StockPrice(
                    date=str(date_idx.date()) if hasattr(date_idx, "date") else str(date_idx),
                    open=float(row.get("시가", 0)),
                    high=float(row.get("고가", 0)),
                    low=float(row.get("저가", 0)),
                    close=float(row.get("종가", 0)),
                    volume=int(row.get("거래량", 0)),
                ))

            # 밸류에이션 (최근 거래일)
            valuation = None
            try:
                fund = krx_stock.get_market_fundamental(end_str, end_str, stock_code)
                if not fund.empty:
                    row = fund.iloc[0]
                    valuation = Valuation(
                        per=float(row.get("PER", 0)) or None,
                        pbr=float(row.get("PBR", 0)) or None,
                        eps=float(row.get("EPS", 0)) or None,
                        bps=float(row.get("BPS", 0)) or None,
                        dividend_yield=float(row.get("DIV", 0)) or None,
                    )
            except Exception:
                pass

            return prices, valuation

        return await asyncio.to_thread(_sync_fetch)

    @staticmethod
    def _merge_valuation(
        primary: Valuation | None, secondary: Valuation | None
    ) -> Valuation | None:
        """두 밸류에이션 소스 병합. primary(pykrx) 우선."""
        if not primary and not secondary:
            return None
        if not primary:
            return secondary
        if not secondary:
            return primary
        # primary 값이 없으면 secondary로 채움
        return Valuation(
            per=primary.per or secondary.per,
            pbr=primary.pbr or secondary.pbr,
            eps=primary.eps or secondary.eps,
            bps=primary.bps or secondary.bps,
            dividend_yield=primary.dividend_yield or secondary.dividend_yield,
            market_cap=primary.market_cap or secondary.market_cap,
        )
