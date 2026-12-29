"""WISEreport 컨센서스 리비전 수집 — 원장 (data/raw/wisereport.db).

배경 (2026-09-01 스파이크 실측):
  · 페이지 HTML 은 빈 껍데기고 숫자는 AJAX(JSON)로 온다. 브라우저는 불필요 —
    평문 GET + Referer/X-Requested-With 면 뚫린다 (v3 의 Playwright 는 과설계였다).
  · cF5001/cF5002 는 대상연도(yymm)별 "월말 13개월" 시계열을 준다. 창은 고정
    롤링이라 매달 가장 오래된 한 달이 영구 소실된다 — 수집 시작이 빠를수록 이득.
  · 최신 점은 일중에도 움직인다(06/30 실측: v3 오전값 7252 vs 월말 확정 7235).
    일별 해상도는 소스가 주지 않으므로 "매일 1회 스냅샷"으로 우리가 만든다.
  · v3(consensus_revision_daily)는 PK 에 target_period 가 빠져 2027E·2028E 를
    매일 덮어써 버린다. 이 수집기의 존재 이유다.

원장 원칙: 응답 JSON 원문을 그대로(zlib 압축만) 보존하고 해석하지 않는다.
파싱·정규화는 stage 몫. 유일한 판단은 커버리지(전값 None → 무커버) — KIS 의
no_data 확정과 동급인 "수집 대상 관리" 메타데이터다.

속도: requests.Session keep-alive + 스레드 10 + 지터. 초도 전수 ~20분.
일일은 무커버(한국 상장사 ~79%가 커버리지 0)를 주 1회로 미뤄 ~10분.
"""
import argparse
import hashlib
import json
import os
import random
import re
import sqlite3
import threading
import time
import urllib.parse
import zlib
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta

import requests
from daily.universe import kiwoom_common

