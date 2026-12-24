"""매크로 수집 테스트가 함께 쓰는 합성 응답 · 가짜 원천(N-78).

응답은 칸 이름 · 구조만 실제와 같고 값은 지어낸 것이다(가짜 종목코드 · 지수명 · 숫자). KRX Open API 이용약관(제3자 제공
금지)과 KIS 고객 이용약관 제5조 ③ 때문에 실제 응답을 저장소에 넣지 않는다. 구조의 근거는 2026-11-20 표본 실측이다.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Callable, Mapping
from pathlib import Path

BAS_DD = "20261119"


def clock(start: dt.datetime | None = None) -> Callable[[], dt.datetime]:
    """부를 때마다 1초씩 가는 시계 — 판본마다 받은 시각이 달라진다."""
    t = [start or dt.datetime(2026, 11, 20, 0, 0, 0, tzinfo=dt.UTC)]

    def now() -> dt.datetime:
        t[0] += dt.timedelta(seconds=1)
        return t[0]
    return now


# ── KRX 파생 ─────────────────────────────────────────────────────────────────

def _ohl(close: str, opn: str, high: str, low: str) -> dict[str, object]:
    """시 · 고 · 저가 칸 — 넷이 서로 달라야 칸을 바꿔 읽은 것이 드러난다. 종가가 빈칸이면 셋도 빈칸이다."""
    if not close:
        return {opn: "", high: "", low: ""}
    digits = len(close.partition(".")[2])
    return {opn: f"{float(close) + 1:.{digits}f}", high: f"{float(close) + 3:.{digits}f}",
            low: f"{float(close) - 2:.{digits}f}"}


def _fut(bas_dd: str, isu_cd: str, mkt: str, name: str, close: str) -> dict[str, object]:
    return {"BAS_DD": bas_dd, "PROD_NM": "가짜지수 선물", "MKT_NM": mkt, "ISU_CD": isu_cd, "ISU_NM": name,
            "TDD_CLSPRC": close, "CMPPREVDD_PRC": "0.10", **_ohl(close, "TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC"),
            "SPOT_PRC": "100.00", "SETL_PRC": close if mkt == "정규" else "",
            "ACC_TRDVOL": "10", "ACC_TRDVAL": "1000", "ACC_OPNINT_QTY": "5"}


def fut_rows(bas_dd: str = BAS_DD) -> list[dict[str, object]]:
    """선물 일별 응답 모양 — 야간 거래가 있는 종목은 같은 ISU_CD 로 정규 · 야간 두 행이 온다(MKT_NM 이 다르다)."""
    return [
        _fut(bas_dd, "T101C000", "야간", "가짜지수   F 202612 (야간)", "100.10"),
        _fut(bas_dd, "T101C000", "정규", "가짜지수   F 202612 (주간)", "100.50"),
        _fut(bas_dd, "T101F000", "야간", "가짜지수   F 202703 (야간)", "101.10"),
        _fut(bas_dd, "T101F000", "정규", "가짜지수   F 202703 (주간)", "101.50"),
        _fut(bas_dd, "T205C000", "정규", "가짜업종   F 202612 ", "200.00"),
        _fut(bas_dd, "T205F000", "정규", "가짜업종   F 202703 ", "201.00"),
    ]


def _opt(bas_dd: str, isu_cd: str, name: str, iv: str) -> dict[str, object]:
    return {"BAS_DD": bas_dd, "PROD_NM": "가짜지수 옵션", "RGHT_TP_NM": "CALL", "ISU_CD": isu_cd, "ISU_NM": name,
            "TDD_CLSPRC": "", "CMPPREVDD_PRC": "", "TDD_OPNPRC": "", "TDD_HGPRC": "", "TDD_LWPRC": "",
            "IMP_VOLT": iv, "NXTDD_BAS_PRC": "1.00", "ACC_TRDVOL": "0", "ACC_TRDVAL": "0", "ACC_OPNINT_QTY": "0"}


def opt_rows(bas_dd: str = BAS_DD) -> list[dict[str, object]]:
    """옵션 일별 응답 모양 — 전 종목이 같은 ISU_CD 로 두 행씩 오고 MKT_NM 칸이 없다.

    앞 두 쌍은 종목명 끝 '(정규)/(야간)' 으로 세션이 갈리지만, 뒤 두 쌍(실제로는 코스닥150 위클리 옵션)은 종목명까지
    같아 어느 칸으로도 세션을 가릴 수 없다. 쌍 안의 순서도 일정하지 않다.
    """
    return [
        _opt(bas_dd, "U056C650", "가짜지수 C 202612   650.0 (야간)", "0.00"),
        _opt(bas_dd, "U056C650", "가짜지수 C 202612   650.0 (정규)", "47.06"),
        _opt(bas_dd, "U056C652", "가짜지수 C 202612   652.5 (야간)", "0.00"),
        _opt(bas_dd, "U056C652", "가짜지수 C 202612   652.5 (정규)", "46.10"),
        _opt(bas_dd, "UAJ42058", "가짜위클리 C 2611W3   875", "0.00"),
        _opt(bas_dd, "UAJ42058", "가짜위클리 C 2611W3   875", "37.30"),
        _opt(bas_dd, "UAJ42059", "가짜위클리 C 2611W3   900", "37.30"),
        _opt(bas_dd, "UAJ42059", "가짜위클리 C 2611W3   900", "0.00"),
    ]


def idx_rows(bas_dd: str = BAS_DD) -> list[dict[str, object]]:
    return [{"BAS_DD": bas_dd, "IDX_CLSS": cls, "IDX_NM": name, "CLSPRC_IDX": close, "CMPPREVDD_IDX": "-1.00",
             "FLUC_RT": "-1.00", **_ohl(close, "OPNPRC_IDX", "HGPRC_IDX", "LWPRC_IDX")}
            for cls, name, close in (("옵션지수", "가짜 변동성지수", "50.00"), ("선물지수", "가짜선물지수", "1500.00"))]


KRX_ROWS: dict[str, Callable[[str], list[dict[str, object]]]] = {
    "drv/fut_bydd_trd": fut_rows, "drv/opt_bydd_trd": opt_rows, "idx/drvprod_dd_trd": idx_rows}


def make_krx_ledger(path: Path, ok: list[str], holiday: tuple[str, ...] = ()) -> Path:
    """원장 `krx.db` 의 수집 기록만 흉내 낸다 — 매크로 수집은 주식 가격이 ok 인 날을 거래일로 읽는다.

    표 정의는 `src/backfill_krx.py` 와 같다. 다시 부르면 날짜를 더한다(원장 KRX 수집이 하루 더 끝난 것).
    """
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS ingest_log(endpoint TEXT NOT NULL, bas_dd TEXT NOT NULL, "
                "n_rows INTEGER NOT NULL, status TEXT NOT NULL, note TEXT, collected_at TEXT NOT NULL, "
                "PRIMARY KEY (endpoint, bas_dd))")
    rows = [("sto/stk_bydd_trd", d, 900, "ok") for d in ok] + [("sto/stk_bydd_trd", d, 0, "holiday") for d in holiday]
    rows += [("idx/kospi_dd_trd", d, 50, "ok") for d in holiday]          # 다른 엔드포인트의 ok 는 거래일 근거가 아니다
    con.executemany("INSERT OR REPLACE INTO ingest_log VALUES (?, ?, ?, ?, NULL, '2026-11-20T08:20:00')", rows)
    con.commit()
    con.close()
    return path


class KrxResponse:
    def __init__(self, status: int, rows: object) -> None:
        self.status_code = status
        self._rows = rows

    def json(self) -> dict[str, object]:
        return {"OutBlock_1": self._rows}


class KrxSession:
    """`backfill_krx.SESS` 대역. `book(path, bas_dd)` 가 (HTTP 상태, 행)을 정한다 — 기본은 합성 응답 200."""

    def __init__(self, book: Callable[[str, str], tuple[int, object]] | None = None) -> None:
        self.book = book or (lambda path, d: (200, KRX_ROWS[path](d)))
        self.seen: list[tuple[str, str]] = []

    def get(self, url: str, params: Mapping[str, str], timeout: float) -> KrxResponse:
        path = url.split("/svc/apis/", 1)[1]
        self.seen.append((path, params["basDd"]))
        return KrxResponse(*self.book(path, params["basDd"]))


# ── ECOS ────────────────────────────────────────────────────────────────────

def ecos_row(stat: str, codes: tuple[str, ...], time: str, value: str | None) -> dict[str, object]:
    c = (*codes, None, None, None)[:4]
    return {"STAT_CODE": stat, "STAT_NAME": "가짜 통계표", "ITEM_CODE1": c[0], "ITEM_NAME1": "가짜 항목",
            "ITEM_CODE2": c[1], "ITEM_NAME2": "가짜 하위" if c[1] else None, "ITEM_CODE3": c[2], "ITEM_NAME3": None,
            "ITEM_CODE4": c[3], "ITEM_NAME4": None, "UNIT_NAME": "연%", "WGT": None, "TIME": time,
            "DATA_VALUE": value}


class EcosServer:
    """`ecos._http_get` 대역 — URL 을 풀어 계열(`통계표/주기/항목…`)의 (TIME → 값)에서 요청 구간 · 쪽을 잘라 준다.

    항목 코드를 덜 주면 진짜처럼 그 아래 하위 항목의 행이 모두 온다(같은 TIME 이 하위 항목 수만큼).
    `values` 에 없는 계열은 INFO-200(자료 없음). `cap` 은 서버가 한 콜에 주는 최대 행 수, `result` 는 계열에 상관없이
    돌려줄 RESULT 코드, `fail` 은 호출마다 던질 예외를 만드는 함수다.
    """

    def __init__(self, values: dict[str, dict[str, str | None]], *, cap: int | None = None) -> None:
        self.values = values
        self.cap = cap
        self.result: dict[str, str] = {}             # 계열 → RESULT 코드
        self.fail: Callable[[str], Exception] | None = None
        self.seen: list[dict[str, object]] = []

    def __call__(self, url: str) -> tuple[int, object]:
        head, tail = url.split("/json/kr/", 1)
        first, last, stat, cycle, p1, p2, *codes = tail.split("/")
        series = "/".join((stat, cycle, *codes))
        self.seen.append({"key": head.rsplit("/", 1)[1], "series": series, "first": int(first), "last": int(last),
                          "p1": p1, "p2": p2})
        if self.fail is not None:
            raise self.fail(url)
        if series in self.result:
            return 200, {"RESULT": {"CODE": self.result[series], "MESSAGE": "가짜 메시지"}}
        hit = sorted((t, name, v) for name, tv in self.values.items() if name == series or name.startswith(series + "/")
                     for t, v in tv.items() if p1 <= t <= p2)
        if not hit:
            return 200, {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}
        end = int(last) if self.cap is None else min(int(last), int(first) - 1 + self.cap)
        rows = [ecos_row(stat, tuple(name.split("/")[2:]), t, v) for t, name, v in hit[int(first) - 1:end]]
        return 200, {"StatisticSearch": {"list_total_count": len(hit), "row": rows}}


# ── KIS 해외 ─────────────────────────────────────────────────────────────────

def kis_row(date: str, close: str) -> dict[str, object]:
    return {"stck_bsop_date": date, "ovrs_nmix_prpr": close,
            **_ohl(close, "ovrs_nmix_oprc", "ovrs_nmix_hgpr", "ovrs_nmix_lwpr"), "acml_vol": "0", "mod_yn": "N"}


def weekdays(d1: str, d2: str) -> list[str]:
    a = dt.datetime.strptime(d1, "%Y%m%d").date()  # noqa: DTZ007  # reason: 날짜만 쓴다
    b = dt.datetime.strptime(d2, "%Y%m%d").date()  # noqa: DTZ007  # reason: 날짜만 쓴다
    out = []
    while a <= b:
        if a.weekday() < 5:
            out.append(a.strftime("%Y%m%d"))
        a += dt.timedelta(days=1)
    return out


class KisServer:
    """`api.kis` 대역 — 계열(`구분/코드`)의 (날짜 → 종가)에서 요청 구간 안 가장 최근 것부터 최대 `cap` 행을 준다."""

    def __init__(self, values: dict[str, dict[str, str]]) -> None:
        self.values = values
        self.cap = 100
        self.error: dict[str, str] = {}              # 계열 → msg_cd(rt_cd 1 로 돌려준다)
        self.blank_tail = 0                          # 응답 끝에 붙일 빈 행 수
        self.seen: list[tuple[str, str, str]] = []   # (계열, d1, d2)

    def __call__(self, url: str, tr_id: str, params: Mapping[str, str]) -> dict[str, object]:
        series = f"{params['FID_COND_MRKT_DIV_CODE']}/{params['FID_INPUT_ISCD']}"
        d1, d2 = params["FID_INPUT_DATE_1"], params["FID_INPUT_DATE_2"]
        self.seen.append((series, d1, d2))
        assert (url, tr_id, params["FID_PERIOD_DIV_CODE"]) == (
            "/uapi/overseas-price/v1/quotations/inquire-daily-chartprice", "FHKST03030100", "D")
        if series in self.error:
            return {"rt_cd": "1", "msg_cd": self.error[series], "msg1": "가짜 오류"}
        hit = sorted(((d, v) for d, v in self.values.get(series, {}).items() if d1 <= d <= d2), reverse=True)[:self.cap]
        rows: list[dict[str, object]] = [kis_row(d, v) for d, v in hit]
        if rows:
            rows += [{} for _ in range(self.blank_tail)]
        return {"rt_cd": "0", "msg_cd": "MCA00000", "msg1": "정상처리 되었습니다.", "output1": {}, "output2": rows}
