"""Datamining Streamlit UI."""

import asyncio
import streamlit as st
from datetime import datetime

from collectors.dart import DartCollector
from agent import DataminingAgent


st.set_page_config(page_title="투자 데이터 수집기", page_icon="📊", layout="wide")

# ── 스타일 ──────────────────────────────────────────
st.markdown("""
<style>
    .metric-card {
        background: #f8f9fa;
        border-radius: 8px;
        padding: 16px;
        margin: 4px 0;
        border-left: 4px solid #D04A02;
    }
    .section-header {
        color: #D04A02;
        font-size: 1.2rem;
        font-weight: 700;
        margin-top: 1.5rem;
    }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] {
        background: #f0f0f0;
        border-radius: 6px 6px 0 0;
        padding: 8px 20px;
    }
</style>
""", unsafe_allow_html=True)

st.title("📊 투자 데이터 수집기")
st.caption("기업명을 입력하면 DART, 시장, 뉴스 데이터를 자동 수집합니다.")

REPRT_CODE_MAP = {
    "11011": "사업보고서",
    "11012": "반기보고서",
    "11013": "1분기보고서",
    "11014": "3분기보고서",
}

QUARTER_SHORT = {
    "11011": "4Q",
    "11013": "1Q",
    "11012": "2Q",
    "11014": "3Q",
}

QUARTER_OPTIONS = {
    "사업보고서 (4Q)": "11011",
    "1분기보고서 (1Q)": "11013",
    "반기보고서 (2Q)": "11012",
    "3분기보고서 (3Q)": "11014",
}

REPRT_TO_QUARTER_LABEL = {v: k for k, v in QUARTER_OPTIONS.items()}

LLM_PROVIDERS = {
    "Ollama (로컬)": {
        "model": "llama3.1:8b",
        "base_url": "http://localhost:11434/v1",
    },
    "OpenAI": {
        "model": "gpt-4o",
        "base_url": "https://api.openai.com/v1",
    },
    "Gemini": {
        "model": "gemini-2.0-flash",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    },
    "LM Studio (로컬)": {
        "model": "local-model",
        "base_url": "http://localhost:1234/v1",
    },
    "사용자 정의": {
        "model": "",
        "base_url": "",
    },
}


def format_amount(value: str) -> str:
    if not value:
        return "-"
    cleaned = value.replace(",", "").strip()
    if not cleaned or cleaned == "-":
        return value
    try:
        return f"{int(cleaned):,}"
    except ValueError:
        try:
            return f"{float(cleaned):,.2f}"
        except ValueError:
            return value


def _get_year_quarter_label(bsns_year: str, reprt_code: str) -> str:
    q = QUARTER_SHORT.get(reprt_code, "")
    if q:
        return f"{bsns_year}년 {q}"
    return f"{bsns_year}년 {REPRT_CODE_MAP.get(reprt_code, reprt_code)}"


def _get_llm_overrides() -> dict:
    overrides = {}
    if st.session_state.get("llm_model"):
        overrides["model"] = st.session_state["llm_model"]
    if st.session_state.get("llm_base_url"):
        overrides["base_url"] = st.session_state["llm_base_url"]
    if "llm_temperature" in st.session_state:
        overrides["temperature"] = st.session_state["llm_temperature"]
    if "llm_max_tokens" in st.session_state:
        overrides["max_tokens"] = st.session_state["llm_max_tokens"]
    return overrides


def _sort_financials_by_ord(financials):
    """DART ord 필드 기준으로 sj_nm 그룹 내 정렬. 매출>원가>매출총이익 순서 보장."""
    def _sort_key(f):
        try:
            return int(f.ord) if f.ord else 9999
        except (ValueError, TypeError):
            return 9999
    # sj_nm 그룹 순서 보존 + 그룹 내 ord 정렬
    sj_order = {}
    for f in financials:
        if f.sj_nm not in sj_order:
            sj_order[f.sj_nm] = len(sj_order)
    return sorted(financials, key=lambda f: (sj_order.get(f.sj_nm, 99), _sort_key(f)))