BASE_DIR = os.environ.get("QL_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB   = os.path.join(BASE_DIR, "data", "raw", "wisereport.db")
KRX  = os.path.join(BASE_DIR, "data", "raw", "krx.db")
WISE = "https://navercomp.wisereport.co.kr"
# cF3002/cF4002 재무 기준: 주재무제표(연결 우선, 없으면 별도). DQ-5 참조
FIN_GUBUN = "MAIN"
# 커버 종목의 재무 화면 요청 (ep, pkey, 파라미터). pkey 가 원장 `ws_raw` 키의 구분자다.
#   Y    — cF3002 연간 손익(+ DATAQ1~6 분기 칸 동봉, 단 직전 4분기 칸 DATAQ3 은 797종목 전부 없다)
#   Y    — cF4002 재무비율
#   Q:IS — cF3002 분기 손익: 실적 5분기 + 추정 1분기, 기간별 연결/별도 이름표 (플랜 2026-09-30 T-Q2)
#   Y:BS — cF3002 연간 재무상태: 자산총계·*CAPEX (FCF/자산 원천, 결정 D-Q2)
#   Y:CF — cF3002 연간 현금흐름: 영업활동으로인한현금흐름
# 09-30 실측: rpt 0 손익 244계정 · 1 재무상태 251 · 2 현금흐름 312, frq=1·frqTyp=1 이 분기(FRQ=분기).
FIN_REQUESTS: tuple[tuple[str, str, dict[str, str]], ...] = (
    ("cF3002", "Y", {"frq": "0", "rpt": "0", "frqTyp": "0"}),
    ("cF4002", "Y", {"frq": "0", "rpt": "5", "frqTyp": "0"}),
    ("cF3002", "Q:IS", {"frq": "1", "rpt": "0", "frqTyp": "1"}),
    ("cF3002", "Y:BS", {"frq": "0", "rpt": "1", "frqTyp": "0"}),
    ("cF3002", "Y:CF", {"frq": "0", "rpt": "2", "frqTyp": "0"}),
)
UA   = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
WORKERS = 10
JITTER  = (0.05, 0.25)
YYMMS   = 3          # 대상연도: CK=1(당해) 포함 최근 3개 — 2026E·2027E·2028E
REQ_COVERED = 18     # 커버 종목의 일일 요청 수: 목록 1 + cF5001·cF5002 ×3 + 대체 축 8 + 재무 추가 3(FIN_REQUESTS). ledger_health 항등식이 읽는다
# 재무 추가 3콜(FIN_REQUESTS 의 Q:IS·Y:BS·Y:CF)은 이 KST 수집일부터다. 그 전 런은 15콜로 받았으므로
# 항등식도 런 날짜로 고른다 — 상수 하나로 두면 전환 다음 날 아침의 전날 판정·과거 재판정이 거짓 FAIL 한다.
FIN_EXT_SINCE = "2026-10-01"
REQ_COVERED_BEFORE_FIN_EXT = 15
REQ_NONE    = 4      # 무커버 종목: 목록 1 + cF5001 ×3 — 3개년을 다 본 뒤에만 none (검수 D H1)
# 주말 보강판 수집 런(N-45 — 06:00 체인 끝, 휴장 연속 첫 휴일)의 런 로그 mode 표식. 수집 동작은 full 과 같고 런
# 로그 한 줄만 이 값으로 남는다 — 건전성 wise.run 의 D+1 폴백(전환기 아침 스냅샷)이 휴일 보강 런을 D 의 정규
# 수집으로 읽지 않게 가른다(ledger_health.check_wise)
SUPPLEMENT_RUN_MODE = "supplement"
# 갱신 중 화면 다시 받기(N-118). `--limit` 없는 런(06:00 · 주말 보강)이 받은 c1010001 가운데 요약은 '3개월 의견 없음'인데 같은 화면 증권사 표에
# 3개월 안 의견이 있는 종목(`stage.parsers.analyst_summary_contradicted`)만, 그 화면을 받은 지 5분 뒤 하루 한 번
# 다시 받는다. 풀린 응답(요약이 의견 행, `stage.parsers.analyst_summary_settled`)일 때만 처음 원문을 `ws_raw_superseded` 로 옮기고 `ws_raw` 를 바꾼다(지우지 않는다).
# 끝낼 시각 상한은 07:00(KIS 가 그 전에 끝나야 하는 v3 토큰 재발급) 전이다 - 체인은 KIS 뒤에 WISE 를 기다린다. 넘으면 남은 종목은 그날 모름(파서가 NULL)으로 둔다.
# 같은 날 손 재실행은 다시 받기를 다시 하지 않는다 - 대상이 0 이면 그 앞에서 끝나고(`main`), 끝까지 돌아도 그날 다시 받기 줄이
# 있으면 건너뛴다(하루 한 번). 그래서 06:00 의 다시 받기가 실패 · 시각 초과로 남긴 종목은 손으로 다시 돌려도 그날 모름으로 남는다.
# 12-25(372종목) 규모는 c1010001 평균 37ms + 지터, 10 스레드로 약 7초 - 대기 5분을 더해 06:13 안팎에 끝난다.
REFETCH_DELAY_S = 300
REFETCH_END_KST = "06:55"
# 하루 전 판 다시 받기(N-129). 06:00 런이 받은 c1010001 가운데 기준일(`[기준:YYYY.MM.DD]`)이 그날 받은 화면 기준일의
# 최댓값보다 앞선 종목(9-01 ~ 12-29 에 12-16 · 12-22 · 12-29 셋뿐)을 위 다시 받기에 더한다 - 대기 · 끝 시각 · 하루 한 번은
# 같다. 새 화면이 어긋나지 않고 기준일이 그 최댓값과 같거나 뒤일 때만 바꾼다. 06:00 뒤에도 묵은 판인 종목은 08:10
# 확정 빌드 앞에서 한 번 더 묻는다(`--refetch-stale`, `daily_build.sh`). 끝까지 묵은 판은 그대로 둔다.
# 런 로그 mode - 건전성 wise.* 와 06:00 체인 실패 콜 수가 세지 않는다. 이 줄의 칸 뜻은 다르다: n_stocks 다시 받을 대상 수 ·
# n_req 다시 받은 수 · n_ok 바뀐 수 · n_bad 그대로 남은 수 · bad_summary 결과 수 JSON(묵은 판이 있던 날은 stale ·
# stale_fixed · stale_left · newest(그날 최댓값 기준일 - 08:10 갈래의 잣대), 08:10 줄은 phase 도) - 읽는 쪽은 mode 로 거른다
REFETCH_RUN_MODE = "refetch"
REFETCH_STATUS = "refetch/"             # 호출 원장 status 접두어 - `last_call_status` 가 세지 않는다
REFETCH_REASON = "summary_contradicted_broker"
REFETCH_STALE_REASON = "stale_base_date"
REFETCH_LATE_PHASE = "08:10"
# 08:10 갈래가 새 호출을 멈추는 때: 장 시작(09:00 KST) - 그 뒤 받은 화면은 그날 장중 정보가 섞일 수 있는데 가용일은
# 수집일(fetched_date)이라 look-ahead 가 된다(원장 락 대기 · 손 재빌드로 늦게 도는 날). 그리고 시작 뒤 80초 - 호출 하나가
# 30초까지 걸려도 `daily_build.sh` 의 2분 timeout 전에 스스로 끝난다
REFETCH_LATE_END_KST = "09:00"
REFETCH_LATE_BUDGET_S = 80

DDL = """
CREATE TABLE IF NOT EXISTS ws_raw (
  cmp_cd       TEXT NOT NULL,
  ep           TEXT NOT NULL,       -- cF5001 등
  pkey         TEXT NOT NULL,       -- 요청 구분 파라미터 (yymm 등. 없으면 '')
  fetched_date TEXT NOT NULL,       -- KST 날짜 = 스냅샷 축
  body         BLOB NOT NULL,       -- 응답 원문 zlib. 해석하지 않는다
  sha256       TEXT NOT NULL,
  bytes        INTEGER NOT NULL,    -- 압축 전 크기
  fetched_at   TEXT NOT NULL,
  PRIMARY KEY (cmp_cd, ep, pkey, fetched_date));
CREATE TABLE IF NOT EXISTS ws_call_log (
  ts TEXT NOT NULL, cmp_cd TEXT, ep TEXT, pkey TEXT,
  status TEXT NOT NULL, bytes INTEGER, ms INTEGER);
CREATE TABLE IF NOT EXISTS ws_run_log (
  run_at TEXT NOT NULL, mode TEXT, n_stocks INTEGER, n_req INTEGER,
  n_ok INTEGER, n_bad INTEGER, bad_summary TEXT);
CREATE TABLE IF NOT EXISTS ws_coverage (
  cmp_cd TEXT PRIMARY KEY,
  status TEXT NOT NULL,             -- covered · none
  checked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ws_raw_superseded (  -- 다시 받기로 바뀐 ws_raw 의 처음 원문(N-118 · N-129). 지우지 않는다
  cmp_cd TEXT NOT NULL, ep TEXT NOT NULL, pkey TEXT NOT NULL, fetched_date TEXT NOT NULL,
  body BLOB NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, fetched_at TEXT NOT NULL,
  superseded_at TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY (cmp_cd, ep, pkey, fetched_date, superseded_at));
"""

_tls = threading.local()
_enc_lock = threading.Lock()
_enc: dict[str, str] = {}      # {"v": token} — 전역 공유 실측 확인 (2026-09-01)


def encparam(refresh: bool = False) -> str:
    """아무 종목의 c1030001 페이지에서 토큰을 뽑는다. 만료 시 refresh=True 로 1회 갱신."""
    with _enc_lock:
        if _enc.get("v") and not refresh:
            return _enc["v"]
        ref = f"{WISE}/v2/company/c1030001.aspx?cmp_cd=005930"
        html = sess().get(ref + "&cn=", headers={"Referer": ref}, timeout=30).text
        m = re.search(r"encparam\s*[:=]\s*['\"]([A-Za-z0-9+/=]+)['\"]", html)
        if not m:
            raise RuntimeError(f"encparam 추출 실패 — 페이지 개편 가능성. url={ref} len={len(html)}")
        _enc["v"] = m.group(1)
        return _enc["v"]


def sess() -> requests.Session:
    """스레드별 keep-alive 세션 — 핸드셰이크 낭비(요청당 ~250ms)를 없앤다."""
    if not hasattr(_tls, "s"):
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "X-Requested-With": "XMLHttpRequest"})
        _tls.s = s
    return _tls.s


