"""equity 테이블 선언의 타입 (EQUITY_DESIGN v1.2 §2·§3). 선언은 rules_<단계>.py 가 한다.

stage `model.TableRule` 과 달리 캐스팅 축(`ColumnRule.kind/precision`)이 없다 — 입력이 이미
타입 있는 parquet 이기 때문이다. 대신 조인층의 축이 들어간다:
  inputs(무엇을 읽는가) · eg1_*_sql(EG1 등식) · available_rule(EG2) · reject_reasons(EG3 어휘).
stage 컬럼명은 `stage.rules.RULES[<table>].columns[].name` 이 정본이고 EG0 가 실물 대조한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from stage import model as stage_model

if TYPE_CHECKING:                       # 순환 import 회피 — gates 가 model 을 읽는다
    from collections.abc import Callable

    import duckdb
    from stage import manifest
    from stage.gates import GateResult

    from .gates import EquityGateContext

    ExtraGate = Callable[[EquityGateContext], GateResult]
    DeclareHook = Callable[["duckdb.DuckDBPyConnection", "EquityTable"], None]

RULES_VERSION = "e1.48.0"                # BuildRecord.rules_version 에 실린다.
# 규칙(sql/*.sql·rules_*.py·게이트 술어)이 산출을 바꾸는 변경이면 반드시 올린다 — EG5a 는 같은
# 판본의 직전 빌드하고만 해시를 비교하고, 판본이 다르면 skip(rules_changed) 한다(09-05 corp_event
# 4차·S05-4 실측).
# e1.1.0: EG5a rules_changed 도입 · e1.2.0: corp_event 종류 어휘 대응표(S05-4)
# e1.3.0: S06-2 기준가 원천 · e1.3.1: S03C 기업행위 창에서 unknown_price_only 제외
# e1.3.0: S06-2 — price_daily +change_krw·base_price_krw · adj_factor 원천 krx_base_price(사건 교체·
#         unknown_krx·unknown_price_only 신규 행)
# e1.4.0: S19·S20 — `FieldProfile` 선언면 신설(`EquityTable.field_profiles`·`declarations` 훅) +
#         `dataset_profile`·`factor_readiness` 두 선언표. 기존 22테이블의 **산출은 바뀌지 않지만**
#         선언이 늘어 EG5a 비교 대상이 달라지므로 판본을 올린다(GATES §2-4 규약).
# e1.5.0: S19-2 — 격자 3테이블(`flow_daily`·`short_daily`·`credit_daily`)이 `field_profiles` 로
#         6필드를 선언하고 `rules_s19.SOURCE_TABLES` 가 22 → 25 로 늘었다. 세 격자 테이블의 산출은
#         그대로지만 `dataset_profile` 66 → 72행 · `factor_readiness` 판정(31/23 → 35/19)이
#         바뀐다.
# e1.6.0: S23 — 전방 조정가 표 `price_adj_daily` 신설(28번째 테이블). 두 가지가 산출을 바꾼다:
#         ① 전방 조정 매크로 `v_adj_price_fwd`·`v_adj_volume_fwd` 의 누적을 `security_span`
#            구간 안으로 제한(재상장 2종의 이전 구간 계수 누출 제거) — `_asof/` 표본이 달라질 수
#            있어 EG5c 는 `catalog --rebase-asof` 승인이 필요하다
#         ② `price.adj_close` 필드 선언의 소유 테이블이 `adj_factor`(뷰) → `price_adj_daily`(표)
#            로 옮겨 `dataset_profile` 행의 `table_name`·`available_date_basis`·`coverage_basis`
#            가 바뀐다(행수 72 는 그대로). `rules_s19.SOURCE_TABLES` 25 → 26.
# e1.7.0: DEFECT-10 — `adj_factor` 에 `no_bar_after_apply` 열 신설. 적용일 이후 그 종목의
#         `price_kind='trade'` 행이 하나도 없으면 참이다(서버 26행). 커널은 사건 시점 이후 바가
#         있는 세션을 반드시 찾으므로 이런 행을 그냥 내보내면 전 종목 백테스트 run 전체가 죽는다
#         (TECH_DEBT §10). equity 는 사건을 버리지 않고 사실만 싣는다 — 정지 중 감자는 보유 수량을
#         실제로 바꾸고, 26건 중 18건은 거래소가 정지 기간에 기준가를 공표했다. 기존 열의 값은
#         바뀌지 않지만 선언 컬럼이 늘어 EG5a 비교 대상이 달라진다.
# e1.8.0: S05 ratio 복구 — `corp_event` 에 `ratio_basis` 열 신설(disclosed·krx_shares·none)하고,
#         자본변동만 있어 `ratio` 가 비었던 **무상증자**를 KRX 상장주식수 변화로 유도한다
#         (사건일 직전 값 대비 `bonus_ratio_window_sessions`=25 세션 뒤 값, 증가폭이
#         `krx_share_change_tol` 초과일 때만). 감자는 유도하지 않는다 — 유상증자와 묶여 돌아
#         창 안 주식수가 내려갔다 올라온다(대조군 75분위 2.0). 근거·게이트는 RATIO_RECOVERY.md.
#         `corp_event.ratio` 가 채워지면 `adj_factor` 계수와 `price_adj_daily` 조정가가 바뀐다.
# e1.9.0: S05 유형 확장 — `corp_event` 가 **자사주 취득(`treasury_buy`)·CB 발행(`cb_issue`)** 을
#         싣는다(원천 `stg_event_tsstk_aq`·`stg_event_cvbd_is`). 둘은 **가격 조정 사건이 아니다** —
#         자사주는 주식수가 안 변하고(금고주) CB 는 그날 주식수가 안 변한다. `ratio` NULL ·
#         `amount_krw` 가 값을 나르며 `adj_factor` 는 계수 4유형만 읽어 조정 축과 격리된다.
#         `MVP_EVENT_TYPES` 를 `FACTOR_BEARING_TYPES`(계수를 내는 4종)로 재정의하고
#         `FACT_ONLY_TYPES`(사실만 싣는 2종)를 신설했다. 게이트 축도 「MVP 밖」에서
#         「적재 어휘 밖」으로 바뀌고, 사실 유형이 ratio 를 갖거나 계수 유형이 금액을 갖는 것을
#         폐기형으로 막는다. 팩터 준비도 **35 → 37**(E05 자사주 발표 · E06 유상증자·CB 발행).
#         유상증자(`stg_event_piic`)는 **아직 못 싣는다** — 신주배정기준일 컬럼이 없고
#         `ssl_bgd`/`ssl_edd` 채움률이 5.9% 라 가격 축 효력일을 정할 수 없다.
# e1.10.0: S08-2 외국인 보유 — `flow_daily` 에 `foreign_wght_pct`·`foreign_limit_exh_pct`·
#         `foreign_poss_shr` 3컬럼 신설(원천 `stg_foreign_daily`, 키움 ka10008, 서버 7,682,844행 ·
#         2,602종목 · 2009-10-15 ~ 2026-08-24 · 결측 0). **원천 축이 없다** — 외국인 보유는 키움
#         한 곳뿐이라 `src='kis'` 행은 NULL 이고 0 으로 채우지 않는다. 격자 등식(EG1)은
#         (date, ticker) 축이라 행 수는 불변이다. 필드 `flow.foreign_ownership`·
#         `flow.foreign_limit_exhaustion` 선언(`dataset_profile` 72 → 74, FIELD_MAP §2 42 → 43)
#         으로 팩터 준비도 **37 → 39**(F02 외국인 보유비중 변화 · F08 한도소진율).
# e1.11.0: F05 재정의 — 팩터가 `short.short_balance_ratio` 라는 **만들지 않기로 확정한 필드**를
#         요구하고 있었다(분모 상장주식수가 다른 표에 있어 셀 하나로 굽지 않는다). 실재하는
#         `short_daily.short_volume_kiwoom_shr` 위에 `short.short_sale_volume` 을 선언하고
#         팩터 요구 재료를 그것 + `price.shares_outstanding` 으로 바꿨다(나눗셈은 팩터층 몫).
#         이름도 「공매도 잔고비율」 → 「공매도 거래비중」으로 정정했다 — 진짜 잔고는 취득 불가로
#         확정됐다(FACTORS §12 F45). `dataset_profile` 74 → 75 · FIELD_MAP §2 43 → 44 ·
#         팩터 준비도 **39 → 40**.
# e1.12.0: GAP-03 종결 — 「기관」을 **원장 합계 컬럼(`orgn_krw`)** 으로 확정하고
#         `flow.institution_net_buy` 의 `requires_confirmation` 을 껐다. 서버 전수 실측에서
#         orgn 은 부분의 합으로 재구성되지 않는다(7주체 정확 일치 80.9% · 100만원 이내 94.0%,
#         국가를 더한 8주체도 82.9% / 97.7%). 어긋나는 방향이 부호 반반(−728,422 / +708,362)이고
#         7주체 결측과 무관해 특정 주체 누락이 아니라 원장 자체의 반올림·집계 잡음이다.
#         원장이 정본이라는 원칙대로 합계를 쓰고 7주체 컬럼은 그대로 다 나간다.
#         팩터 준비도 **40 → 41** (F03 기관 순매수 강도).
# e1.13.0: S02-2 벤치마크 — `index_daily` 위에 `benchmark.close` 선언(R04 시장 베타).
#         막혀 있던 것은 데이터가 아니라 **주소 체계**였다: 서버 347,821행 · 코스피 51지수 ·
#         코스닥 40지수 · 2010-01-04 ~ 2026-08-20 이고 벤치마크 4종 종가 결측 0 인데, 소비 규약이
#         모든 값을 `security_id` 로 부르는 반면 지수는 종목이 아니라 선언을 안 했다. 커버 축을
#         `table_rows`(fin_std 계열과 같은 축)로 두어 해결한다. `dataset_profile` 75 → 76 ·
#         FIELD_MAP §2 스코프 33 → 34 · 팩터 준비도 **41 → 42**.
#         **어댑터가 `idx:` 주소를 서빙하는 것은 별개다** — 선언은 재료가 카탈로그에 있다는 뜻이고
#         통로 개설은 소비층(엔진 계약) 몫이다.
# e1.14.0: 병렬 4슬라이스(2026-09-08) — **팩터 준비도 54/54 전부 ready** (42 → 54, blocked 0).
#         ① 컨센서스 6개(G05~G10): 원천 우선순위(consensus_daily 는 v3 우선·opinion_daily 는
#            wise 우선 — 「PIT 근거가 실측인 축을 먼저」)·단위(억원/원/배)·대상기간(FY1) 규약을
#            evidence 로 승격하고 `consensus.*` 8필드 플래그 해제. WISE 이력 개방은 하지 않음.
#         ② 재무 3개(V03·Q03·G01): `fin_std.revenue_basis_prev` 컬럼 신설(직전 회계연도 같은
#            보고서의 기준). 기준 전환 367행·136법인, 합산식 낀 것 18법인(삼성카드 −12% ·
#            메리츠 −70% · 한국금융지주 −72% · 한화생명 0→24.6조). `financial.revenue` 플래그
#            해제 + `financial.revenue_basis`·`_prev` 내부 필드 선언.
#         ③ G04: 요구 재료를 `financial.eps_basic`(분할 미조정) → `net_income` +
#            `shares_outstanding`.
#            `FACTORS.md` 정본 계산식 갱신은 사람 승인 항목.
#         ④ E07: `universe.admin_state` 플래그 해제 — 코스피 창 근사 비대칭을 소비 규약으로 명시.
#         ⑤ F04: `flow_daily.pension_net_buy_kiwoom_krw` 신설(키움 전용) + `flow.pension_net_buy`
#            선언. KIS 「기금」 대응은 검증 불가(겹침 0)라 배제 — 한 표 안에서 필드마다 원천이
#            다를 수 있다는 규약을 이 필드가 처음 세운다.
#         `dataset_profile` 76 → 79(내부 44 · 대응표 35) · FIELD_MAP §2 44 → 45.

# e1.15.0: 일일 증분 v2 페이즈 B.2 — **날짜 상수 파생 + 저녁 잠정판**. 셋이 산출·판정을 바꾼다:
#         ① 날짜 상수 3개(`trading_calendar.backfill_end`·`security.backfill_end`·
#            `adj_factor.asof_for_jump_check`)를 baseline 상수에서 **유도값**으로 바꿨다. EG17 의
#            상한 술어는 「캘린더 max == stage `stg_price_daily` max」 + 「직전 빌드 max 이상
#            (퇴행 금지)」이고, `security.sql` 은 자기 거래일 축(`td`)의 max 를 쓴다. 새 거래일이
#            들어올 때마다 사람이 상수를 올려야 하던 고장(v1 §7 D)이 사라진다.
#         ② `price_daily` 에 **잠정 T 행**(결정 V2-2)과 컬럼 `basis`(krx·evening)·
#            `corp_action_pending` 이 생겼다. KRX 에 없는 최신 거래일이 키움
#            `stg_flow_daily_kiwoom`(ka10060)에 있으면 그 종가·거래량으로 T 행을 만든다 —
#            OHLC·거래대금·주식수는 NULL 이고 시총도 NULL 이다. 아침 확정판에서 KRX 행이
#            자연 교체한다(같은 (ticker,date) 가 KRX 에 생기면 evening 행은 만들어지지 않는다).
#         ③ 새 게이트 **EG14**(price_daily) — 최신 KRX 세션 창의 행수가 유니버스 대비
#            `recent_session_row_ratio_min` 이상이고 종가 NULL 0. 고정 표본(EG5c)이 과거 날짜로
#            굳은 대신 최신 구간을 보는 축이다.
#         빌드 축에도 판(basis)이 생겼다 — `--basis evening|morning` → build_id 접두 `e_`/`m_`
#         (기본 `b_`)이고 `_meta.json`·MANIFEST `BuildRecord.basis` 에 실린다(어휘는 stage 정본).
# e1.16.0: 2026-09-19 파이프라인 전수 감사 수정(플랜 §3 갈래 3). 다섯이 산출·판정을 바꾼다:
#         ① `price_daily` 저녁 잠정 행을 **상장 축**으로 제한(DEFECT-E07) — `listed_now` =
#            KRX 일별 마스터 최신일 ∪ ETF 가격 원장 최신일. 키움 ka10060 이 정리매매 끝난 종목도
#            하루 더 주기 때문이다. EG1 우변도 같은 술어를 쓰고, 걸러진 행수는 기록형
#            `n_evening_rows_not_listed` 다. `price_adj_daily` 도 따라서 줄어든다.
#         ② `disclosure_version.date_check` 어휘에 **`not_parsed`** 추가(DEFECT-F02) — ZIP 은
#            있는데 문서층이 아직 안 본 정정을 `no_page`(문서 품질 사실)와 가른다. 판정 축은
#            같은 판으로 고정된 `stg_doc_meta` 의 rcept_no 존재다.
#         ③ 새 공용 게이트 **EG21**(최신 구간 행수 완결성, DEFECT-C06) — `flow_daily`·
#            `short_daily`·`credit_daily`·`opinion_daily` 에 등록. 일일 운영에서 EG5a 가 항상
#            skip(inputs_changed) 이고 EG5c 표본이 과거로 굳어 생긴 감시 공백을 메운다.
#         ④ `EG3_fin_std` 에 최근 구간 `period_end` 추정 폴백 비율(DEFECT-F01) — 상수
#            `fin_std_inferred_recent_ratio_max` 등재 시 폐기형, 미등재면 기록형.
#         ⑤ `credit.margin_balance` 권장 랙 1 → 3 세션(DEFECT-E01) · KIS 축 4필드를 내부
#            스코프로 선언(DEFECT-E02) → `dataset_profile` 79 → 83행.
#         산출 자체가 안 바뀌는 항목(카탈로그·계약 자원 제한 C04 · rebase 승인 기록 C08 ·
#         롤백 C03 · 빌드 순서 파일 C09)도 같은 판에 들어간다.
# e1.17.0: S25 `sector_snapshot` 신설(WICS 주간 판) — 표가 하나 늘고 매크로 `v_sector(as_of)` 가
#          붙는다(플랜 wics-weekly T3).
# e1.18.0: DQ-8 — `fin_std` capex 자산별 합 tier `d_ppe_parts`(kind concept + nm_nonstd, `sum`) 와
#          `capex_basis` 열 신설. 집계 줄을 안 쓰고 유형자산 취득을 자산별로 나눠 적는 회사의
#          `capex_ytd` 가 NULL 에서 값으로 바뀐다(FY2025 연간 211사).
# e1.19.0: DQ-8 후속 F-A1·F-A2·F-A3 — `fin_std` 의 세 가지가 산출을 바꾼다:
#          ① tier `e_ppe_combined` 신설 — 유형자산과 투자부동산을 **한 줄로** 적는 7사
#             (024110·030200 KT·000370·046890 …)를 `capex_basis='ppe_incl_invprop'` 로 싣는다.
#             자산별 합(tier d)이 있으면 그것이 이긴다. 자산별 비표준 이름도 3종 늘었다.
#          ② **이름 대조를 공백 뗀 판으로** 바꿨다(`fin.account_nm_norm` ↔ `_acct` 토큰,
#             `rules_s12.norm_nm`). 계정명 공백이 회사마다 임의라(CF 90,456행) `영업활동으로 인한
#             순현금흐름` 같은 줄이 결측이었다. `cf_operating_ytd` 이름 목록에
#             `영업활동으로인한순현금흐름` 을 더했고 `영업활동으로부터창출된현금흐름`(이자·법인세
#             차감 전 소계)은 **넣지 않는다**. 계정명 폴백(tier c)으로 값을 받는 행이 늘어난다.
#          ③ **capex 0 규칙**(`capex_zero` CTE) — 현금흐름표는 있는데(영업·투자 소계 존재)
#             유형자산 취득 줄이 아예 없거나 집계 줄이 값 공란인 그룹은 `capex_ytd = 0` ·
#             `capex_basis='none_in_cf'`. 현금흐름표는 현금흐름을 다 적으므로 줄이 없다는 것은
#             안 샀다는 뜻이다(FY2025 92사 + 9사). 표가 없는 그룹은 NULL(`unavailable`) 이다.
#          어휘가 3 → 5종(`CAPEX_BASIS_VOCAB`)으로 늘어 EG3_fin_std 의 어휘 폐쇄 판정도 바뀐다.
# e1.20.0: e1.19.0 서버 재빌드(m_20260926T130415)에서 드러난 회귀 둘 + 목록 확장(F-A4):
#          ① `d_ppe_parts` 의 `agg` 를 `sum` → **`sum_abs`**(크기의 합). 한 표 안에서 표준 태그
#             줄은 +, 비표준 줄은 − 로 적는 회사가 있어(00402989 FY2016) 공백 정규화로 음수 줄이
#             새로 걸리자 합이 상계됐다(ppe_parts 361행 중 53행 감소). `ppe_parts` capex 는 이제
#             **언제나 양의 크기**다. `sum`(금융업 매출 대체·lease_liab)은 그대로 부호를 지킨다.
#          ② `pick` 이 **공백 없는 원문**(`hit.nm_exact=0`)을 먼저 본다. 정규화 뒤 공백 변형이
#             함께 걸려 값이 갈리면서 `cf_operating_ytd` 2행이 값 → NULL 로 퇴행했다
#             (00364795 FY2018 · 00926522 2019). 정규화가 없던 때 뽑히던 값이 그대로 남는다.
#          ③ `CAPEX_FALLBACK` 이름 목록을 **자산 종류 24 × 접미어 2 = 48종**으로 펼쳤다 —
#             표준계정코드를 하나도 안 단 회사는 모든 종류를 평이한 이름으로 적는다(00159971
#             FY2015 는 8줄 중 2줄만 세어졌다). 완전일치 규칙은 그대로다(곱집합을 펼칠 뿐).
# e1.21.0: T-H 1단계(플랜 2026-09-26-layer-fixes §11) — **NULL 사유 어휘 + 예상 대상 기준
#          커버리지**.
#          ① `capex_basis`·`revenue_basis` 의 `unavailable` 을 각각 둘로 갈랐다:
#             `no_cf_statement`(영업·투자 소계가 둘 다 없어 현금흐름표를 읽은 적이 없다 = F-A3
#             0 규칙의 분모 밖) / `unmapped`(표는 있는데 대응표가 못 잡았다), 매출은
#             `no_is_statement`(IS·CIS 행 없음) / `unmapped`. **값은 그대로고 라벨만 갈린다** —
#             재빌드 diff 에서 값 변경은 이 라벨 재명명뿐이어야 한다. 어휘가 5 → 6종(capex) ·
#             5 → 6종(revenue)으로 늘어 EG3 의 어휘 폐쇄·`n_revenue_basis_conflict` 판정도 바뀐다.
#             `wide_acct` 는 이제 `val` 이 아니라 **`grp`(그룹 축)** 에서 출발한다 — 24 계정이
#             하나도 안 걸린 그룹도 행을 가져야 사유를 말할 수 있다.
#          ② T-E(플랜 §9) 동승 — `fin_std` 가 계정명 공백 제거를 스스로 하지 않고 stage 의
#             `stg_fin.account_nm_norm`(stage RULES_VERSION 2.4.0)을 **선언 입력**으로 읽는다.
#             산출값은 불변이고 선언면만 늘었다(EQUITY_HANDOFF §6 의 인상 사유). e1.21.0 을 실은
#             판이 서버에 아직 없어(최신 e1.20.0) 같은 판본에 묶는다 — EG5a 비교축이 갈리지 않는다.
#          ② 새 게이트 **EG8_fin_std** — 그룹(`fs_div` × 템플릿(banking·insurance·standard) ×
#             `report_code`)마다 6 계정의 **예상 대상(채택 + 격리) 대비** 유효 비율을
#             `coverage_by_group` 으로 기록하고, 직전 커밋 빌드의 같은 metric 과 견줘 예상 대상
#             20 이상인 그룹의 비율이 0.5 이상 떨어지거나 0 이 되면 FAIL 한다(0.05 이상·영향
#             5건 이상은 기록형 warn). DQ-6(금융 템플릿 순이익 전건 NULL)·DQ-8(capex 311사
#             NULL)이 EG7 3% 를 안 넘은 이유는 분모가 「만들어진 행」이었기 때문이다.
# e1.22.0: 정정본의 원본 공시일 승계(09-30, `docs/research/2026-09-30-gpt-layer-debate.md` ③ · 사용자 승인).
#          DART API 는 정정본만 돌려주므로 `fin_std` 공개일이 정정 접수일이 되어 2016~ 행의 5%(사업보고서
#          13.9%)가 법정 기한을 한참 넘겨 찍혔다(백테스트에서 정정일까지 재무가 안 보이는 편향). 원본부터
#          그 판까지 정정이 모두 재무표를 건드리지 않았고 첫 장 원본 제출일이 확인되면 공개일 = 원본 접수일
#          (판 `rcept_dt` 는 그대로 — 그 행만 `available_date < rcept_dt`, basis 어휘는 derived 그대로).
#          파생 공개일(q4·cf_q)도 같은 축. `disclosure_version.corr_has_fin_item` 키워드에 '재무에 관한'
#          추가(보수화). 게이트: `n_available_ne_rcept_dt`(늦게 찍힘 금지)·`n_orig_filing_unwitnessed`(0 필수)
#          · `n_available_orig_filing`(기록형).
# e1.23.0: `security.name_abbrv_current`(KRX 약명) 추가(10-05 사용자 지적 — 엑셀이 정식명 '삼화콘덴서공업'을
#          보였다). 정식명 `name_current` 는 그대로고, fi_universe 이름·compat stock_name 이 약명을 쓴다.
# e1.24.0: opinion_daily EG8 추정기관수 비교가 wise 0 ≡ v3 NULL(10-06 G-42). 게이트 변경, 산출 불변.
# e1.25.0: 배포 묶음 4 갈래 4-1(플랜 `docs/plans/2026-10-07-batch4-inputs-excel.md`).
#          [기업행위 — 4-1a]
#          C-07(N-26 4.1) `adj_factor` — KRX 기준가가 확정한 ok 계수(사건 교체·unknown_krx)의
#          available_date = min(announce, apply_date)(정정 공시가 늦거나 신규 행이면 다음 세션으로
#          접혀 그 세션 가짜 급락·다음 날 급반등, 002070 2026-07-31) + EG3 재계산.
#          C-04(N-25 Q3) `corp_event` — 기준일이 캘린더 끝 D 뒤인 무상증자는 D 의 KRX 기준가가
#          비율을 확인할 때만 효력일 D, 아니면 대기(out_of_calendar); 입력 `price_daily`·`security`
#          (ETF 제외 — 기준가 후보 정합)·상수 `adj_factor.{base_price_tol_rel, price_match_tol_rel,
#          price_match_tol_abs}` 추가.
#          C-01(N-25 Q4) 아침 패스 실패 롤백 = latest_morning.json 의 확정판, before 의 모든 표
#          (산출 불변).
#          [공시일·정정 — 4-1b, stage 2.6.0 동반]
#          ① J-41(N-26 4.2) `fin_std` 공개일 원천을 `stg_disclosure.available_date`로 —
#             stage 보정 공개일(원천 rcept_dt 와 접수번호 날짜 중 늦은 쪽). 박셀바이오
#             재제출본이 최대 654일 앞당겨 보였다. 그 행은 `available_date > rcept_dt`
#             (rcept_dt 는 원천 그대로 기간 판정 축). stage 2.6.0 동반.
#          ② C-11(N-25 Q1) `disclosure_version.corr_has_fin_item` — 정정 사유가 재작성·
#             재감사·재발행·소급·재무제표수정이면 TRUE, 항목 표가 빈('[]') 정정은 NULL.
#             원본 공시일 승계가 그 정정에서 멈춘다(재작성 값에 원본 공시일이 붙던
#             look-ahead).
#          ③ G-21(N-25 Q2) `fin_std` 그룹 판본을 첫 접수 → **최신 접수**(max rcept_no)로,
#             값 줄도 그 접수 것만. 일일 수집이 덧붙인 정정 값이 반영되고 ord 가 바뀐
#             계정의 모호 NULL 이 사라진다. 그 판에 문서가 없으면 같은 정정 사슬
#             (disclosure_version 링크)의 최신 문서로 기간을 잇는다(`chain_doc` — 없으면 문서
#             없는 정정이 추정 창 밖일 때 그룹이 통째로 period_unresolved). EG3 기간 증인은 판
#             자신이고 자기 문서가 없을 때만 같은 사슬(자기 문서 우선 검증), 보충 규모는 기록형
#             `n_period_end_chain_doc`.
#          ④ N-26 4.10 `disclosure_version.available_date`·`first_correction_dt` 도 stage 공개일
#             축으로(J-41 — 재제출본 17행이 최대 654일 앞당겨 보였고 fi filing_late 가 이 축을
#             쓴다).
#             `rcept_dt`·`delay_days`·`date_check` 는 원천 rcept_dt 그대로.
#          게이트: EG3_fin_std 의 `n_available_ne_rcept_dt`·`n_orig_filing_unwitnessed` 와
#          EG3_disclosure_version 의 `n_available_ne_rcept_dt`·`n_corrections_mismatch` 가 stage
#          공개일 축으로(이름은 그대로), EG8 그룹 조인 키가 max(rcept_no) 로.
# e1.26.0: 배포 묶음 6 갈래 6-1·6-2 — Q-5 고침 ⑤(N-32 ②·N-33, 플랜
#          `docs/plans/2026-10-08-batch6-q5-price-only.md`). 미해결 사건의 KRX 기준가
#          비율을 가격 축에만 접는다(키움 수정주가 방식, 0단계 대조 148/150).
#          `adj_factor` 열 2개 신설: `price_only_factor`(⑤ 단위 (ticker, d) 마다 한 행에만
#          그날 기준가 ÷ 직전 행 종가, 나머지 1) · `price_resolution`(factor · price_only ·
#          price_only_dup · factor_near · price_only_near · unresolved). 계수 행의
#          available_date = min(announce, apply_date)(C-07 확장). factor_ok·price_factor·
#          share_factor·factor_source·apply_date·행 수는 그대로 — 두 백테스트 어댑터·EGC-04 의
#          사건 집합 불변. D6-1 주식 계열만(fund·ship_fund·reit 제외) · D6-2 price_only_near
#          ((c) 가드) · D6-3 factor_near = C-05 원안(형제 ok 억제 중복본 · 창 안 ok 적용일 ·
#          ok 접힘일의 not-ok 행, ② 사유 행·capred_paid 제외) ·
#          EG3_adj_factor ⑤ 폐기형 + EG8 계수 행 수정수익률 기록형(D6-5 승격 대기).
#          `price_adj_daily` 열 3개 신설(`cum_price_only_factor`·`n_price_only_applied`·
#          `n_price_unresolved_events`, D6-4 — `n_unadjusted_events` 뜻 유지) · 조정 OHLC =
#          원주가 × 누적 share ÷ 누적 ⑤ · 거래량·기존 누적계수 열 불변. 매크로
#          `v_adj_price_fwd`·`v_adj_price` 도 같은 ⑤ 누적(출력 열 불변) — `_asof/` 표본
#          (v_adj_price·v_adj_price_fwd)이 ⑤ 종목에서 바뀌어 EG5c 는 `catalog --rebase-asof`
#          승인이 필요하다(D6-6).
# ── main 계보(#227·#248·#259, 2026-09-27~28) — 위 e1.17.0~e1.19.0 과 **같은 번호가 다른 규칙**이다.
#    두 갈래가 d0372a4d(2026-09-20, e1.16.0)에서 갈라져 번호를 따로 올렸다. 서버 운영 판(배포
#    브랜치)의 e1.17~e1.26 은 위 브랜치 계보이고, 아래 세 번호는 main 코드의 판본이다. 판의
#    `rules_version` 문자열만으로 계보를 가를 수 없을 때는 빌드 rev 로 가른다.
# main e1.17.0: 2026-09-27 재무 흐름 필드 TTM(#212·#227). `factor_readiness`(S20)의 evidence·caveat
#         문구가 바뀐다 — V02·V04·G01·G02·G04 는 TTM 기간, Q04·Q05·V05·Q07 은 TTM 과 원 계정의
#         기간 차이를 적는다. S12 `FIELDS_FIN` 의 흐름 5필드 label·evidence(TTM)도 바뀌어
#         `fin_std` 의 `field_profiles` 를 거쳐 `dataset_profile`(S19) 산출도 달라진다(`fin_std`
#         값 자체는 그대로다). 같은 입력에서 두 산출 해시가 달라지므로 EG5a 비교 판을 올린다.
#         카탈로그 매크로 `v_fin_latest`(TTM 분기값을 회계기간 축에서 세운다)는 빌드 산출이 아니라
#         `catalog` 재생성으로 반영된다.
# main e1.18.0: 2026-09-27 `fin_std`(S12) 4분기·현금흐름 분기 파생의 묶음 축(#236). `bsns_year` 대신
#         기간 말일(사업보고서 말일에서 보고서 종류만큼 당긴 달의 말일)로 같은 회계연도를 찾는다 —
#         비12월 결산에서 다음 회계연도 분기를 빼던 값과 그 공개일이 바뀌고, 구성 행을 산출에 남는
#         행으로 좁혀 격리된 분기로 만든 파생도 사라진다. `dataset_profile` 의 내부 스코프 필드
#         `financial.cf_operating_q` 커버율도 따라 바뀐다.
# main e1.19.0: 2026-09-28 `price.adj_close` 의 `field_scope` 가 `internal` → `field_map`(S23 선언). #218 이
#         레지스트리 가격 변화 팩터를 이 필드로 옮겨 FIELD_MAP §2 어휘가 됐다(문서 감사 결정 5).
#         값·랙·커버는 그대로이고 `dataset_profile` 한 행의 `field_scope`·`evidence` 만 바뀐다.
# e1.27.0: Q-4 main 역병합(N-40 ③) — 두 계보의 합. 브랜치 e1.26.0 판과 견줘 빌드 산출이 바뀌는
#          것은 main 계보의 세 변경뿐이다(브랜치 쪽 규칙은 그대로 들어온다):
#          ① `fin_std`(S12) 4분기·현금흐름 분기 파생의 묶음 축을 회계기간 축으로(main e1.18.0, #236).
#             비12월 결산 법인의 `*_q4_derived`·`cf_*_q`·`capex_q` 와 그 `*_available_date`·`*_n_rows`
#             가 바뀌고, 구성 행을 산출에 남는 행(격리·duplicate_vintage 제외)으로 좁혀 격리된 분기로
#             만든 파생과 격리 행 자신의 파생이 사라진다. 공개일 축은 브랜치 e1.25.0 의 stage 보정
#             공개일(`avail_dt`, J-41·C-11)을 그대로 쓴다 — main 판은 원천 `rcept_dt` 였는데, 그대로
#             두면 J-41 재제출본에서 파생 공개일이 자기 행 공개일보다 앞서 EG3 의
#             `n_derived_available_before_row` 가 깨지고 파생 값이 구성 행보다 먼저 보인다.
#          ② `dataset_profile`(S19): `FIELDS_FIN` 흐름 5필드 label·evidence(TTM, main e1.17.0) ·
#             `price.adj_close` field_scope internal → field_map(main e1.19.0 — evidence 는 브랜치 ⑤
#             문구와 합쳤다) · ① 에 따른 `financial.cf_operating_q` 커버율. 선언 84행(field_map 36 ·
#             internal 48).
#          ③ `factor_readiness`(S20): evidence·caveat 문구(TTM 기간, main e1.17.0).
#          빌드 산출이 아닌 것: 카탈로그 매크로는 main `v_fin_latest`(TTM 분기값을 뷰가 회계기간 축에서
#          세운다·`period_frontier`·TTM 공개일 열) · `v_credit_balance` · `v_unfolded_event` · `v_adj_close`
#          와 브랜치 `v_sector` 의 합집합 12개, 계약(EG-C) 대상은 워크벤치 facade
#          (`_engine/strategy_workbench`, #372). 판본이 바뀌어 첫 빌드는 EG5a 가 skip 이므로 두 번
#          지어 재현성을 확인한다(EQUITY_HANDOFF §6).
# e1.28.0: E-1(v3 컷오버 트랙, QL-E 리뷰 MAJOR-2) `adj_factor` — ok 계수는 KRX 기준가가 확인한 세션에만.
#          (a)(b)(c) 가 원수익률 대신 기준가 후보(bp) 세션의 기준가 비 |r / pf − 1| ≤ tol 로 세션을
#          고른다 — 기준가 = 직전 종가(조정 없음)인 날은 후보 밖. 소액은 명목 세션만(그 ±
#          `base_match_window_sessions` 는 S06-2 (a)). 못 찾으면 옛 원수익률 판정의 세션 s 로 사유를
#          가른다: s 가 기준가 후보 → 옛 경로(conflict → krx_base_inconsistent), 아니면 신설 사유
#          `no_base_price_evidence`(apply_basis unmatched·명목 세션), 원수익률도 못 맞추면
#          no_price_match. 같은 날 억제는 기준가로 찾은 후보가 반증 경로 후보보다 먼저(via_raw).
#          ok 행의 apply_basis 는 krx_base_price 뿐(`OK_APPLY_BASIS`, EG3 `n_ok_apply_basis_bad`).
#          로컬 10-03 판 재생: 238행·138종목 변화 — ok → not-ok 103(no_base_price_evidence 102 —
#          소액 자기주식 소각 감자 72 등 · same_day_suppressed 1), 다른 날로 옮긴 ok 12(240600 등),
#          미매칭 → ok 11,
#          기준가가 안 바뀐 날의 계수 접힘 114 → 0, 그 밖 (종목, 날짜) 가격 단계는 KRX 기준가 사슬
#          대조 범주 불변. 열·행 grain 불변 — fi·모델 계약 불변(값만 바뀜).
# e1.29.0: K1-6a(v3 컷오버 트랙) EG3_adj_factor 기록형 지표 — not-ok 행을 배타·완전한 묶음(가격 축
#          해소 4갈래 + 미해결 4묶음 + unclassified, 정본 `rules_s06.not_ok_bucket_sql`)으로 센다.
#          게이트 판정·산출 불변(e1.24.0 과 같은 '게이트 변경, 산출 불변' — 규칙 파일이 바뀌면
#          올린다는 K1-13 을 따른다). 정의·처리 규칙은 EQUITY_GATES §14.
# e1.30.0: S26 WISE 3표 신설(`consensus_matrix`·`consensus_annual`·`fin_ratio_wise`, 필드 13) ·
#          `flow_daily` 필드 `flow.private_fund_net_buy` 선언 · `rules_s19.SOURCE_TABLES` 26 → 29.
#          `dataset_profile` 행이 14 늘고 기존 표의 산출은 그대로다(플랜 `2026-10-22-equity-wise-fields`).
# ── main 계보 2차(e8400fba 이후 main, #589·#590·#592, 2026-10-20) — 위 브랜치 e1.20.0·e1.21.0 과
#    **같은 번호가 다른 규칙**이다. 서버는 이 두 판을 지은 적이 없다(배포는 늘 브랜치 계보였다).
# main e1.20.0: 2026-10-20 자사주 취득 금액을 주식 종류별 class-row 로 나눈다(#589). 보통주 티커는
#         보통주식분(`aqpln_prc_ostk`)만, 결정일에 상장돼 있던 우선주가 하나인 법인의 우선주
#         티커는 기타주식분(`aqpln_prc_estk`)만 받는다. 그런 우선주가 없으면 `unlisted_class`,
#         둘 이상이면 `class_ambiguous`(둘 다 범위 밖)이고, 상장 여부는 `security_span` 구간으로
#         본다(#590 리뷰 P3-1). 기타주식만 산 공시는 보통주 행이 없다. `corp_event` 의 행·
#         `amount_krw` 와 `dataset_profile` 의 `event.buyback_amount` 커버가 바뀐다. 같은 판에서
#         S19·S20 문장의 「E05 행 0」 서술을 지금 원장대로 고치고(#588) E05 에 레지스트리
#         `event.buyback_announcement` 를 옮겨 단다(I03 은 사업보고서 확정치 축이라 그 팩터의
#         재료가 아니다).
# main e1.21.0: 2026-10-20 S19 `table_rows` 축 커버율의 분모에도 `row_filter` 를 건다(#592). 전에는
#         분자에만 걸려 분모가 창 안 측정 테이블 전 행이었고, `event.buyback_amount` 커버가 다른
#         사건 유형의 수에 흔들렸다(절단본 40/50 → 40/41). `row_filter` 가 있는 `table_rows` 다섯
#         필드(`event.buyback_amount`·`capital_raise_amount`·`insider_net_buy`·
#         `insider_stake_change`·`major_holder_stake`)의 `dataset_profile` `n_denominator`·
#         `estimated_coverage_pct` 가 바뀐다. 분자·창·S20 판정은 그대로다.
# e1.31.0: 갈래 병합 2차(main 4859372f ↔ 서버 갈래 fc6c91eb + W 80102a79, 플랜
#          `2026-10-24-ledger-merge`) — 브랜치 e1.30.0 판과 견줘 빌드 산출이 바뀌는 것은 main 계보
#          둘이다: ① `corp_event` `treasury_buy` 주식 종류별 class-row(main e1.20.0)
#          ② `dataset_profile` `table_rows` 커버율 분모의 `row_filter`(main e1.21.0) · 그
#          evidence 와 S20 문구. 브랜치 쪽 규칙은 그대로 들어온다. 판본이 바뀌어 첫 빌드는 EG5a 가
#          skip 이므로 같은 입력으로 두 번 지어 재현성을 확인한다(EQUITY_HANDOFF §6).
# e1.32.0: 연구 DB 재무 묶음 S1(플랜 `2026-10-28-research-db-s1`, 다섯 PR 을 한 판본·한 번에 배포).
#          S1-b `fin_std` 정정 승계를 값으로 판정 — 원장에 남은 원본 판 줄과 정정 판 줄이 네 표(BS·IS·CIS·CF)
#          다중집합으로 같을 때만 원본 공시일을 잇는다(링크·첫 장 날짜 확인 그대로, 낱말 `corr_has_fin_item`
#          은 안 읽는다). 원본 줄 없는 백필 구간은 정정일로 늦춰지고 값이 같은 재작성·재감사 정정은 앞당겨진다
#          (공개일 셋만 — 값·행 불변). EG3 `n_orig_filing_unwitnessed` 는 링크·날짜 + 양방향 EXCEPT ALL 로 재증언.
#          S1-c `fin_std` 값 품질 격리 2종(`total_asset_nonpositive` · `unit_scale_suspect` — 자산총계 양수 시계열 앞뒤
#          4칸 이동중앙값 대비 100배, baseline `unit_scale_log10_min`·`unit_scale_min_rows`)과 접수 지연 상한을 정정
#          사슬의 원본 접수일로(링크가 확인된 정정만 — S1-b 승계와 같은 `date_check` 조건. 원본을 제때 낸 늦은 정정이
#          돌아온다). 격리 행은 4분기·현금흐름 분기 파생에서도 빠진다.
#          EG3 `n_total_asset_nonpositive`(불변식) · `n_bs_identity_gap_gt_1pct`(기록형).
#          S1-d `fin_std` 4분기 = 연간 − 3분기 9개월 누계(3개월 값을 고른 그 줄들의 `thstrm_add_amount`, 성립 조건·
#          공개일 축 불변) · 매출 기준 불일치면 매출 4분기만, 음수 매출 4분기면 손익 4분기 전부 NULL · 새 열
#          `q4_derived_basis`·`flow_3m_is_ytd` · EG3 `n_q4_negative_revenue`·`n_q4_basis_label_conflict`. 카탈로그
#          `v_fin_latest` 는 사업보고서 분기값을 fin_std 4분기로 읽고 누계 칸 분기를 품은 TTM 을 비운다(연간 행 TTM 불변).
#          S1-e `corp_event` 자사주 기타주식분 — 결정일 전에 폐지된 우선주가 법인에 있으면 결정일 상장 우선주가 하나여도
#          class_ambiguous(범위 밖)로 둔다(#590 리뷰 P3-1 을 뒤집음, 한화 2026-01-14). treasury_buy 행만 줄 수 있다.
# e1.33.0: v3 컷오버 트랙 PR-10 — `price_daily` 저녁 잠정 T 행 분기(e1.15.0, 키움 ka10060 종가 · `listed_now`
#          상장 축 DEFECT-E07)를 걷었다. 21:20 연구 저녁 빌드는 그림자 시작(10-14)에 멈췄고 장 마감 판 T 행은
#          fi 층이 `postclose.db` 에서 얹는다(PR-5). 입력에서 `stg_flow_daily_kiwoom` 이 빠지고 `basis`·
#          `corp_action_pending` 은 늘 'krx'·거짓(하류 계약이라 열은 남김, `PRICE_BASIS_VOCAB` = krx 하나).
#          EG3_price_daily 저녁 지표 대신 불변식 `n_corp_action_pending_true`, EG14·EG20·S23 의 저녁 지표 삭제.
#          서버 운영 판 10개(10-15~10-29 m_)에 evening 행 0 — price_daily·price_adj_daily 산출 불변 기대. 바뀌는 것은
#          `dataset_profile` 의 `source_stage_tables`(price_daily 를 거치는 필드의 stage 폐포에서 키움 표가 빠짐)뿐이다.
# e1.34.0: `fin_std` duplicate_vintage 예외 — 같은 접수가 두 bsns_year 로 와 같은 grain 이 된 묶음은 bsns_year = 기말일
#          연도인 행이 정확히 하나면 그 행을 남기고 나머지만 격리한다(앞 해 보고서가 없어 그해 조회 응답에 다음 해
#          보고서가 실려 옴). 서버 e1.33.0 판의 duplicate_vintage 격리는 082660 2025 연간 CFS 1묶음 2행이 전부였고 진짜
#          2025 행까지 빠져 있었다(10-31) — 산출 +1행 · 격리 −1(2024 꼬리표 행은 그대로 격리). 그림자(10-31 D=10-30):
#          그 행은 계정 값이 모두 NULL 이라 fi·모델 해시는 그대로였다. 접수가 다른 grain 충돌은 그대로 둘 다 격리.
# e1.35.0: S27 `fin_prelim` 새 표(N-64 PR ②-1) — 잠정실적 공정공시 판본(stage `stg_doc_prelim` ⋈ `stg_disclosure`).
#          행을 버리지 않고 `prelim_status` 로 가른다. 메인 엑셀 Earnings 'P' 칸 원천(fi `fi_fin_prelim`), 점수 밖.
#          다른 표 산출 불변.
# e1.36.0: `fin_std` 판본 선택 그룹에 보고서 기간 축(N-74) — 그룹 = (corp_code, bsns_year, reprt_code, fs_div) +
#          `disclosure_version.period_label`. 결산 주기가 6개월 · 3개월인 법인(리츠 22사)과 결산기를 바꾼 법인은 한 해에 같은
#          종류의 정기보고서를 두 번 이상 내 요청 키가 겹친다 — 옛 식은 최신 접수 하나만 골라 뒤 보고서가 들어온 날 앞
#          보고서 행이 사라졌다(11-13~11-19 조용한 손실 `fin_std` 행 삭제 미설명). 산출: 겹친 그룹의 앞 기간 행이 더해진다
#          (원장 `stg_fin` 에 줄이 남은 2026년분). 다른 법인의 행 · 값은 불변 기대(서버 그림자로 확인). grain 은 그대로다.
# e1.37.0: `corp_event` 가 stage 사건 표 다섯(`stg_event_fric` · `pifric` · `cr` · `tsstk_aq` · `cvbd_is`)의 재수집 판본을 접수
#          (rcept_no, corp_code)마다 가장 이른 판본 하나로 접는다(N-75). 회사명이 바뀐 뒤 다시 받은 결정공시는 내용이 같고
#          `corp_name_current` · `observed_date` 만 다른 행으로 쌓인다 — 옛 식은 격리 행이 판본 수만큼 불고 `n_src_rows` 가
#          판본까지 셌다. 산출: 통과 사건의 값은 그대로이고 `n_src_rows` 와 격리 행 수만 준다(하류 `adj_factor` 는 통과 사건만 읽는다).
# e1.38.0: `fin_std` 원본 오류 두 가지(N-85). ① 계정 ID 가 맞아도 줄 이름이 상대 계정(매출 ↔ 영업이익)의 이름이면 받지
#          않는다 — 다음 tier 가 고른다. ② 순이익 · 기본EPS 둘 다와 부호가 반대인 지배순이익은 비지배 순이익 줄로
#          `순이익 = 지배 + 비지배` 가 맞을 때만 남기고 비운다. 4분기 파생은 연간을 비웠거나 3분기 보고서의 9개월 누계가
#          같은 식에서 걸리면 비운다. 행 · 열 · 공개일은 그대로다. 산출 변경은 예상 변경 선언
#          (`docs/equity_diff/expect_e1_38_fin_std.json`) 안이어야 한다. EG3 기록형 지표를 더했다(EQUITY_GATES §17).
# e1.39.0: `short_daily` 키움 공매도 결측 사유에 증거 `later_row`(N-95) — 매일 받기는 수집 로그(샤드)를 남기지 않아
#          2026-08-21 부터 공매도가 없던 날이 `not_collected` 였다. 뒤 날짜 줄을 실은 응답이 그날을 덮었으면 `src_omitted`.
#          산출: `fill_kind_short_kiwoom` 만 바뀐다(값 열 · 행 수 불변). 뒤 날짜 줄이 들어오면 지난 날짜 셀이 바뀔 수 있다.
# e1.40.0: 폐지 종목의 공매도 · 대차 빈칸을 KIS 로 채우는 뷰 `v_short_merged`(N-105). 표 `short_daily` 는 그대로고
#          세 필드의 이름 · 근거 문구가 바뀌어 `dataset_profile` 만 다시 지어진다.
# e1.41.0: S28 `macro_series` 새 표(N-101) — 매크로 stage 6표의 값에 공개일을 정해 준다. 연구 stage 와 다른 루트로 짓고
#          `equity_order.txt` 밖이다. 다른 표 산출 불변. e1.38.0 ~ e1.40.0 은 먼저 열린 PR(#761 · #768 · #769) 몫이다.
# e1.42.0: 받아 둔 값 열기 2(N-104) - `dataset_profile` 에 필드 선언 48개를 더한다(지수 퍼뜨림 셋 · 조정 고가 · 저가 ·
#          유니버스 0/1 · 상장 경과일 · 수급 8주체 · 대주 잔고 · 최대주주 한 명 기준 · 비적정 감사의견 · WISE 매트릭스
#          일곱 계정 × 네 비교 시점). 공시 지연은 부호 규약을 정해 확인 필요 표시를 풀고 원본 행 필터를 걸며, 대량보유 ·
#          임원 지분과 컨센서스 영업이익 · 순이익은 근거 문구만 바뀐다. 표 값은 그대로다. 카탈로그 매크로 셋
#          (`v_audit_annual` · `v_market_index` · `v_consensus_profit`)과 기존 매크로 셋의 새 칸은 표가 아니라 선언 밖이다.
#          e1.38.0 ~ e1.41.0 은 함께 열린 다른 PR 몫이다.
# e1.43.0: `universe_daily` 관리종목 신호가 지정 우려 · 예고 · 사유 해소 안내를 세지 않는다(N-113). 코스피 2026-09-01 전
#          파생 창이 '지정사유 추가' 안내 6종목만 남아 `admin_state` · `signal_admin` · `no_trade_reason` · `status` 가
#          바뀌고(11-27 사본 34,754행) 2015-03 의 `adv20_rank_pct` 8,573행이 따라 바뀐다.
#          `dataset_profile` 은 `universe.admin_state` 근거 문구가 바뀐다. (e1.38 ~ e1.42 는 열린 다른 PR 몫)
# e1.44.0: `consensus_matrix` 비교 시점(1w · 1m · 3m) 묶음의 매출이 0 이면 매출 · 영업이익 · 순이익 0 을 빈 값으로 낸다(N-114).
#          매출 칸이 없는 회사는 영업이익 · 순이익이 함께 0 일 때만. 행 수는 그대로다. `dataset_profile` 은 근거 문구가 바뀐다.
#          (e1.38 ~ e1.43 은 열린 다른 PR 몫)
# e1.45.0: `consensus_daily` 가 필드 셋을 더 선언한다(N-119) - FY1 대상 결산기 · FY2 추정치 · FY2 대상 결산기(field_map 스코프).
#          1월에 FY1 이 한 해 뒤로 넘어가도 워크벤치가 같은 결산기의 추정치끼리 변화율을 내는 재료다. 표 산출은 그대로이고
#          `dataset_profile` 행만 셋 는다. (e1.38 ~ e1.44 는 먼저 열린 PR 들의 판이다.)
# e1.48.0: 유니버스 세 갈래(N-121). ① `security.sec_type` 의 spac 을 가장 최근 행으로 정하고 `universe_daily.sec_type`
#          은 그날 listing 행으로 정한다 - 스팩 합병 뒤 사업회사 130종목이 합병 다음 날부터 common(12-24 사본 253,894행).
#          ② 거래가 있는 지정일은 `halt_state` 가 아니다(예고 정지 공시, 4,244행). ③ 정리매매 신호에 '정리매매(절차)
#          재개' 를 더하고 보통주 신호를 같은 회사 우선주에 얹는다(`liquidation_window` 170행). 입력에 `corp_ticker` 가
#          든다. 따라서 `status` · `no_trade_reason` · `adv20_rank_pct`(모집단이 커진다)가 바뀐다. 하류 격자(flow · short
#          · credit)는 `status ∈ {listed, suspended}` ∧ `sec_type <> 'etf'` 라 행이 그대로다. (e1.44 ~ e1.47 은 열린 다른 PR 몫)

# 판본마다 산출이 **직접** 바뀐 표(연구 DB S1-a, 규약은 `stage.model.RULES_CHANGED`) — 판본을 올리면 한 줄을 더한다.
# 그 표를 입력으로 읽는 하류 표는 적지 않는다(읽는 쪽이 `RULES[t].inputs` 를 따라 닫는다). 선언 시작은 e1.31.0 이다 —
# 그 앞 판본에서 넘어오는 대조는 None(전부 바뀜)이라 e1.31.0 의 집합은 기록으로만 남는다.
# e1.31.0: 운영 직전 판 e1.29.0 대비 — `corp_event`(자사주 class-row, #589·#590 `sql/corp_event.sql`) · S26 새 표 3개
#          (e1.30.0) · `dataset_profile`(분모 row_filter #592 · S26·사모 필드 선언 · E05 근거 문구) ·
#          `factor_readiness`(`rules_s20` E05 문구 #588·#590 · main 판본 번호 문구)
RULES_CHANGED: dict[str, frozenset[str]] = {
    "e1.31.0": frozenset({"corp_event", "consensus_matrix", "consensus_annual", "fin_ratio_wise",
                          "dataset_profile", "factor_readiness"}),
    # 연구 DB S1 묶음 — S1-b fin_std(정정 승계 값 판정) · S1-c 도 fin_std(값 품질 격리·원본 접수일 지연) ·
    # S1-d 도 fin_std(4분기 9개월 누계 식·게이트·새 열 둘). 카탈로그 `v_fin_latest` 는 표가 아니라 선언 밖이다.
    # S1-e corp_event(결정일 전 폐지 우선주가 있으면 자사주 기타주식분을 class_ambiguous 로).
    "e1.32.0": frozenset({"fin_std", "corp_event"}),
    # PR-10 — price_daily 저녁 분기를 걷었지만 운영 아침 판에는 그 행이 없었다(price_daily 산출 불변 기대).
    # 입력에서 stg_flow_daily_kiwoom 이 빠져 dataset_profile 의 source_stage_tables 만 바뀐다.
    "e1.33.0": frozenset({"dataset_profile"}),
    # 같은 접수가 두 bsns_year 로 온 grain 은 기말일 연도 행을 남긴다(fin_std 산출 +1 · 격리 −1).
    "e1.34.0": frozenset({"fin_std"}),
    # S27 새 표 — 다른 표는 그대로다
    "e1.35.0": frozenset({"fin_prelim"}),
    # 판본 선택 그룹에 보고서 기간 축 — 겹친 그룹의 앞 기간 행이 더해진다(N-74)
    "e1.36.0": frozenset({"fin_std"}),
    # 사건 표 재수집 판본 접기 — `n_src_rows` 와 격리 행 수만 준다(N-75)
    "e1.37.0": frozenset({"corp_event"}),
    # 계정 ID 와 줄 이름이 엇갈린 줄 · 믿을 수 없는 지배순이익(N-85) — 카탈로그 `v_fin_latest` 의 변경은 선언 밖이다
    "e1.38.0": frozenset({"fin_std"}),
    # 키움 공매도 결측 사유 — 뒤 날짜 줄이 증거인 셀이 not_collected → src_omitted(N-95)
    "e1.39.0": frozenset({"short_daily"}),
    # 공매도 · 대차 세 필드의 이름 · 근거 문구 — 값은 뷰 `v_short_merged` 가 바꾼다(N-105)
    "e1.40.0": frozenset({"dataset_profile"}),
    # S28 새 표 — 다른 표는 그대로다(N-101)
    "e1.41.0": frozenset({"macro_series"}),
    # 필드 선언 · 근거 문구만 - 표 값은 그대로다(N-104)
    "e1.42.0": frozenset({"dataset_profile"}),
    # 관리종목 신호에서 우려 · 예고 · 해소 안내를 뺀다(N-113)
    "e1.43.0": frozenset({"universe_daily", "dataset_profile"}),
    # 비교 시점 "그때 추정 없음" 0 을 빈 값으로(N-114)
    "e1.44.0": frozenset({"consensus_matrix", "dataset_profile"}),
    # 컨센서스 필드 셋 선언 - dataset_profile 행만 는다(N-119)
    "e1.45.0": frozenset({"dataset_profile"}),
    # 스팩 합병 사업회사 · 예고 정지 · 정리매매 재개와 우선주(N-121)
    "e1.48.0": frozenset({"security", "universe_daily"}),
}


def changed_between(prev: str, cur: str) -> frozenset[str] | None:
    """equity 판본 (prev, cur] 이 산출을 직접 바꾼 표. None = 선언이 없어 전부 바뀐 것으로 본다."""
    return stage_model.declared_changes(RULES_CHANGED, prev, cur)


# ── 빌드 판(basis) — 저녁 잠정판 / 아침 확정판 (플랜 v2 §4 B.1·B.2) ────────────
# 어휘·접두어·빌드 id 규약은 **stage 가 정본**이다(`stage.model.BASIS_PREFIX`) — 두 층이 같은
# `_pinned` 규약으로 서로의 MANIFEST 를 읽으므로 접두어 대응표가 갈리면 판이 조용히 어긋난다.
# 여기서는 equity 쪽 이름만 붙여 재수출한다.
BUILD_BASES: tuple[str, ...] = tuple(sorted(stage_model.BASIS_PREFIX))
BUILD_BASIS_DEFAULT = stage_model.BASIS_MANUAL     # `--basis` 없이 지은 판 (build_id 접두 `b_`)
# `price_daily.basis` 행 어휘 — 그 **행의 값이 어느 원천에서 왔는가** (결정 V2-2). 빌드 판
# (위 BUILD_BASES)과 이름이 겹치지만 축이 다르다. e1.33.0 에 저녁 잠정 행('evening')을 걷어 KRX 하나다.
PRICE_BASIS_KRX = "krx"
PRICE_BASIS_VOCAB: tuple[str, ...] = (PRICE_BASIS_KRX,)


def record_basis(record: manifest.BuildRecord) -> str:
    """커밋된 빌드의 판. 필드가 없던 옛 기록은 build_id 접두어로 읽는다(stage 와 같은 규칙)."""
    return record.basis or stage_model.basis_of_build_id(record.build_id)


# DESIGN §1 — stage 4종 + equity 신설 convention
BASIS_VOCAB: tuple[str, ...] = ("measured", "derived", "convention", "default", "unknown")
# DESIGN §3 — 격자 테이블의 fill_kind STRUCT(kind, evidence)
FILL_KINDS: tuple[str, ...] = ("measured", "src_omitted", "empty_response", "not_collected")
FILL_EVIDENCE: tuple[str, ...] = ("shard_done", "later_row", "unit_ok", "shard_empty", "unit_empty",
                                  "none")
# DESIGN §2 — 물리 파티션 축
PARTITION_CLASSES: tuple[str, ...] = ("date_axis", "receipt_axis", "whole")

AVAILABLE_NONE = "none"                 # 차원 테이블 — available_date 를 부여하지 않는다

# ── S19 `dataset_profile` 선언 어휘 (DESIGN §4-7 · FIELD_MAP §1) ──────────────────
# 엔진 `strategy_workbench.domain.equity.FieldValueType` 의 값을 그대로 쓴다 — 어댑터가
# `DatasetFieldProfile.value_type` 으로 그대로 올린다.
VALUE_TYPES: tuple[str, ...] = ("price", "amount", "ratio", "count", "category")
# 엔진 `CellKind` 값. FIELD_MAP §1 결측 어휘 대응표의 우변이다.
CELL_KINDS: tuple[str, ...] = (
    "observed", "source_omitted_zero", "missing", "not_collected", "coverage_gap")
# 관측 빈도 — 어댑터 `DatasetFieldProfile.frequency`
FIELD_FREQUENCIES: tuple[str, ...] = ("session", "monthly", "report", "event", "static")
# 커버율을 재는 축.
#   grid_session  = universe_daily (ticker, date) 격자 셀 분모 — 세션 빈도 필드(가격·유니버스)
#   grid_security = 격자의 **종목** 분모 — 월·이벤트 빈도 필드(컨센서스·의견)는 일별 격자로 나누면
#                   구조적으로 낮게 나온다. FIELD_MAP §3 의 "커버 종목 804 / 810" 이 이 축이다
#   table_rows    = 소유 테이블 행수 분모 — 법인·접수 축(`fin_std`·4B)은 종목 격자가 없다.
#                   `row_filter` 가 있으면 그 행만 분모에 든다(#592). 축별 분모의 정본은
#                   `rules_s19` docstring 「커버 축」이다
#   static_label  = 차원표 현재값 라벨(캘린더 창)
COVERAGE_AXES: tuple[str, ...] = ("grid_session", "grid_security", "table_rows", "static_label")
GRID_AXES: tuple[str, ...] = ("grid_session", "grid_security")
# field_id 가 FIELD_MAP §2 의 42 어휘인가, equity 내부 스코프인가 (`price.adj_close` 부류).
FIELD_SCOPES: tuple[str, ...] = ("field_map", "internal")


@dataclass(frozen=True)
class FieldProfile:
    """소비자에게 나가는 필드 하나의 선언 (S19 `dataset_profile` 한 행의 선언 부분).

    **문서가 아니라 이 선언이 정본이다** — `rules_s19` 가 `RULES` 를 훑어 모으고, 랙·PIT·cell
    kind 는 여기서만 온다. `source_stage_tables`·`available_date_basis` 는 소유 `EquityTable` 에서
    기계적으로 유도하고(중복 선언 금지), `coverage_*` 는 실측이라 여기에 없다.
    """

    field_id: str
    columns: tuple[str, ...]          # 소유 테이블(또는 `view_name`)의 컬럼. 둘 이상이면 전부 필요
    label: str
    unit: str                         # 'KRW' · '주' · '%' · '배' · '억원' · '' (무단위·범주)
    value_type: str                   # VALUE_TYPES
    frequency: str                    # FIELD_FREQUENCIES
    recommended_lag_sessions: int | None   # **세션** 정본. None = 랙 미확정(소비 금지)
    recommended_lag_days: int | None       # 병기(FIELD_MAP §1). 어댑터는 세션을 쓴다
    point_in_time: bool
    requires_confirmation: bool
    """소비 전에 **사람이 골라야 할 미결 조건**이 남아 있는가 (엔진
    `DataLoadStatus.CONFIRMATION_REQUIRED` 축). 규율: 다른 프로파일 컬럼으로 이미 표현되는 제약은
    여기에 넣지 않는다 — 짧은 이력은 `coverage_from` 이, 결측 다발은 `estimated_coverage_pct` 가,
    시점 없음은 `point_in_time` 이 말한다. 남는 것은 **단위 미측정 · 산출 규칙 미확정 · 축 선택
    (`src`·합성) · 값의 기준 미공표** 뿐이고, S20 이 이 참값을
    `blocked(partial_support)` 로 옮긴다."""
    disclosure_basis: str              # 언제 공개되는가 (사람 문장)
    evidence: str                      # 어디서 온 값인가 · 판정 근거 (사람 문장)
    coverage_axis: str                 # COVERAGE_AXES
    scope: str = "field_map"           # FIELD_SCOPES
    row_filter: str | None = None      # 값 행을 고르는 SQL 술어 (`consensus_daily` metric 축)
    # 행 축(table_rows·static_label)에서는 분모도 이 행으로 좁힌다. 격자 축은 분자만 고른다(#592)
    view_name: str | None = None       # 뷰로 노출되는 필드(`price.adj_close` → v_adj_price_fwd)
    coverage_table: str | None = None  # 커버 측정 테이블. None = 소유 테이블
    coverage_columns: tuple[str, ...] = ()   # 비면 `columns`
    axis_columns: tuple[str, str] | None = None   # 격자 축 (ticker 컬럼, 날짜 컬럼)

    def __post_init__(self) -> None:
        if not self.field_id or "." not in self.field_id:
            raise ValueError(f"field_id must be '<domain>.<name>': got={self.field_id!r}")
        if not self.columns:
            raise ValueError(f"FieldProfile.columns is empty: field_id={self.field_id}")
        for name, value, vocab in (("value_type", self.value_type, VALUE_TYPES),
                                   ("frequency", self.frequency, FIELD_FREQUENCIES),
                                   ("coverage_axis", self.coverage_axis, COVERAGE_AXES),
                                   ("scope", self.scope, FIELD_SCOPES)):
            if value not in vocab:
                raise ValueError(f"{name} outside vocabulary: field_id={self.field_id} "
                                 f"got={value!r} allowed={list(vocab)}")
        for name, lag in (("recommended_lag_sessions", self.recommended_lag_sessions),
                          ("recommended_lag_days", self.recommended_lag_days)):
            if lag is not None and lag < 0:
                raise ValueError(f"{name} must be >= 0: field_id={self.field_id} got={lag}")
        if (self.recommended_lag_sessions is None) != (self.recommended_lag_days is None):
            raise ValueError(f"두 랙 축은 함께 미확정이거나 함께 확정: field_id={self.field_id} "
                             f"sessions={self.recommended_lag_sessions} "
                             f"days={self.recommended_lag_days}")
        if not self.disclosure_basis.strip() or not self.evidence.strip():
            raise ValueError(f"disclosure_basis·evidence 는 비울 수 없다: field_id={self.field_id}")
        if self.coverage_axis in GRID_AXES and self.axis_columns is None:
            raise ValueError(f"{self.coverage_axis} 축은 axis_columns 가 필요하다: "
                             f"field_id={self.field_id}")

    @property
    def measured_table(self) -> str | None:
        """커버율을 재는 테이블. None 이면 소유 `EquityTable.name` 을 쓴다."""
        return self.coverage_table

    @property
    def measured_columns(self) -> tuple[str, ...]:
        return self.coverage_columns or self.columns

    @property
    def column_scope(self) -> str:
        """산출 컬럼 표기 — 둘 이상이면 `,` 로 잇는다(`est_min,est_max`)."""
        return ",".join(self.columns)


@dataclass(frozen=True)
class EquityTable:
    """테이블 1개의 선언. 이 객체가 곧 게이트의 입력이다(stage `TableRule` 의 역할 계승)."""

    name: str
    grain: tuple[str, ...]                      # PK — EG3-P01 유일성 축
    columns: dict[str, str]                     # 산출 컬럼명 → duckdb 타입. 선언 순서 = SELECT 순서
    inputs: tuple[str, ...]                     # 입력 실명 — stage(`stg_*`) 또는 앞선 equity 테이블
    partition_class: str                        # PARTITION_CLASSES
    partition_key_expr: str | None              # `year` 를 만드는 식. whole 이면 None
    available_rule: str                         # EG2 축 설명. AVAILABLE_NONE = 차원 테이블
    eg1_lhs_sql: str                            # EG1 좌변 — 산출(`out_ok`) 위 단일 값
    eg1_rhs_sql: str                            # EG1 우변 — stage 입력 뷰 위 단일 값
    sql_path: Path                              # sql/<table>.sql
    build_by_year: bool = False                 # 연도 파티션 단위 루프 (T7 이후)
    input_columns: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """stage 테이블 → 선언 컬럼. 비어 있으면 전 컬럼 투영. EG0-P02 의 대조축이다."""
    available_basis: tuple[str, ...] = ()       # 이 테이블이 쓰는 basis. 비면 BASIS_VOCAB 전체
    content_date_column: str | None = None      # EG2-P02 `available_date >= 내용일` 축
    cell_key: tuple[str, ...] = ()
    """격자 표의 셀 축 — grain 에서 NULL 이 설계인 원천 열을 뺀 것(셀마다 행 하나). 판 대조(`daily.silent_loss`)가
    이 축으로 조인해 수집 전 셀(원천 NULL)의 채움을 행 삭제 + 추가가 아니라 값 칸의 NULL→값으로 본다. 비면 grain."""
    reject_reasons: tuple[str, ...] = ()        # `_reject/` 로 나갈 사유 어휘 (EG3 폐쇄)
    waiting_reasons: tuple[str, ...] = ()
    """`reject_reasons` 가운데 다음 수집에서 저절로 풀리는 사유 — 결함이 아니라 EG7 비율에서 빼고 `n_waiting` 으로 센다."""
    consts: tuple[str, ...] = ()                # baseline 에서 `_const` 로 주입할 metric 키
    extra_gates: tuple[ExtraGate, ...] = ()     # 테이블 특화 술어 (EG6·EG8·EG9·EG10~)
    declaration_table: bool = False
    """행수 등식이 정의되지 않는 선언표(`universe_policy`·`dataset_profile`) — EG1 은
    `skip(declaration_table)` (GATES §0-2·§2). 등식 SQL 은 비워 둔다."""
    field_profiles: tuple[FieldProfile, ...] = ()
    """이 테이블이 소비자에게 내는 필드 선언 (S19 `dataset_profile` 의 원천, DESIGN §4-7).
    비어 있으면 축·파생 전용 테이블이다(`security_span`·`trading_calendar`·`universe_policy`…)."""
    declarations: DeclareHook | None = None
    """`.sql` 실행 직전에 파이썬 선언을 TEMP TABLE 로 올리는 훅(S19·S20 선언 레지스트리 · S12 표시 단위).
    `_const` 와 같은 통로다 — 파이썬 선언을 `.sql` 이 조인으로만 보고, `__main__ gate` 재판정도
    같은 훅을 돌려 빌드와 같은 테이블 위에서 판정한다."""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("EquityTable.name is empty")
        if not self.columns:
            raise ValueError(f"EquityTable.columns is empty: table={self.name}")
        missing = [g for g in self.grain if g not in self.columns]
        if missing:
            raise ValueError(f"grain column not declared in columns: table={self.name} "
                             f"missing={missing} columns={sorted(self.columns)}")
        outside = [c for c in self.cell_key if c not in self.grain]
        if outside:
            raise ValueError(f"cell_key outside grain: table={self.name} "
                             f"got={outside} grain={list(self.grain)}")
        if self.partition_class not in PARTITION_CLASSES:
            raise ValueError(f"unknown partition_class: table={self.name} "
                             f"got={self.partition_class!r} allowed={list(PARTITION_CLASSES)}")
        whole = self.partition_class == "whole"
        if whole and self.partition_key_expr is not None:
            raise ValueError(f"whole 파티션은 partition_key_expr 를 갖지 않는다: table={self.name} "
                             f"got={self.partition_key_expr!r}")
        if not whole and self.partition_key_expr is None:
            raise ValueError(f"partition_key_expr is required: table={self.name} "
                             f"partition_class={self.partition_class}")
        bad_basis = [b for b in self.available_basis if b not in BASIS_VOCAB]
        if bad_basis:
            raise ValueError(f"available_basis outside vocabulary: table={self.name} "
                             f"got={bad_basis} allowed={list(BASIS_VOCAB)}")
        if self.content_date_column is not None and self.content_date_column not in self.columns:
            raise ValueError(f"content_date_column not declared: table={self.name} "
                             f"got={self.content_date_column!r} columns={sorted(self.columns)}")
        unknown_waiting = [r for r in self.waiting_reasons if r not in self.reject_reasons]
        if unknown_waiting:
            raise ValueError(f"waiting_reasons outside reject_reasons: table={self.name} "
                             f"got={unknown_waiting} allowed={list(self.reject_reasons)}")
        if self.name in self.inputs:
            raise ValueError(f"table cannot read itself as an input: table={self.name} "
                             f"inputs={list(self.inputs)}")
        unknown_inputs = [t for t in self.input_columns if t not in self.inputs]
        if unknown_inputs:
            raise ValueError(f"input_columns declares a table that is not an input: "
                             f"table={self.name} got={unknown_inputs} inputs={list(self.inputs)}")
        seen: set[str] = set()
        for fp in self.field_profiles:
            if fp.field_id in seen:
                raise ValueError(f"duplicate field_id in one table: table={self.name} "
                                 f"field_id={fp.field_id}")
            seen.add(fp.field_id)
            # 뷰 필드(`view_name`)는 이 테이블의 컬럼이 아니다 — 측정 컬럼만 대조한다.
            check = fp.measured_columns if fp.view_name else fp.columns + fp.measured_columns
            if fp.measured_table is None:
                absent = [c for c in check if c not in self.columns]
                if absent:
                    raise ValueError(f"field_profile column not declared: table={self.name} "
                                     f"field_id={fp.field_id} missing={absent}")

    @property
    def is_fact(self) -> bool:
        """팩트 테이블(EG2 대상)인가. 차원 테이블은 available_rule 이 AVAILABLE_NONE."""
        return self.available_rule != AVAILABLE_NONE

    @property
    def basis_vocab(self) -> tuple[str, ...]:
        return self.available_basis or BASIS_VOCAB

    def declared_columns(self, stage_table: str) -> tuple[str, ...]:
        """그 stage 입력에서 읽겠다고 선언한 컬럼. 선언이 없으면 빈 튜플(= 전 컬럼)."""
        return self.input_columns.get(stage_table, ())


# 레지스트리 — rules_<단계>.py 가 register() 로 채운다 (stage `rules.py:_MODULES` 패턴 계승).
RULES: dict[str, EquityTable] = {}


def register(table: EquityTable) -> EquityTable:
    """RULES 에 등록하고 그대로 돌려준다. 같은 이름 재등록은 오타 신호이므로 거절한다."""
    prior = RULES.get(table.name)
    if prior is not None and prior is not table:
        raise ValueError(f"duplicate equity table registration: table={table.name} "
                         f"already={prior.sql_path} new={table.sql_path}")
    RULES[table.name] = table
    return table
