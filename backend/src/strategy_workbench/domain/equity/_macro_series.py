"""화면에 여는 매크로 계열 — 원장 `rules_s28.OPEN_SERIES` 의 생성물(N-111).

손으로 고치지 않는다. `backend/` 에서 `uv run python scripts/sync_macro_series.py` 로 다시 만든다.
"""

from __future__ import annotations

from ._models import MacroSeries

OPEN_MACRO_SERIES: tuple[MacroSeries, ...] = (
    MacroSeries(
        "vkospi", "코스피200 변동성지수", "pt", "D",
        1, 0, "krx_drv", "volatility",
    ),
    MacroSeries(
        "ktb_fut_index", "국채선물지수", "pt", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "ktb10_fut_index", "10년 국채선물지수", "pt", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "usd_fut_index", "미국달러선물지수", "pt", "D",
        1, 0, "krx_drv", "fx",
    ),
    MacroSeries(
        "krx_gold_index", "KRX 금현물지수", "pt", "D",
        1, 0, "krx_drv", "commodity",
    ),
    MacroSeries(
        "k200_basis_pct", "코스피200 선물 베이시스", "%", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "k200_fut_oi", "코스피200 선물 미결제", "계약", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "k200_pcr_volume", "코스피200 옵션 풋콜 비율(거래량)", "배", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "k200_pcr_oi", "코스피200 옵션 풋콜 비율(미결제)", "배", "D",
        1, 0, "krx_drv", None,
    ),
    MacroSeries(
        "ktb1y", "국고채 1년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb2y", "국고채 2년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb3y", "국고채 3년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb5y", "국고채 5년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb10y", "국고채 10년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb20y", "국고채 20년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb30y", "국고채 30년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "ktb50y", "국고채 50년", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "corp3y_aa", "회사채 3년 AA-", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "corp3y_bbb", "회사채 3년 BBB-", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "cd91", "CD 91일", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "cp91", "CP 91일", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "call1d", "콜 1일", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "koribor3m", "KORIBOR 3개월", "%", "D",
        0, 1, "ecos", "rate",
    ),
    MacroSeries(
        "kofr", "KOFR", "%", "D",
        1, 1, "ecos", "rate",
    ),
    MacroSeries(
        "bok_base_rate", "한국은행 기준금리", "%", "D",
        6, 1, "ecos", "rate",
    ),
    MacroSeries(
        "usdkrw_basic", "원/달러 매매기준율", "원", "D",
        0, 1, "ecos", "fx",
    ),
    MacroSeries(
        "usdkrw_close", "원/달러 종가(15:30)", "원", "D",
        0, 1, "ecos", "fx",
    ),
    MacroSeries(
        "cpi", "소비자물가지수", "지수", "M",
        10, 1, "ecos", None,
    ),
    MacroSeries(
        "ppi", "생산자물가지수", "지수", "M",
        30, 1, "ecos", None,
    ),
    MacroSeries(
        "exports", "수출 금액", None, "M",
        25, 1, "ecos", None,
    ),
    MacroSeries(
        "imports", "수입 금액", None, "M",
        25, 1, "ecos", None,
    ),
    MacroSeries(
        "fx_reserves", "외환보유액", None, "M",
        10, 1, "ecos", None,
    ),
    MacroSeries(
        "unemployment", "실업률(원계열)", "%", "M",
        25, 1, "ecos", None,
    ),
    MacroSeries(
        "consumer_sentiment", "소비자심리지수", "지수", "M",
        5, 1, "ecos", None,
    ),
    MacroSeries(
        "spx", "S&P500", "pt", "D",
        1, 0, "kis_ovs", "equity",
    ),
    MacroSeries(
        "nasdaq", "나스닥 종합", "pt", "D",
        1, 0, "kis_ovs", "equity",
    ),
    MacroSeries(
        "ndx", "나스닥100", "pt", "D",
        1, 0, "kis_ovs", "equity",
    ),
    MacroSeries(
        "sox", "필라델피아 반도체", "pt", "D",
        1, 0, "kis_ovs", "equity",
    ),
    MacroSeries(
        "vix", "VIX", "pt", "D",
        1, 0, "kis_ovs", "volatility",
    ),
    MacroSeries(
        "dax", "독일 DAX", "pt", "D",
        1, 0, "kis_ovs", "equity",
    ),
    MacroSeries(
        "us10y", "미국 국채 10년", "%", "D",
        1, 0, "kis_ovs", "rate",
    ),
    MacroSeries(
        "us30y", "미국 국채 30년", "%", "D",
        1, 0, "kis_ovs", "rate",
    ),
    MacroSeries(
        "us1y", "미국 국채 1년", "%", "D",
        1, 0, "kis_ovs", "rate",
    ),
    MacroSeries(
        "shanghai", "상해종합", "pt", "D",
        0, 1, "kis_ovs", "equity",
    ),
    MacroSeries(
        "hangseng", "항셍", "pt", "D",
        0, 1, "kis_ovs", "equity",
    ),
    MacroSeries(
        "nikkei", "니케이225", "pt", "D",
        0, 1, "kis_ovs", "equity",
    ),
    MacroSeries(
        "taiex", "대만가권", "pt", "D",
        0, 1, "kis_ovs", "equity",
    ),
    MacroSeries(
        "jp10y", "일본 국채 10년", "%", "D",
        0, 1, "kis_ovs", "rate",
    ),
    MacroSeries(
        "wti", "WTI 근월", "달러", "D",
        1, 1, "kis_ovs", "commodity",
    ),
    MacroSeries(
        "brent", "브렌트 근월", "달러", "D",
        1, 1, "kis_ovs", "commodity",
    ),
    MacroSeries(
        "dubai", "두바이유", "달러", "D",
        1, 1, "kis_ovs", "commodity",
    ),
    MacroSeries(
        "gold", "COMEX 금", "달러", "D",
        1, 1, "kis_ovs", "commodity",
    ),
    MacroSeries(
        "copper", "LME 구리", "달러", "D",
        1, 1, "kis_ovs", "commodity",
    ),
    MacroSeries(
        "usdjpy", "엔/달러", "환율", "D",
        1, 1, "kis_ovs", "fx",
    ),
    MacroSeries(
        "eurusd", "달러/유로", "환율", "D",
        1, 1, "kis_ovs", "fx",
    ),
    MacroSeries(
        "usdcny", "위안/달러", "환율", "D",
        1, 1, "kis_ovs", "fx",
    ),
    MacroSeries(
        "fed_funds", "미국 연방기금금리", "%", "D",
        1, 1, "kis_ovs", "rate",
        open_from="2022-04-04",
    ),
    MacroSeries(
        "kr_term_10y3y", "국고채 10년 − 3년", "%p", "D",
        0, 1, "ecos", None,
    ),
    MacroSeries(
        "kr_credit_aa3y", "회사채 AA- 3년 − 국고채 3년", "%p", "D",
        0, 1, "ecos", None,
    ),
    MacroSeries(
        "us_term_10y1y", "미국 국채 10년 − 1년", "%p", "D",
        1, 0, "kis_ovs", None,
    ),
)