def kst_today() -> str:
    return (datetime.now(UTC) + timedelta(hours=9)).strftime("%Y-%m-%d")


def now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def fetch(cmp_cd: str, ep: str, pkey: str, url: str) -> tuple[str, str, bytes, int, int]:
    """(cmp_cd, verdict, body, bytes, ms). 실패는 verdict 로만 말하고 예외를 안 던진다."""
    t0 = time.time()
    try:
        r = sess().get(url, headers={"Referer": f"{WISE}/v2/company/c1050001.aspx?cmp_cd={cmp_cd}"},
                       timeout=30)
        ms = int((time.time() - t0) * 1000)
        if r.status_code != 200:
            return cmp_cd, f"http{r.status_code}", b"", 0, ms
        return cmp_cd, "ok", r.content, len(r.content), ms
    except Exception as e:  # noqa: BLE001  # reason: 수집 루프 보호 — 사유는 verdict 로 기록
        return cmp_cd, f"exc/{type(e).__name__}", b"", 0, int((time.time() - t0) * 1000)
    finally:
        time.sleep(random.uniform(*JITTER))


def req_covered_on(day_iso: str) -> int:
    """그 KST 수집일(YYYY-MM-DD) 런의 커버 종목당 요청 수 — ledger_health `wise.req_identity`·`wise.raw` 가 읽는다."""
    return REQ_COVERED if day_iso >= FIN_EXT_SINCE else REQ_COVERED_BEFORE_FIN_EXT


def last_call_status(con: sqlite3.Connection, day_iso: str) -> dict[tuple[str, str, str], str]:
    """그 KST 날(YYYY-MM-DD)에 부른 (종목, ep, pkey) 마다 마지막 호출의 status (A-03).

    ok 가 아닌 호출(http·exc·검증 실패 bad/*·notjson)은 같은 날 뒤 런에서 같은 키를 ok 로
    다시 받으면 회복이다 — 마지막 호출이 ok 가 아닌 키만 미회복으로 남는다. 입력은 append-only
    호출 원장이라 런 로그 없이 끊긴 런의 호출도 들어온다. 재실행 대상(`main`)과
    ledger_health `wise.run` 이 이 규칙 하나를 같이 쓴다.
    다시 받기(N-118, status `refetch/…`)는 그날 수집이 아니라 세지 않는다."""
    last: dict[tuple[str, str, str], str] = {}
    for cmp_cd, ep, pkey, status in con.execute(
            "SELECT cmp_cd, ep, pkey, status FROM ws_call_log WHERE date(ts, '+9 hours') = ? "
            "AND status NOT LIKE ? ORDER BY ts, rowid", (day_iso, REFETCH_STATUS + "%")):
        last[(cmp_cd, ep, pkey)] = status
    return last


def dt_today() -> str:
    return (datetime.now(UTC) + timedelta(hours=9)).strftime("%Y%m%d")


def jobs_for(cmp_cd: str, yymms: list[str]) -> list[tuple[str, str, str]]:
    """(ep, pkey, url) 목록 — 일일 필수 세트 (컨센서스 계열, encparam 불요)."""
    dt = dt_today()
    out = [("c1050001_data", "", f"{WISE}/company/ajax/c1050001_data.aspx?cmp_cd={cmp_cd}")]
    for ym in yymms:
        out.append(("cF5001", ym, f"{WISE}/company/ajax/cF5001.aspx?cmp_cd={cmp_cd}&dt={dt}&yymm={ym}"))
        out.append(("cF5002", ym, f"{WISE}/company/ajax/cF5002.aspx?cmp_cd={cmp_cd}&dt={dt}&yymm={ym}"))
    return out


def validate(ep: str, body: bytes) -> str | None:
    """저장 전 본문 검증 — None 이면 통과. HTTP 200 이어도 내용이 깨진 "조용한 실패"를 거른다.

    실측 근거(2026-09-01): 거래정지 종목(082640)의 페이지가 200 + 118바이트
    안내 스크립트로 왔다. 구조 개편 시에도 같은 방식으로 잡힌다."""
    if not body:
        return "empty"
    if ep == "c1010001":
        t = body.decode("utf-8", errors="replace")
        if "올바른 종목이 아닙니다" in t:
            return "invalid_stock"      # 거래정지·비상장 등 — WISE 페이지 층 차단
        if "접속장애" in t:
            return "errpage"
        if len(body) < 5000:
            return "too_small"
        if "투자의견" not in t and "추정기관수" not in t:
            return "marker_missing"     # 페이지는 왔는데 기대 표가 없다 = 개편 의심
        return None
    if body[:1] != b"{":
        return "errpage" if b"HTML" in body[:120] else "not_json"
    try:
        j = json.loads(body)
    except Exception:  # noqa: BLE001  # reason: 어떤 예외든 판정은 json_broken 하나다
        return "json_broken"
    if isinstance(j, dict) and not (set(j) & {"JsonData", "chart1", "YYMM", "DATA", "dt"}):
        return "struct_changed"         # 알려진 최상위 키가 전무 = 응답 구조 개편
    return None