# ── 사이드바 입력 ────────────────────────────────────
with st.sidebar:
    st.header("🔍 수집 설정")
    company_name = st.text_input("기업명", value="삼성전자", placeholder="예: 삼성전자")
    stock_code = st.text_input("종목코드 (선택)", value="", placeholder="예: 005930")
    industry = st.text_input("산업 (선택)", value="", placeholder="예: 반도체")
    news_keywords = st.text_input("뉴스 키워드 (선택)", value="", placeholder="쉼표 구분: M&A, 실적")

    with st.expander("🤖 LLM 설정"):
        llm_provider = st.selectbox(
            "프로바이더", list(LLM_PROVIDERS.keys()), key="llm_provider",
        )
        defaults = LLM_PROVIDERS[llm_provider]
        st.text_input("모델명", value=defaults["model"], key="llm_model")
        st.text_input("Base URL", value=defaults["base_url"], key="llm_base_url")
        st.slider("Temperature", 0.0, 2.0, 0.3, 0.1, key="llm_temperature")
        st.number_input("Max Tokens", 256, 32768, 4096, 256, key="llm_max_tokens")
        st.caption("API Key는 .env 파일에서 관리됩니다.")

    st.divider()
    run_btn = st.button("🚀 수집 시작", use_container_width=True, type="primary")


# ── 수집 실행 ────────────────────────────────────────
if run_btn and company_name:
    DartCollector._corp_code_map = None
    agent = DataminingAgent()
    kw_list = [k.strip() for k in news_keywords.split(",") if k.strip()] if news_keywords else []

    progress_bar = st.progress(0, text="수집 준비 중...")
    steps = {"DART": 0.3, "Market": 0.5, "News": 0.65, "Industry": 0.8, "Homepage": 0.95}

    def on_progress(name: str, message: str):
        pct = steps.get(name, 0.5)
        progress_bar.progress(pct, text=f"{name}: {message}")

    result = asyncio.run(
        agent.run(
            company_name,
            stock_code=stock_code,
            industry=industry,
            news_keywords=kw_list,
            progress_callback=on_progress,
        )
    )
    progress_bar.progress(1.0, text="수집 완료!")
    st.session_state["result"] = result
    st.session_state["company"] = company_name