def is_covered(cf5001_body: bytes) -> bool:
    """커버 판정 — EPS·매출액·목표주가 세 신호 중 하나라도 값이 있으면 covered.

    EPS 단독 기준은 2026-09-01 전수 재검증에서 98종목(5.3%)을 놓쳤다 — 적자기업 등
    EPS 추정 없이 목표주가(84)·매출(14)만 커버되는 종목이 실재한다. 순수 3신호-없음
    표본 200 은 연간표(flag=2)에도 추정 행이 0 이라, 세 신호가 커버리지의 전부다.
    오판 비용이 비대칭(false-none = 영구 손실)이므로 파싱 불능도 covered 로 둔다."""
    try:
        j = json.loads(cf5001_body)
        c1, c2 = json.loads(j["chart1"]), json.loads(j["chart2"])
        return (any(v is not None for v in c1.get("select_item", []))
                or any(v is not None for v in c2.get("select_item", []))
                or any(v is not None for v in c1.get("target_price", [])))
    except Exception:  # noqa: BLE001  # reason: 파싱 불능은 커버 판정 보류(covered 취급)와 같다
        return True


def probe_coverage(cmp_cd: str, yymms: list[str], fetch_fn) -> tuple[bool, list[tuple[str, str, str, bytes, int, int]]]:
    """커버 판정 + 연도축 수집. (covered, out 행 목록) 을 돌려준다.

    대상 연도의 cF5001 을 순서대로 보다가 커버가 나오면 즉시 covered 로 확정하고 남은 연도의
    cF5001 과 cF5002 전부를 받는다(커버 종목의 요청 수는 종전과 같다). **3개년 모두 전값 None 일
    때만** none 이며 그때 cF5002 는 요청하지 않는다. 09-10 이전에는 당해 연도(yymms[0]) 하나만 보고
    none 을 확정해 FY2027 추정치가 있는 종목 3개를 잃었다(검수 D H1) — 연말로 갈수록 당해 연도가
    먼저 비므로 오탐이 늘어난다. 판정 불능(비 ok 응답)은 `is_covered` 와 같은 원칙으로 covered.
    `fetch_fn(cmp_cd, ep, pk, url) -> (cmp_cd, v, body, nb, ms)`."""
    jobs = jobs_for(cmp_cd, yymms)[1:]
    probes = [j for j in jobs if j[0] == "cF5001"]
    rest = [j for j in jobs if j[0] != "cF5001"]
    out: list[tuple[str, str, str, bytes, int, int]] = []
    covered, n_probed = False, 0
    for ep, pk, url in probes:
        _, v, body, nb, ms = fetch_fn(cmp_cd, ep, pk, url)
        out.append((ep, pk, v, body, nb, ms))
        n_probed += 1
        if v != "ok" or is_covered(body):
            covered = True
            break
    if covered:
        for ep, pk, url in probes[n_probed:] + rest:
            _, v, body, nb, ms = fetch_fn(cmp_cd, ep, pk, url)
            out.append((ep, pk, v, body, nb, ms))
    return covered, out


def universe(con_w: sqlite3.Connection) -> list[str]:
    """유니버스 = 키움 ka10099 일별 마스터(최신 스냅샷) 우선, 없으면 KRX 폴백.

    키움 마스터는 master_daily.py 가 매일 적재한다 — KRX 원장(--to 하드코딩으로
    08-20 동결)보다 최신이라 신규상장이 다음 날 자동 편입된다 (2026-09-01 결정).
    종목 선정은 키움 수집과 같은 규칙 하나(`daily.universe.kiwoom_common`)로 한다(A-07, 10-06):
    규모구분(upSizeName)이 있거나, 없어도 거래소·코스닥에서 코드 6번째 자리가 '0' 인 종목.
    규모구분은 상장 몇 주 뒤에야 붙어서 옛 규칙(`upSizeName<>''` 만)은 신규 상장 보통주
    (예 0039P0 매드업, 07-01 상장)의 컨센서스를 몇 달씩 한 번도 받지 않았다.
    규모구분이 없는 해외 DR·스팩도 같은 규칙으로 들어온다(N-21 승인).
    마스터를 못 읽거나, 스냅샷이 없거나, 고른 종목이 0 이면 종전대로 KRX 폴백."""
    kw = os.path.join(BASE_DIR, "data", "raw", "kiwoom.db")
    try:
        with closing(sqlite3.connect(f"file:{kw}?mode=ro", uri=True)) as con:
            try:
                snap = kiwoom_common(con)
            except ValueError:  # 스냅샷 없음 — 종전의 "행이 비면 KRX 폴백"과 같게 조용히 넘어간다
                snap = None
        if snap is not None and snap.tickers:
            print(f"  · 유니버스 = 키움 마스터 {snap.snap_date} ({len(snap.tickers):,}종목)",
                  flush=True)
            return sorted(snap.tickers)
    except sqlite3.Error as e:
        print(f"  ! 키움 마스터 조회 실패({e!r}) — KRX 스냅샷으로 폴백", flush=True)
    con = sqlite3.connect(f"file:{KRX}?mode=ro", uri=True)
    tks: set[str] = set()
    for t in ("krx_stk_isu_base_info", "krx_ksq_isu_base_info"):
        d = con.execute(f"SELECT MAX(bas_dd_req) FROM {t}").fetchone()[0]
        rows = con.execute(
            f"SELECT ISU_SRT_CD FROM {t} WHERE bas_dd_req=? "
            f"AND KIND_STKCERT_TP_NM LIKE '보통주%'", (d,)).fetchall()
        tks |= {r[0] for r in rows}
    con.close()
    return sorted(tks)


def _kst_hhmm_utc(day_iso: str, hhmm: str) -> str:
    """그 KST 날짜의 HH:MM 을 원장 시각 축(UTC, Z 없음)으로."""
    kst = datetime.strptime(f"{day_iso} {hhmm}", "%Y-%m-%d %H:%M")
    return (kst - timedelta(hours=9)).strftime("%Y-%m-%dT%H:%M:%S")


def _todays_summaries(con: sqlite3.Connection, today: str,
                      newest: str | None = None) -> tuple[list[tuple[str, str, bool, bool]], str | None]:
    """그날 받은 c1010001 마다 (종목, 받은 시각, 어긋남(N-118), 묵은 판(N-129))와 그날 화면 기준일의 최댓값.
    묵은 판 = 기준일이 그 최댓값보다 앞선 화면. 기준일을 못 읽은 화면은 묵은 판으로 보지 않는다. newest 를 주면 그 값을
    최댓값으로 쓴다(08:10 갈래 - 06:00 다시 받기가 기준일이 넘어간 새 판을 받아 지금 최댓값이 올라갔어도 06:00 의 잣대로 센다)."""
    # 지연 import: 이 모듈은 건전성 · 장 마감 수집기도 상수 때문에 읽는다 - 그쪽에 stage 를 끌어오지 않는다
    # (test_compat_evening_t `test_collector_import_stays_light`)
    from stage.parsers import analyst_summary_base_date, analyst_summary_contradicted
    pages: list[tuple[str, str, bool, str | None]] = []
    for cmp_cd, body, fetched_at in con.execute(
            "SELECT cmp_cd, body, fetched_at FROM ws_raw WHERE fetched_date=? AND ep='c1010001' AND pkey=''",
            (today,)):
        text = zlib.decompress(body).decode("utf-8", errors="replace")
        pages.append((cmp_cd, fetched_at, analyst_summary_contradicted(text, today), analyst_summary_base_date(text)))
    if newest is None:
        newest = max((b for *_x, b in pages if b), default=None)
    return [(c, f, contra, base is not None and newest is not None and base < newest)
            for c, f, contra, base in pages], newest


def _ask_again(con: sqlite3.Connection, today: str, targets: list[tuple[str, str, bool, bool]], newest: str | None,
               end: str | None, late: bool, n: dict[str, int]) -> int:
    """targets 의 c1010001 을 다시 받아 바꿀 만하면 처음 원문을 `ws_raw_superseded` 에 옮기고 `ws_raw` 를 바꾼다.
    바꾸는 조건: 본문 검증을 넘고, 어긋났던 종목은 풀렸고(N-118), 묵은 판이던 종목은 새 화면이 어긋나지 않으며 기준일이
    그날 최댓값과 같거나 뒤다(N-129). 둘 다면 둘 다. 결과 수는 n 에 더하고, 풀린 묵은 판 수를 돌려준다."""
    from stage.parsers import (
        analyst_summary_base_date,
        analyst_summary_contradicted,
        analyst_summary_settled,
    )
    want = {c: (contra, stale) for c, _f, contra, stale in targets}
    stale_fixed = 0

    def again(cmp_cd: str):
        if late or (end is not None and now_utc() >= end):
            return cmp_cd, None
        return cmp_cd, fetch(cmp_cd, "c1010001", "", f"{WISE}/v2/company/c1010001.aspx?cmp_cd={cmp_cd}&cn=")

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for cmp_cd, got in ex.map(again, [c for c, *_x in targets]):
            contra, stale = want[cmp_cd]
            if got is None:
                n["deadline"] += 1
                continue
            _, v, body, nb, ms = got
            n["refetched"] += 1
            if v == "ok":
                bad = validate("c1010001", body)
                v = f"bad/{bad}" if bad else v
            text = body.decode("utf-8", errors="replace")
            base = analyst_summary_base_date(text) if v == "ok" else None
            resolved = (v == "ok" and (not contra or analyst_summary_settled(text))
                        and (not stale or (base is not None and newest is not None and base >= newest
                                           and not analyst_summary_contradicted(text, today))))
            reason = "+".join(r for r, on in ((REFETCH_REASON, contra), (REFETCH_STALE_REASON, stale)) if on)
            ts = now_utc()
            with con:                       # 옮겨 적기와 바꾸기는 한 트랜잭션
                if resolved:
                    con.execute("INSERT INTO ws_raw_superseded SELECT cmp_cd, ep, pkey, fetched_date, body, sha256, "
                                "bytes, fetched_at, ?, ? FROM ws_raw WHERE cmp_cd=? AND ep='c1010001' AND pkey='' "
                                "AND fetched_date=?", (ts, reason, cmp_cd, today))
                    con.execute("INSERT OR REPLACE INTO ws_raw VALUES (?,?,?,?,?,?,?,?)",
                                (cmp_cd, "c1010001", "", today, zlib.compress(body, 6),
                                 hashlib.sha256(body).hexdigest(), nb, ts))
                verdict = "replaced" if resolved else ("still" if v == "ok" else v)
                con.execute("INSERT INTO ws_call_log VALUES (?,?,?,?,?,?,?)",
                            (ts, cmp_cd, "c1010001", "", REFETCH_STATUS + verdict, nb, ms))
            n["replaced" if resolved else "kept"] += 1
            stale_fixed += stale and resolved
    return stale_fixed


def _log_refetch(con: sqlite3.Connection, n_targets: int, n: Mapping[str, int | str]) -> None:
    """다시 받기 런 로그 한 줄(mode `REFETCH_RUN_MODE`) - 위 REFETCH_RUN_MODE 주석의 칸 뜻."""
    with con:
        con.execute("INSERT INTO ws_run_log VALUES (?,?,?,?,?,?,?)",
                    (now_utc(), REFETCH_RUN_MODE, n_targets, n["refetched"], n["replaced"], n["kept"], json.dumps(n)))