# ── 결과 표시 ────────────────────────────────────────
if "result" in st.session_state:
    result = st.session_state["result"]
    company = st.session_state["company"]

    if result.errors:
        for err in result.errors:
            st.warning(err)

    tabs = st.tabs([
        "📋 기업개황", "💰 재무제표", "📈 시장 데이터",
        "📰 뉴스", "👥 주주/임원", "📄 공시",
        "📝 사업의 내용", "🌐 홈페이지 분석", "🤖 AI 분석",
    ])

    # ── 기업개황 탭 ──────────────────────────────────
    with tabs[0]:
        if result.dart and result.dart.company_info:
            st.caption("📅 기준일: DART 실시간 등록 정보")
            ci = result.dart.company_info
            c1, c2, c3 = st.columns(3)
            c1.metric("기업명", ci.corp_name or "-")
            c2.metric("종목코드", ci.stock_code or "-")
            c3.metric("대표이사", ci.ceo_nm or "-")

            c4, c5, c6 = st.columns(3)
            c4.metric("설립일", ci.est_dt or "-")
            c5.metric("결산월", f"{ci.acc_mt}월" if ci.acc_mt else "-")
            cls_map = {"Y": "유가증권", "K": "코스닥", "N": "코넥스", "E": "기타"}
            c6.metric("시장구분", cls_map.get(ci.corp_cls, ci.corp_cls or "-"))

            st.markdown(f"**주소:** {ci.adres}")
            if ci.hm_url:
                st.markdown(f"**홈페이지:** {ci.hm_url}")
        else:
            st.info("DART 기업개황 데이터가 없습니다. DART API 키를 확인하세요.")

    # ── 재무제표 탭 (@st.fragment → 내부 조작이 전체 페이지를 rerun하지 않음) ──
    with tabs[1]:
        @st.fragment
        def _financial_tab():
            result = st.session_state["result"]
            if not (result.dart and result.dart.financials):
                st.info("재무제표 데이터가 없습니다.")
                return

            cur_year = result.dart.bsns_year
            cur_reprt = result.dart.reprt_code
            base_label = _get_year_quarter_label(cur_year, cur_reprt)
            fs_label = "연결" if st.session_state.get("_fs_div", "CFS") == "CFS" else "별도"
            st.caption(f"📅 현재 기준일: {base_label} | {fs_label}재무제표")

            # ── 기준일 / 재무제표 유형 변경 ─────────────
            with st.expander("📅 기준일 · 재무제표 유형 변경", expanded=False):
                with st.form("refetch_form"):
                    current_yr = datetime.now().year
                    year_options = [str(y) for y in range(current_yr, current_yr - 6, -1)]
                    fc1, fc2, fc3 = st.columns(3)
                    with fc1:
                        new_year = st.selectbox(
                            "연도", year_options,
                            index=year_options.index(cur_year) if cur_year in year_options else 0,
                        )
                    with fc2:
                        quarter_keys = list(QUARTER_OPTIONS.keys())
                        cur_q_label = REPRT_TO_QUARTER_LABEL.get(cur_reprt, quarter_keys[0])
                        new_quarter_label = st.selectbox(
                            "분기", quarter_keys,
                            index=quarter_keys.index(cur_q_label) if cur_q_label in quarter_keys else 0,
                        )
                    with fc3:
                        fs_div_options = {"연결재무제표": "CFS", "별도재무제표": "OFS"}
                        cur_fs = st.session_state.get("_fs_div", "CFS")
                        cur_fs_label = "연결재무제표" if cur_fs == "CFS" else "별도재무제표"
                        new_fs_label = st.selectbox(
                            "재무제표 유형",
                            list(fs_div_options.keys()),
                            index=list(fs_div_options.keys()).index(cur_fs_label),
                        )
                    new_reprt_code = QUARTER_OPTIONS[new_quarter_label]
                    new_fs_div = fs_div_options[new_fs_label]
                    q_short = QUARTER_SHORT.get(new_reprt_code, "")
                    st.caption(
                        f"변경 시: {new_year}년 {q_short} ({new_fs_label}) → "
                        f"{int(new_year)-1}년 {q_short} → {int(new_year)-2}년 {q_short}"
                    )
                    submitted = st.form_submit_button("🔄 재조회", use_container_width=True)

                if submitted and result.dart.company_info:
                    corp_code = result.dart.company_info.corp_code
                    with st.spinner(f"{new_year}년 {q_short} {new_fs_label} 조회 중..."):
                        async def _do_refetch():
                            collector = DartCollector()
                            multi = await collector._fetch_multi_year_financials(
                                corp_code, int(new_year), new_reprt_code, 3,
                                fs_div=new_fs_div,
                            )
                            await collector.close()
                            return multi

                        new_multi = asyncio.run(_do_refetch())
                        if new_multi:
                            result.dart.multi_year_financials = new_multi
                            result.dart.financials = new_multi[0].financials
                            result.dart.bsns_year = new_year
                            result.dart.reprt_code = new_reprt_code
                            st.session_state["result"] = result
                            st.session_state["_fs_div"] = new_fs_div
                            st.rerun()
                        else:
                            st.error(f"{new_year}년 {q_short} {new_fs_label} 데이터가 없습니다.")

            # ── 주요 지표 카드 ────────────────────────
            fins = _sort_financials_by_ord(result.dart.financials)
            key_names = ["매출액", "영업이익", "당기순이익", "자산총계", "부채총계", "자본총계"]
            key_items = {}
            for f in fins:
                if f.account_nm in key_names and f.account_nm not in key_items:
                    key_items[f.account_nm] = f

            if key_items:
                st.markdown('<p class="section-header">주요 재무지표</p>', unsafe_allow_html=True)
                cols = st.columns(3)
                for i, name in enumerate(key_names):
                    if name in key_items:
                        item = key_items[name]
                        try:
                            val = int(item.thstrm_amount.replace(",", "")) / 1e8
                            display = f"{val:,.0f}억원"
                        except (ValueError, AttributeError):
                            display = item.thstrm_amount or "-"
                        cols[i % 3].metric(name, display)

            # ── 3개년 비교 테이블 (DART ord 순서) ─────
            if result.dart.multi_year_financials:
                st.markdown('<p class="section-header">3개년 비교 재무제표</p>', unsafe_allow_html=True)

                multi = result.dart.multi_year_financials
                reprt_code_used = result.dart.reprt_code

                latest_sorted = _sort_financials_by_ord(multi[0].financials)
                ordered_keys: list[tuple[str, str]] = []
                seen_keys: set[tuple[str, str]] = set()
                for f in latest_sorted:
                    key = (f.sj_nm, f.account_nm)
                    if key not in seen_keys:
                        ordered_keys.append(key)
                        seen_keys.add(key)

                for yf in multi[1:]:
                    for f in _sort_financials_by_ord(yf.financials):
                        key = (f.sj_nm, f.account_nm)
                        if key not in seen_keys:
                            ordered_keys.append(key)
                            seen_keys.add(key)

                year_amount_map: dict[tuple[str, str], dict[str, str]] = {}
                all_sj_nms: set[str] = set()
                for yf in multi:
                    for f in yf.financials:
                        key = (f.sj_nm, f.account_nm)
                        if key not in year_amount_map:
                            year_amount_map[key] = {}
                        year_amount_map[key][yf.bsns_year] = f.thstrm_amount
                        all_sj_nms.add(f.sj_nm)

                sj_filter_multi = st.selectbox(
                    "재무제표 구분 (3개년)",
                    ["전체"] + sorted(all_sj_nms),
                    key="sj_filter_multi",
                )

                col_labels = [
                    _get_year_quarter_label(yf.bsns_year, reprt_code_used)
                    for yf in multi
                ]

                multi_rows = []
                for sj_nm, account_nm in ordered_keys:
                    if sj_filter_multi != "전체" and sj_nm != sj_filter_multi:
                        continue
                    year_vals = year_amount_map.get((sj_nm, account_nm), {})
                    row = {"구분": sj_nm, "계정명": account_nm}
                    for yf, label in zip(multi, col_labels):
                        row[label] = format_amount(year_vals.get(yf.bsns_year, ""))
                    multi_rows.append(row)

                st.dataframe(multi_rows, use_container_width=True, height=400)

            with st.expander("현재 연도 상세 재무제표"):
                sj_filter = st.selectbox(
                    "재무제표 구분",
                    ["전체"] + sorted(set(f.sj_nm for f in fins if f.sj_nm)),
                )
                rows = []
                for f in fins:
                    if sj_filter != "전체" and f.sj_nm != sj_filter:
                        continue
                    rows.append({
                        "구분": f.sj_nm,
                        "계정명": f.account_nm,
                        "당기": format_amount(f.thstrm_amount),
                        "전기": format_amount(f.frmtrm_amount),
                        "전전기": format_amount(f.bfefrmtrm_amount),
                    })
                st.dataframe(rows, use_container_width=True, height=400)

        _financial_tab()

    # ── 시장 데이터 탭 ───────────────────────────────
    with tabs[2]:
        if result.market:
            mr = result.market
            st.caption(f"📅 수집 시점: {mr.collected_at[:10]}")

            if mr.valuation:
                v = mr.valuation
                st.markdown('<p class="section-header">밸류에이션</p>', unsafe_allow_html=True)
                vc1, vc2, vc3, vc4 = st.columns(4)
                vc1.metric("PER", f"{v.per:.1f}" if v.per else "-")
                vc2.metric("PBR", f"{v.pbr:.2f}" if v.pbr else "-")
                vc3.metric("EPS", f"{v.eps:,.0f}" if v.eps else "-")
                vc4.metric("BPS", f"{v.bps:,.0f}" if v.bps else "-")

                vc5, vc6, _ , __ = st.columns(4)
                vc5.metric("배당수익률", f"{v.dividend_yield:.2f}%" if v.dividend_yield else "-")
                vc6.metric("시가총액", f"{v.market_cap:,.0f}억원" if v.market_cap else "-")

            if mr.prices:
                st.markdown('<p class="section-header">주가 추이</p>', unsafe_allow_html=True)
                import pandas as pd
                pdf = pd.DataFrame([
                    {"날짜": p.date, "종가": p.close, "거래량": p.volume}
                    for p in mr.prices
                ])
                pdf["날짜"] = pd.to_datetime(pdf["날짜"])
                pdf = pdf.set_index("날짜")

                st.line_chart(pdf["종가"])
                with st.expander("거래량 차트"):
                    st.bar_chart(pdf["거래량"])
                with st.expander("주가 데이터 테이블"):
                    st.dataframe(pdf.sort_index(ascending=False), height=300)
        else:
            st.info("시장 데이터가 없습니다.")

    # ── 뉴스 탭 ─────────────────────────────────────
    with tabs[3]:
        if result.news and result.news.articles:
            st.caption(f"📅 수집 시점: {result.news.collected_at[:10]}")
            st.markdown(f'<p class="section-header">뉴스 {len(result.news.articles)}건</p>', unsafe_allow_html=True)
            for article in result.news.articles:
                with st.container():
                    st.markdown(f"**[{article.title}]({article.link})**")
                    if article.description:
                        st.caption(article.description[:200])
                    st.caption(f"📅 {article.pub_date}  |  📰 {article.source}")
                    st.divider()
        else:
            st.info("뉴스 데이터가 없습니다.")

    # ── 주주/임원 탭 ────────────────────────────────
    with tabs[4]:
        if result.dart:
            base_label = _get_year_quarter_label(
                result.dart.bsns_year, result.dart.reprt_code
            )
            st.caption(f"📅 기준일: {base_label}")
            if result.dart.major_shareholders:
                st.markdown('<p class="section-header">대주주 현황</p>', unsafe_allow_html=True)
                sh_rows = []
                for s in result.dart.major_shareholders:
                    sh_rows.append({
                        "성명": s.get("nm", ""),
                        "관계": s.get("relate", ""),
                        "보유주식수": s.get("bsis_posesn_stock_co", ""),
                        "지분율(%)": s.get("bsis_posesn_stock_qota_rt", ""),
                    })
                st.dataframe(sh_rows, use_container_width=True)

            if result.dart.executives:
                st.markdown('<p class="section-header">임원 현황</p>', unsafe_allow_html=True)
                ex_rows = []
                for e in result.dart.executives:
                    ex_rows.append({
                        "성명": e.get("nm", ""),
                        "직위": e.get("ofcps", ""),
                        "등기여부": e.get("rgist_exctv_at", ""),
                        "담당업무": e.get("chrg_job", ""),
                    })
                st.dataframe(ex_rows, use_container_width=True)
        else:
            st.info("주주/임원 데이터가 없습니다.")

    # ── 공시 탭 ─────────────────────────────────────
    with tabs[5]:
        if result.dart and result.dart.disclosures:
            bgn = result.dart.disclosure_bgn_de
            bgn_fmt = f"{bgn[:4]}-{bgn[4:6]}-{bgn[6:]}" if len(bgn) == 8 else bgn
            st.caption(f"📅 조회 기간: {bgn_fmt} ~ 오늘")
            st.markdown(f'<p class="section-header">최근 공시 {len(result.dart.disclosures)}건</p>', unsafe_allow_html=True)
            disc_rows = []
            for d in result.dart.disclosures:
                disc_rows.append({
                    "접수일": d.rcept_dt,
                    "보고서명": d.report_nm,
                    "제출인": d.flr_nm,
                    "비고": d.rm,
                })
            st.dataframe(disc_rows, use_container_width=True)
        else:
            st.info("공시 데이터가 없습니다.")

    # ── 사업의 내용 탭 (LLM 요약) ─────────────────────
    with tabs[6]:
        if result.dart and result.dart.business_description:
            rcept_no = result.dart.business_description_rcept_no
            st.caption(f"📅 출처: 사업보고서 (접수번호: {rcept_no})")
            st.markdown('<p class="section-header">사업의 내용</p>', unsafe_allow_html=True)

            raw_text = result.dart.business_description

            summary_key = f"biz_summary_{rcept_no}"
            if summary_key in st.session_state:
                st.markdown("### AI 요약")
                st.markdown(st.session_state[summary_key])
                st.divider()
            else:
                if st.button("🤖 AI 요약 생성", key="biz_summary_btn"):
                    with st.spinner("사업 내용을 요약하고 있습니다..."):
                        try:
                            from services.llm_service import get_llm_service
                            llm = get_llm_service(**_get_llm_overrides())
                            summary_prompt = f"""다음은 기업의 사업보고서에서 추출한 '사업의 내용'입니다.
이 내용을 투자자 관점에서 핵심만 요약해 주세요.

요약 형식:
1. 주요 사업 영역 (3-5개 bullet point)
2. 핵심 제품/서비스
3. 매출 구조 및 수익원
4. 경쟁 환경 및 시장 위치
5. 주요 리스크 요인

---
{raw_text[:8000]}
"""
                            summary = asyncio.run(llm.generate(summary_prompt))
                            st.session_state[summary_key] = summary
                            st.rerun()
                        except Exception as e:
                            st.error(f"AI 요약 실패: {e}")
                            st.info("LLM 연결을 확인하세요. Ollama: `ollama serve` 실행 필요")

            with st.expander("원문 보기", expanded=False):
                st.text_area(
                    "사업의 내용 전문",
                    value=raw_text,
                    height=600,
                    disabled=True,
                    label_visibility="collapsed",
                )
        else:
            st.info("사업의 내용 데이터가 없습니다. 사업보고서가 제출된 기업만 조회 가능합니다.")

    # ── 홈페이지 분석 탭 ─────────────────────────────
    with tabs[7]:
        if result.homepage and result.homepage.url:
            hp = result.homepage
            st.caption(f"📅 수집 시점: {hp.collected_at[:10]}")
            st.markdown(f"**분석 URL:** {hp.url}")

            if hp.title:
                st.markdown(f"**페이지 제목:** {hp.title}")

            if hp.meta_description or hp.meta_keywords:
                st.markdown('<p class="section-header">메타 정보</p>', unsafe_allow_html=True)
                if hp.meta_description:
                    st.markdown(f"**설명:** {hp.meta_description}")
                if hp.meta_keywords:
                    st.markdown(f"**키워드:** {hp.meta_keywords}")

            if hp.nav_items:
                st.markdown('<p class="section-header">네비게이션 구조</p>', unsafe_allow_html=True)
                st.write(" | ".join(hp.nav_items))

            if hp.headings:
                st.markdown('<p class="section-header">주요 헤딩</p>', unsafe_allow_html=True)
                for heading in hp.headings:
                    st.markdown(f"- {heading}")

            if hp.main_text:
                st.markdown('<p class="section-header">주요 내용</p>', unsafe_allow_html=True)
                with st.expander("홈페이지 텍스트 내용 보기", expanded=False):
                    st.text_area(
                        "홈페이지 텍스트",
                        value=hp.main_text,
                        height=400,
                        disabled=True,
                        label_visibility="collapsed",
                    )
        else:
            st.info("홈페이지 분석 데이터가 없습니다. DART에 등록된 홈페이지 URL이 필요합니다.")

    # ── AI 분석 탭 ───────────────────────────────────
    with tabs[8]:
        st.markdown('<p class="section-header">AI 기업 분석</p>', unsafe_allow_html=True)
        st.caption("수집된 데이터를 기반으로 LLM이 분석합니다. 사이드바에서 LLM 프로바이더를 설정하세요.")

        def _build_analysis_context() -> str:
            parts = [f"# {company} 기업 분석 데이터\n"]

            if result.dart and result.dart.company_info:
                ci = result.dart.company_info
                parts.append(f"## 기업 개황\n- 기업명: {ci.corp_name}\n- 종목코드: {ci.stock_code}")
                parts.append(f"- 대표이사: {ci.ceo_nm}\n- 설립일: {ci.est_dt}\n- 주소: {ci.adres}")

            if result.dart and result.dart.financials:
                parts.append("\n## 주요 재무제표")
                lbl = _get_year_quarter_label(result.dart.bsns_year, result.dart.reprt_code)
                parts.append(f"기준: {lbl}")
                key_names = ["매출액", "영업이익", "당기순이익", "자산총계", "부채총계", "자본총계"]
                for f in result.dart.financials:
                    if f.account_nm in key_names:
                        parts.append(f"- {f.account_nm}: 당기 {f.thstrm_amount}, 전기 {f.frmtrm_amount}, 전전기 {f.bfefrmtrm_amount}")

            if result.market and result.market.valuation:
                v = result.market.valuation
                parts.append("\n## 밸류에이션")
                parts.append(f"- PER: {v.per}, PBR: {v.pbr}, EPS: {v.eps}, BPS: {v.bps}")
                parts.append(f"- 배당수익률: {v.dividend_yield}%, 시가총액: {v.market_cap}억원")

            if result.news and result.news.articles:
                parts.append("\n## 최근 뉴스 (상위 5건)")
                for article in result.news.articles[:5]:
                    parts.append(f"- [{article.pub_date}] {article.title}")
                    if article.description:
                        parts.append(f"  {article.description[:150]}")

            biz_summary_key = f"biz_summary_{result.dart.business_description_rcept_no}" if result.dart else ""
            if biz_summary_key and biz_summary_key in st.session_state:
                parts.append(f"\n## 사업의 내용 (AI 요약)\n{st.session_state[biz_summary_key]}")
            elif result.dart and result.dart.business_description:
                desc = result.dart.business_description
                parts.append(f"\n## 사업의 내용 (요약)\n{desc[:3000]}")
                if len(desc) > 3000:
                    parts.append("... (이하 생략)")

            return "\n".join(parts)

        st.markdown("**빠른 분석**")
        quick_col1, quick_col2, quick_col3 = st.columns(3)

        quick_prompts = {
            "투자 포인트": "이 기업의 핵심 투자 포인트와 리스크 요인을 3~5개씩 정리해 주세요. 재무 데이터와 뉴스를 근거로 구체적으로 분석해 주세요.",
            "재무 건전성": "이 기업의 재무 건전성을 분석해 주세요. 매출 성장률, 영업이익률, 부채비율, 자산 대비 자본 비율 등을 계산하고 해석해 주세요.",
            "경쟁력 분석": "이 기업의 사업 내용과 시장 데이터를 기반으로 경쟁력을 분석해 주세요. 산업 내 포지셔닝, 차별화 요소, 성장 동력을 평가해 주세요.",
        }

        selected_quick = None
        with quick_col1:
            if st.button("📊 투자 포인트", use_container_width=True):
                selected_quick = "투자 포인트"
        with quick_col2:
            if st.button("💰 재무 건전성", use_container_width=True):
                selected_quick = "재무 건전성"
        with quick_col3:
            if st.button("🏆 경쟁력 분석", use_container_width=True):
                selected_quick = "경쟁력 분석"

        st.markdown("---")
        st.markdown("**자유 질문**")
        user_question = st.text_area(
            "질문을 입력하세요",
            placeholder=f"예: {company}의 향후 성장 전망은 어떤가요?",
            height=100,
            key="ai_question",
        )
        ask_btn = st.button("🤖 AI 분석 실행", use_container_width=True)

        prompt_to_run = None
        if selected_quick:
            prompt_to_run = quick_prompts[selected_quick]
        elif ask_btn and user_question.strip():
            prompt_to_run = user_question.strip()

        if prompt_to_run:
            context_text = _build_analysis_context()
            full_prompt = f"""다음은 {company}에 대한 수집 데이터입니다:

{context_text}

---
분석 요청: {prompt_to_run}
"""
            with st.spinner("AI 분석 중..."):
                try:
                    from services.llm_service import get_llm_service
                    llm = get_llm_service(**_get_llm_overrides())
                    ai_response = asyncio.run(llm.generate(full_prompt))
                    st.markdown("### 분석 결과")
                    st.markdown(ai_response)
                except Exception as e:
                    st.error(f"AI 분석 실패: {e}")
                    st.info(
                        "LLM 연결을 확인하세요. "
                        "Ollama 사용 시: `ollama serve` 실행 후 `ollama pull llama3.1:8b`"
                    )