def refetch_contradicted(con: sqlite3.Connection, today: str) -> dict[str, int] | None:
    """갱신 중 화면(N-118) · 하루 전 판(N-129) 다시 받기 - 위 REFETCH_* 주석. 이미 그날 했으면 None. 대상이 있었으면
    결과 수를 런 로그 한 줄(mode `REFETCH_RUN_MODE`)로 남긴다 - 그 줄이 '그날 했다'의 기록이다.

    다시 받은 응답을 먼저 검사해 바꿀 만할 때만(`_ask_again`), 한 트랜잭션에서 처음 원문 행을
    `ws_raw_superseded` 에 옮겨 적고 `ws_raw` 행을 새 원문으로 바꾼다. 실패했거나 여전히 어긋나거나 묵었으면 `ws_raw` 는 그대로다."""
    if con.execute("SELECT 1 FROM ws_run_log WHERE mode=? AND date(run_at, '+9 hours')=?",
                   (REFETCH_RUN_MODE, today)).fetchone():
        return None
    pages, newest = _todays_summaries(con, today)
    targets = [p for p in pages if p[2] or p[3]]
    n = {"contradicted": sum(p[2] for p in targets), "refetched": 0, "replaced": 0, "kept": 0, "deadline": 0}
    if not targets:                     # 할 일이 없으면 런 로그를 남기지 않는다 - 같은 날 뒤 런이 새로 받은 화면을 본다
        return n
    n_stale = sum(p[3] for p in targets)
    end = _kst_hhmm_utc(today, REFETCH_END_KST)
    ready = datetime.strptime(max(p[1] for p in targets), "%Y-%m-%dT%H:%M:%S") + timedelta(seconds=REFETCH_DELAY_S)
    wait = (ready - datetime.strptime(now_utc(), "%Y-%m-%dT%H:%M:%S")).total_seconds()
    late = ready.strftime("%Y-%m-%dT%H:%M:%S") >= end   # 5분을 다 기다리면 끝 시각을 넘는다 - 일찍 묻지 않는다
    if 0 < wait and not late:
        time.sleep(wait)
    fixed = _ask_again(con, today, targets, newest, end, late, n)
    summary: dict[str, int | str] = dict(n)
    if n_stale:                         # 묵은 판이 없던 날의 줄은 N-118 그대로다. newest 는 08:10 갈래의 잣대
        summary.update(stale=n_stale, stale_fixed=fixed, stale_left=n_stale - fixed, newest=newest or "")
    _log_refetch(con, len(targets), summary)
    print(f"  ④ 종료 뒤 다시 받기(c1010001, N-118 · N-129) 어긋남 {n['contradicted']} · 묵은 판 {n_stale} · "
          f"다시 받음 {n['refetched']} · 바뀜 {n['replaced']} · 그대로 {n['kept']} · 시간 상한 {n['deadline']} · "
          f"묵은 판 풀림 {fixed} · 여전히 묵음 {n_stale - fixed}", flush=True)
    return n


def refetch_stale(con: sqlite3.Connection, today: str) -> dict[str, int | str]:
    """08:10 확정 빌드 앞 한 번 더(N-129) - 06시에 여전히 묵은 판이던 종목만 기다림 없이 다시 받는다. 새 호출은 09:00 KST 와
    시작 뒤 `REFETCH_LATE_BUDGET_S` 가운데 이른 때에 멈춘다. 어긋난 종목은 묻지 않는다(N-118 하루 한 번). 대상이 있었으면
    런 로그 한 줄(mode `REFETCH_RUN_MODE`, phase `REFETCH_LATE_PHASE`)을 남긴다 - 06:00 의 '그날 했다' 판정은 그대로 막힌다.

    잣대는 06:00 다시 받기 줄이 남긴 그날 최댓값(`newest`)이다 - 06:05 에 받은 새 판이 기준일이 넘어간 화면이면 지금
    ws_raw 로 다시 센 최댓값이 올라가 06시에 묵지 않던 종목까지 대상이 된다. 그 줄에 `newest` 가 없으면 06시에 묵은 판이
    없었다(대상 0). 줄이 없으면 06:00 뒤 ws_raw 가 바뀌지 않았으므로 지금 다시 센 값이 06:00 의 값이다."""
    early = con.execute("SELECT bad_summary FROM ws_run_log WHERE mode=? AND date(run_at, '+9 hours')=? "
                        "AND json_extract(bad_summary, '$.phase') IS NULL ORDER BY run_at, rowid LIMIT 1",
                        (REFETCH_RUN_MODE, today)).fetchone()
    early_newest = json.loads(early[0] or "{}").get("newest") if early else None
    pages, newest = _todays_summaries(con, today, early_newest or None)
    targets = [p for p in pages if p[3] and not p[2]] if early is None or early_newest else []
    n = {"refetched": 0, "replaced": 0, "kept": 0, "deadline": 0}
    budget = (datetime.strptime(now_utc(), "%Y-%m-%dT%H:%M:%S")
              + timedelta(seconds=REFETCH_LATE_BUDGET_S)).strftime("%Y-%m-%dT%H:%M:%S")
    end = min(_kst_hhmm_utc(today, REFETCH_LATE_END_KST), budget)
    fixed = _ask_again(con, today, targets, newest, end, False, n) if targets else 0
    summary: dict[str, int | str] = {"phase": REFETCH_LATE_PHASE, "refetched": n["refetched"], "replaced": n["replaced"],
                                     "kept": n["kept"], "deadline": n["deadline"], "stale": len(targets),
                                     "stale_fixed": fixed, "stale_left": len(targets) - fixed}
    if targets:
        _log_refetch(con, len(targets), summary)
    print(f"  ④ 확정 빌드 앞 다시 받기(c1010001, N-129) 묵은 판 {len(targets)} · 다시 받음 {n['refetched']} · "
          f"풀림 {fixed} · 여전히 묵음 {len(targets) - fixed} · 시간 상한 {n['deadline']}", flush=True)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """인자 파서 — 네트워크·DB 를 타지 않고 시험하려고 `main()` 에서 분리했다."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="full", choices=("full",),
                    help="full=전 종목 (무커버도 매일 재프로브). daily(무커버 영구 스킵)는 제거 — "
                         "건전성 검사 wise.run 이 mode=full 을 요구한다 (DQ-9)")
    ap.add_argument("--limit", type=int, default=0,
                    help="종목 수 상한. 시험용 — 런 로그를 남기지 않는다"
                         "(건전성 판정의 완료 증거가 아니다)")
    ap.add_argument("--run-tag", default=None, choices=(SUPPLEMENT_RUN_MODE,),
                    help="런 로그 mode 열에 --mode 대신 남길 표식. supplement = 주말 보강판 수집(N-45) — "
                         "수집 동작은 full 그대로이고, 건전성 wise.run 이 정규 수집으로 세지 않는다")
    ap.add_argument("--refetch-stale", action="store_true",
                    help="수집하지 않고 그날 여전히 하루 전 판인 c1010001 만 다시 받는다(N-129, 08:10 확정 빌드 앞)")
    return ap.parse_args(argv)


def main() -> None:
    a = _parse_args()
    run_mode = a.run_tag or a.mode      # 런 로그 mode 열 — 보강판 수집은 표식(SUPPLEMENT_RUN_MODE)

    con = sqlite3.connect(DB, timeout=60)
    con.execute("PRAGMA busy_timeout=60000")
    con.executescript(DDL)
    if a.refetch_stale:
        refetch_stale(con, kst_today())
        con.close()
        return

    tks = universe(con)
    if a.limit:
        tks = tks[:a.limit]
    today = kst_today()
    done = {r[0] for r in con.execute(
        "SELECT DISTINCT cmp_cd FROM ws_raw WHERE fetched_date=? AND ep='cF5001'", (today,))}
    # 오늘 실패가 남은 키(마지막 호출이 ok 아님)가 있는 종목은 다시 부른다(A-03).
    # 성공만 한 종목은 종전대로 건너뛴다
    retry = {k[0] for k, v in last_call_status(con, today).items() if v != "ok"}
    done -= retry
    tks = [t for t in tks if t not in done]
    print(f"  · 대상 {len(tks):,} 종목 (오늘 기수집 {len(done):,} 제외"
          f" · 실패 재수집 {len(retry.intersection(tks)):,}) · 스냅샷 {today}", flush=True)
    if not tks:
        # 대상 0 이어도 런 로그를 한 줄(n_req 0) 남긴다 — 건전성은 그날 런을 합쳐 보므로, 끝까지 돈
        # 런이 있었다는 기록이 있어야 런 로그 없이 끊긴 앞 런 뒤의 하루도 판정된다(A-03).
        # 불변식: 런 로그 1행 = --limit 없는 런 완주 = 그때 유니버스 전부가 done 이거나 이번에 받음
        if not a.limit:
            con.execute("INSERT INTO ws_run_log VALUES (?,?,?,?,?,?,?)",
                        (now_utc(), run_mode, 0, 0, 0, 0, json.dumps({})))
            con.commit()
        con.close()
        return

    t0 = time.time()
    n_req = n_ok = n_cov = n_none = 0
    badkinds: dict[str, int] = {}

    def collect(cmp_cd: str):
        """한 종목의 일일 세트. 3개년 cF5001 이 전부 전값 None 이면 무커버 — 대체 축은 받지 않는다."""
        out, ymms = [], []
        # 대상연도 목록 — CK=1 포함 최근 YYMMS 개
        ep, pk, url = jobs_for(cmp_cd, [])[0]
        _, v, body, nb, ms = fetch(cmp_cd, ep, pk, url)
        out.append((ep, pk, v, body, nb, ms))
        if v == "ok":
            try:
                jd = json.loads(body)["JsonData"]
                per = [str(d["YYMM"]) for d in jd if d.get("YYMM")]
                ck = [str(d["YYMM"]) for d in jd if d.get("YYMM") and d.get("CK") == 1]
                base = per.index(ck[0]) if ck else max(len(per) - YYMMS, 0)
                ymms = per[base:base + YYMMS] or per[-YYMMS:]
            except Exception:  # noqa: BLE001  # reason: 목록 파싱 실패 시 기본 3개년으로 진행
                ymms = []
        if not ymms:
            y = int(today[:4])
            ymms = [f"{y}12", f"{y+1}12", f"{y+2}12"]
        covered, probed = probe_coverage(cmp_cd, ymms, fetch)
        out.extend(probed)
        if covered:
            # v3 대체 축 (2026-09-01 실측 — frq 는 반드시 숫자, 'Y' 를 주면 에러 페이지다):
            #   flag=2 frq=0/1  연간·분기 컨센서스 표 (SALES~EV 11필드, 2028E·추정분기 3개 포함)
            #   flag=4 yymm=…   9항목×5시점 변동 매트릭스 — 투자의견 점수(610100) 포함
            dt = dt_today()
            t2 = {"cmp_cd": cmp_cd, "flag": "2", "finGubun": "MAIN", "sDT": dt, "chartType": "svg"}
            for pk, frq in (("T2Y", "0"), ("T2Q", "1")):
                q = urllib.parse.urlencode({**t2, "frq": frq})
                _, v, body, nb, ms = fetch(cmp_cd, "c1050001_data", pk,
                                           f"{WISE}/company/ajax/c1050001_data.aspx?{q}")
                out.append(("c1050001_data", pk, v, body, nb, ms))
            for ym in ymms:
                q = urllib.parse.urlencode({**t2, "flag": "4", "frq": "0", "yymm": ym})
                _, v, body, nb, ms = fetch(cmp_cd, "c1050001_data", f"T4:{ym}",
                                           f"{WISE}/company/ajax/c1050001_data.aspx?{q}")
                out.append(("c1050001_data", f"T4:{ym}", v, body, nb, ms))
            # 추정기관수(analyst_count)·투자의견 요약은 c1010001 "정적 페이지"에만 있다
            # (실측 2026-09-01: 어떤 AJAX 에도 없음). 페이지 원문을 통째로 보존한다 —
            # 시세현황·신용등급 등 다른 정적 표와 encparam 도 같이 실려 온다.
            _, v, body, nb, ms = fetch(cmp_cd, "c1010001", "",
                                       f"{WISE}/v2/company/c1010001.aspx?cmp_cd={cmp_cd}&cn=")
            out.append(("c1010001", "", v, body, nb, ms))
            # 컨센서스의 나머지 항목 축 — cF3002(손익 8항목 E + 차기분기 E 동봉) · cF4002(지표 E).
            # 연간 호출 하나에 DATAQ1~6(분기)까지 실려 오므로 분기 별도 호출은 없다 (실측).
            # finGubun 은 MAIN(주재무제표) — 연결 재무제표가 있는 회사는 연결, 별도만 내는 회사는 별도가
            # 온다. IFRSL(연결 고정)로 부르면 별도만 내는 회사(2026-09-26 실측 스테이지 808 중
            # 84, 예 샘씨엔에스 252990)의 값이 전부 NULL 로 와서 조용히 결측이 된다(DQ-5). 기준은 YYMM
            # 라벨의 "(IFRS연결)/(IFRS별도)" 로 stage `fs_basis` 에 그대로 남는다.
            for ep, pk, extra in FIN_REQUESTS:
                q = urllib.parse.urlencode({"cmp_cd": cmp_cd, "finGubun": FIN_GUBUN, "cn": "",
                                            "encparam": encparam(), **extra})
                _, v, body, nb, ms = fetch(cmp_cd, ep, pk, f"{WISE}/company/{ep}.aspx?{q}")
                if v == "ok" and body[:1] != b"{":
                    encparam(refresh=True)          # 토큰 만료 의심 — 1회 갱신 후 재시도
                    q = urllib.parse.urlencode({"cmp_cd": cmp_cd, "finGubun": FIN_GUBUN, "cn": "",
                                                "encparam": encparam(), **extra})
                    _, v, body, nb, ms = fetch(cmp_cd, ep, pk, f"{WISE}/company/{ep}.aspx?{q}")
                out.append((ep, pk, v if body[:1] == b"{" or v != "ok" else "notjson",
                            body, nb, ms))
        return cmp_cd, covered, out

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for cmp_cd, covered, results in ex.map(collect, tks):
            for ep, pk, v, body, nb, ms in results:
                n_req += 1
                if v == "ok":
                    bad = validate(ep, body)
                    if bad:
                        v = f"bad/{bad}"    # 저장하지 않고 판정만 — 조용한 실패 차단
                        badkinds[bad] = badkinds.get(bad, 0) + 1
                con.execute("INSERT INTO ws_call_log VALUES (?,?,?,?,?,?,?)",
                            (now_utc(), cmp_cd, ep, pk, v, nb, ms))
                if v == "ok" and body:
                    n_ok += 1
                    con.execute("INSERT OR REPLACE INTO ws_raw VALUES (?,?,?,?,?,?,?,?)",
                                (cmp_cd, ep, pk or "", today, zlib.compress(body, 6),
                                 hashlib.sha256(body).hexdigest(), nb, now_utc()))
            con.execute("INSERT OR REPLACE INTO ws_coverage VALUES (?,?,?)",
                        (cmp_cd, "covered" if covered else "none", now_utc()))
            n_cov += covered
            n_none += not covered
            con.commit()
            done_n = n_cov + n_none
            if done_n % 200 == 0:
                el = time.time() - t0
                print(f"  {done_n:>6,}/{len(tks):,}  요청 {n_req:,} (ok {n_ok:,}) "
                      f"· 커버 {n_cov:,}/무 {n_none:,} · {n_req/el:.1f}req/s", flush=True)

    el = time.time() - t0
    n_bad = sum(badkinds.values())
    print(f"\n  ④ 종료 — 종목 {n_cov+n_none:,} (커버 {n_cov:,} · 무커버 {n_none:,}) "
          f"· 요청 {n_req:,} · {el/60:.1f}분 · {n_req/max(el,1):.1f}req/s", flush=True)
    if not a.limit:          # 위 불변식 — --limit 런(시험용)은 런 로그를 남기지 않는다
        con.execute("INSERT INTO ws_run_log VALUES (?,?,?,?,?,?,?)",
                    (now_utc(), run_mode, n_cov + n_none, n_req, n_ok, n_bad,
                     json.dumps(badkinds, ensure_ascii=False)))
    if n_bad:
        print(f"  ⚠⚠ 본문 검증 실패 {n_bad}건 — {badkinds}", flush=True)
        if badkinds.get("struct_changed") or badkinds.get("marker_missing"):
            print("  ⚠⚠ 구조 개편 의심 — 파서 점검 전까지 해당 종목 결측을 신뢰하지 말 것",
                  flush=True)
    con.commit()
    if not a.limit:
        refetch_contradicted(con, today)
    con.close()


if __name__ == "__main__":
    main()
