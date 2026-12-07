# stage WISE 조각 빌드 — 새로 받은 수집일만 짓고 지난 날짜는 앞 판에서 잇는다 (stage 2.12.0)

> 결정은 [`DECISIONS.md`](../DECISIONS.md) N-77(12-07 사용자 '계획서 써')에 있다. 이 문서는 작업과 진행만 적는다.
> 상태: **초안 — 설계 결정 Q1~Q5 사용자 승인 대기.** 구현 미착수. 측정 전문은 저장소 밖 로컬 `~/quant-data/research/2026-12-07-stage-timing/`.

## 요약
- **문제**: 아침 확정 빌드의 stage 가 주마다 약 2.6분씩 길어진다. 표 빌드 합이 54.7분(10-14~16 평균) → 70.1분(12-02~04 평균)이고, 늘어난 15.3분은 전부 WISE blob 표 8개 몫이다(7.4 → 25.0분, 나머지 표 합은 -2.2분). 확정판이 09:46~10:10 에 나와 10:30 워치독까지 20~34분 남았고, 이 속도면 1월 중순~말 토요일 빌드부터 넘는다(추정).
- **원인**: 원장 `ws_raw` 는 수집일마다 받은 원문을 전부 쌓고(D-Q4), stage 는 매일 아침 그 표들을 처음부터 다시 짓는다. 소요가 원장 크기에 비례한다 — 원장 WISE 파일 1.38GB(10-13) → 4.81GB(12-04) 3.5배, 같은 기간 네 표 소요 2.5~4.8배. 배포 묶음 7 의 연속 판 접기(N-36)는 파싱을 줄였을 뿐 원장 전체 읽기가 남아, 접는 표도 1.9 → 5.7분으로 되돌아왔다.
- **처방**: WISE blob 표 8개를 **수집일(`fetched_date`) 하나 = 조각 하나**로 나눠 짓는다. 원장이 그대로인 지난 날짜의 조각은 앞 판 파일을 하드링크로 잇고, 새로 받았거나 원장이 바뀐 날짜만 파싱 · 변환한다. 판(`v=<build_id>`) · MANIFEST · 게이트 · 소비자 읽기 경로는 그대로다.
- **같은 결과인 이유**: 8표 모두 자연키에 `fetched_date` 가 있어 수집일이 다른 행끼리는 접기 · 중복 판정이 섞이지 않는다. 접는 두 표(stg_fin_wise · _q)만 '바로 앞 blob 의 sha256' 하나를 넘겨받는데, 이것은 본문 없이 원장 키만 훑어 정한다. 산출 행은 전체 빌드와 같아야 하고 `content_hash` 동일을 배포 관문으로 삼는다.
- **효과(추정, W-4 에서 실측)**: WISE 8표 25.0분 → 약 2~4분, stage 약 72 → 50분, 평일 확정판 09:54 → 09:32 안팎. 날마다 늘던 몫은 약 97% 사라진다 — 남는 것은 표 전체 파켓을 읽는 게이트 · 해시(8표 합 약 1분, 1년 뒤 약 5분).
- **실패하면**: 조각 빌드가 어떤 이유로든 못 서면 사유 한 줄을 남기고 지금의 전체 빌드로 간다(P1). 끄기 파일 `<stage-root>/SLICE_OFF`.
- **안 하는 것**: stage 병렬 빌드(예비안 — 이 계획이 1월 중순을 넘길 때만) · 컨센서스 표 접기(행은 줄지만 원장 전체 읽기가 남아 기울기가 그대로 — N-36 전례) · stg_fin · 신용 표(추세가 아니라 요일 톱니, 원인 미확정).

## 진행률

| ID | 무엇 | 계획 | 구현 | 검토 | 배포 | 실전 확인 | 다음 관측 |
|---|---|---|---|---|---|---|---|
| W-0 | 측정(서버 읽기만): 표별 소요 추세 · 시간 분해 · 하루 타임라인 | 완료(12-07) | — | — | — | — | 식은 캐시에서 원장 훑기 시간(W-4 ④) |
| W-1 | 원장 훑기 `stage/slices.py`: 수집일별 지문 · 접기 판정 · 재사용 계획 | 초안 | 대기 | 대기 | — | — | — |
| W-2 | 조각 짓기 · 합치기 `stage/build.py`: 조각 산출 · 하드링크 · 합산 계수 · 표 단위 게이트 | 초안 | 대기 | 대기 | — | — | — |
| W-3 | CLI 연결 · 끄기 파일 · 판본 2.12.0 · 문서 | 초안 | 대기 | 대기 | — | — | — |
| W-4 | 서버 재연(임시 폴더, 운영 불변): 전체 빌드와 해시 동일 · 하류 동일 · 소요 · 거절 연습 | 초안 | 대기 | — | — | — | — |
| W-5 | 배포 · 수동 첫 판 · 첫 아침 관측 | 초안 | — | — | 대기 | 대기 | 배포 뒤 5거래일 stage 소요 |
| W-6 | 주간 표본 검증(지난 조각 몇 개를 다시 지어 대조) | 초안 | 대기 | 대기 | 대기 | 대기 | — |
| 구조 검토 | 단계 끝 전체 검토 1회 | — | — | 대기 | — | — | — |

## 사실 근거

### 측정(12-07, 서버 로그 · 원장 읽기만)

| 표 | 10-14~16 평균(분) | 12-02~04 평균(분) | 증가 |
|---|---|---|---|
| stg_consensus_monthly | 2.13 | 8.28 | +6.15 |
| stg_fin_wise_q(접는 표) | 1.57 | 6.74 | +5.17 |
| stg_fin_wise(접는 표) | 1.91 | 5.73 | +3.81 |
| stg_consensus_matrix | 1.05 | 2.54 | +1.49 |
| 작은 4표(analyst_broker · analyst_summary · consensus_annual · consensus_quarterly) | 0.77 | 1.74 | +0.97 |
| **WISE blob 8표 합** | **7.4** | **25.0** | **+17.6** |
| 나머지 표 합 | 47.3 | 45.1 | -2.2 |

- 방법: 아침 빌드 로그의 표 시작 시각 차(10-01 ~ 12-04 전 날짜). stg_consensus_monthly 는 하루 약 20.8만 행씩 늘어 12-05 판 14,548,783행.
- 시간 분해(표본 회사 60곳에 1곳, 전체 환산): stg_consensus_monthly 는 원장 읽기 0.9 + 파싱 1.2 + 직렬화 1.8 = 3.9분이고 나머지 약 4분이 DuckDB 변환 · 정렬 · 파켓 · 게이트다. 네 표 모두 파이썬 쪽과 DuckDB 쪽이 대략 반반이라 **파싱 결과만 캐시하면 절반만 줄어든다** — 산출 조각을 재사용해야 한다.
- 하루치만 읽고 파싱하면 표당 1~11초, 본문 없이 키 · sha256 · 수집 시각만 읽으면 표당 약 1초(캐시가 데워진 상태 — 식은 상태는 W-4 ④).
- 접는 표 stg_fin_wise 는 10-14 → 12-04 행 +68% 인데 소요 +214% — 소요는 산출 행이 아니라 원장 크기를 따른다.
- stg_fin · stg_credit_daily 는 화요일 빌드가 가장 짧은 요일 톱니(17~21분 대 22~27분)이고 10월부터 같다. 입력은 하루 +241행뿐이라 환경 요인으로 본다. 이 계획의 대상이 아니다.

### 코드(main 74405e10)
- 원장: `ws_raw` PK (cmp_cd, ep, pkey, fetched_date), 열 순서 body → sha256 → bytes → fetched_at. 색인은 PK 자동 색인 하나.
- 표 선언: `src/stage/rules_wise.py:25-56`(monthly) · `:67-85` `_blob_table` — 8표 모두 `partition_expr = substr(fetched_date, 1, 4)` · `write_mode = append_only` · 자연키에 `fetched_date`. 접기 · 아침 재사용은 stg_fin_wise · _q 두 표(`fold=True`).
- 빌드: `src/stage/build.py:682-855` `build_table` — 원장 전체 → `src_all` → `_stage_sql` → 파켓 → 게이트 → `v=<build_id>` 이동 → `manifest.commit`. blob 길은 `:460-496` `_load_blob_source`(회사별 `:556-616` 또는 한 번에).
- 판정 창: `build.py:300-302` · `:275-277` — `row_number() OVER (PARTITION BY <자연키>, payload_hash, reject_reason …)` 과 같은 날 접기 창이 모두 자연키로 나뉜다.
- 파서: `src/stage/parsers.py:132` · `:250` · `:318` · `:515` · `:573` — 병합 좌표가 전부 (cmp_cd, fetched_date, …)라 수집일을 넘는 병합이 없다. 재무 두 파서(`:355-405`)는 blob 하나가 행 묶음 하나다.
- 접기: `src/stage/fold.py:42-58` `fold_consecutive` — 단위 (cmp_cd, ep, pkey) 안에서 바로 앞 blob 과 sha256 이 같으면 버린다. `:115-129` `input_fingerprint` 는 본문 없이 PK 순서로 키 · sha256 · fetched_at 만 읽는다.
- 내용 해시: `build.py:321-327` — `count(*)` 와 `bit_xor(hash(행))`. 행 순서 · 파일 나눔과 무관하고 조각별 값을 XOR 로 합칠 수 있다.
- 앞선 재사용 장치: `src/stage/reuse.py`(묶음 7-3) — 저녁 판을 하드링크한 `m_` 판 재커밋, 거절하면 일반 빌드, 끄기 파일 `REUSE_OFF`. 연구 DB 저녁 빌드가 컷오버로 멈춘 뒤로는 재사용할 저녁 판이 없어 매일 거절된다.
- 소비자: equity · fi · compat 는 `v=<build_id>/year=*/*.parquet` 글롭으로 읽는다(`src/equity/__main__.py:105-106` 등). 맥 동기화의 이름 규칙은 `src/ledger_sync/layout.py:37` `^[A-Za-z0-9_][A-Za-z0-9._=%-]*$`.
- 장부: N-21 ① 은 10:00 → 10:30 워치독 이동을 '임시 조치 — 근본은 증분 토론'으로 적었다. §2 '증분 금지'는 10-14 까지의 한시 규칙이었고 이유는 정정 · 분기 차감이 있는 재무 표였다.

## 설계

### 1. 조각
- 조각 하나 = 원장 `fetched_date` **원문 값** 하나에 속한 blob 전부(그 표의 `eps`). 날짜 꼴이 아닌 값도 값 그대로 조각 열쇠다 — 같은 원문 값은 늘 같은 조각에 들어가 자연키 창이 조각을 넘지 않는다.
- 산출 파일: `v=<build_id>/year=<YYYY>/s_<fetched_date>.parquet`, 격리 행은 `v=<build_id>/_reject/s_<fetched_date>.parquet`. 산출 행이 0 인 조각은 파일을 만들지 않는다.
- 조각 기록: `v=<build_id>/_slices.json` — 머리(rules_version · stage 코드 해시 · 연도) + 조각마다 열쇠 · 원장 지문 · 파일 · 행 수 · 행 해시(XOR) · 계수(n_src · n_dedup · n_dedup_same_day · n_reject · n_len_mismatch) · 파싱 지표 · 실제로 지은 build_id.

### 2. 원장 훑기(본문 없이 한 번)
- `SELECT cmp_cd, ep, pkey, fetched_date, sha256, fetched_at … ORDER BY PK`(`fold.input_fingerprint` 와 같은 질의) 한 번으로 셋을 낸다.
  1. 조각별 지문 = 그 날짜 행의 (cmp_cd, ep, pkey, sha256, fetched_at, 남김 여부)를 PK 순서로 넣은 sha256.
  2. 접는 표의 남김 여부 = 단위 안에서 바로 앞 행과 sha256 이 다르거나 단위의 첫 행(`fold.fold_consecutive` 와 같은 규칙). 지난 날짜에 blob 이 끼어들어 뒤 날짜의 판정이 바뀌면 그 뒤 조각의 지문이 바뀐다.
  3. 표 전체 지문(묶음 7-3 `input_fingerprint` 와 같은 값) · 조각별 원장 blob 수 · 접힌 수 · 단위별 마지막 날짜(`n_keys_stale`).

### 3. 재사용 판정 — 조각마다, 전부 참일 때만
1. 표가 조각 대상(`TableRule.sliced`)이고 끄기 파일 `<stage-root>/SLICE_OFF` 가 없다.
2. MANIFEST 현재 판에 `_slices.json` 이 있고 머리의 rules_version · stage 코드 해시 · 연도가 지금과 같다.
3. 그 조각의 원장 지문이 기록과 같다.
4. 기록된 파일이 앞 판 폴더에 있다.
- 2 가 깨지면 전 조각을 새로 짓는다(조각 빌드는 유지). 3 · 4 가 깨진 조각만 새로 짓는다. 원장에서 사라진 날짜의 조각은 잇지 않는다.

### 4. 조각 짓기
- 새로 지을 조각의 blob 만 회사별 PK 색인 질의로 읽는다(지금의 회사별 읽기에 `AND fetched_date IN (…)` — 전 조각이면 조건 없이). 회사 안에서 수집일별로 묶어 파서를 부르고, 접는 표는 2 의 남김 여부로 거른 뒤 `fold.sha_mismatch` 를 센다.
- 조각마다 지금과 같은 `_stage_sql` → `ORDER BY 자연키` 파켓 한 파일. 계수와 길이 불일치 수(G0 과 같은 식)를 조각 기록에 적는다.

### 5. 합치기 · 게이트(판정은 지금과 같은 한 곳)
- 새 `v=<build_id>` 폴더에 재사용 조각은 하드링크, 새 조각은 이동.
- 표 단위 계수 = 조각 계수의 합. 파싱 지표 = 조각 지표의 합(정수는 더하고 ep 별 dict 는 키별로 더한다) + 훑기에서 온 `n_folded` · `n_keys_stale`. `n_ledger_blobs` 는 지금처럼 sqlite 에서 따로 센다(G8 등식이 항진명제가 되지 않게).
- 게이트는 `gates.run_all` 을 **그대로** 한 번 돈다 — `stage_view` · `reject_view` 는 합친 폴더 전체, 계수는 합. G0 의 길이 검사만 조각에서 잰 합을 받는다(잰 식은 한 함수).
- `content_hash` 는 합친 폴더에서 지금 함수로 다시 계산하고, 조각 행 해시의 XOR 합성값과 같아야 커밋한다(하드링크 조각의 독립 확인 — 묶음 7-3 ⑦ 과 같은 자리).
- `_meta.json` · MANIFEST 레코드(연도별 partitions · gates · max_*_date · input_fingerprint)는 지금 모양 그대로다.

### 6. 실패 · 끄기 · 되돌리기
- 조각 빌드 중 예외 · 거절은 `slice_declined reason=…` 한 줄 뒤 일반 `build_table`(P1). tmp 는 버리고 MANIFEST 는 건드리지 않는다.
- 끄기: `<stage-root>/SLICE_OFF` 파일 — 다음 빌드부터 전체 빌드(코드 · 크론 변경 없음). 전체 빌드 판은 연도마다 파일 하나인 옛 배치다.
- 코드 되돌리기: 옛 코드는 `_slices.json` 을 읽지 않고, 조각 판의 파일은 `year=*/*.parquet` 글롭에 그대로 걸린다. MANIFEST 는 필드를 더하지 않는다.

### 7. 운영에서 달라지는 것
- **전 조각 재빌드는 전체 빌드보다 느리다**(조각마다 변환 · 파일 쓰기가 따로 — W-4 ④ 에서 잰다). 일어나는 때: 첫 배포 · stage 코드가 바뀐 배포 · 해가 바뀐 첫 빌드. 셋 다 낮 배포 창에서 손으로 한 번 지어 두면 다음 아침은 재사용한다(W-5 절차).
- 디스크: 판 3개(keep 3)가 지난 조각 파일을 하드링크로 함께 쓴다 — 표 크기의 3배가 아니라 약 1배. 아침마다 다시 쓰던 양도 하루치로 준다.
- 건전성: C1(새 `m_` 판) · C3(행 수 비감소) · C4(계수 동결이면 해시 동결) · C6 은 판 레코드만 읽어 그대로다. 2.12.0 은 산출 행을 바꾸지 않으므로 C4 판본 예외 선언이 필요 없다 — 판본을 넘는 첫 판의 해시가 앞 판과 같아야 한다.

## 결정할 것(권고안)

| # | 물음 | 권고 | 다른 안 |
|---|---|---|---|
| Q1 | 조각 단위 | **수집일 하루** — 재사용 판정이 지문 하나로 끝나고(달력 논리 없음) 하루 비용이 일정 | 달 단위 — 파일 수는 적지만 월말로 갈수록 느려지는 톱니(최대 지금의 1/3) |
| Q2 | 코드가 바뀌면 재사용을 깨는 축 | **stage 패키지 해시**(`src/stage/*.py` 내용) — stage 와 무관한 배포(deliver · 모델)는 재사용을 안 깬다 | 배포 rev(묶음 7-3 과 같음) — 모든 배포 다음 날 전 조각 재빌드 |
| Q3 | 정기 검증 | **주 1회 표본**: 표마다 지난 조각 7개를 임시 폴더에 다시 지어 행 해시 대조, 다르면 crit + `SLICE_OFF` | 주 1회 전체 재빌드(소요가 계속 늘어남) · 없음 |
| Q4 | 대상 표 | **WISE blob 8표 전부** — 같은 골격(`_blob_table`)이라 코드가 하나 | 큰 4표만(작은 4표는 합 1.7분) |
| Q5 | 해가 바뀌면 전 조각 재빌드(G7 연도 범위가 빌드 연도에 묶임) | **운영 절차로**: 연초 첫 거래일 낮에 손으로 한 번 짓는다. 연도 축을 조각 열쇠에서 빼는 일은 대기 목록 | 이번에 연도 축까지 고침(범위 커짐) |

## 작업

### W-1 원장 훑기 · 재사용 계획
- **파일**: 새 `src/stage/slices.py` · 새 `tests/test_stage_slices.py` · `src/stage/model.py`(`TableRule.sliced: bool = False`) · `src/stage/rules_wise.py`(`_blob_table` 과 monthly 에 `sliced=True`).
- **내놓는 것**:
  - `OFF_FILE = "SLICE_OFF"` · `RECORD_FILE = "_slices.json"`
  - `LedgerSlice(key: str, fingerprint: str, n_ledger_blobs: int, kept: frozenset[tuple[str, str, str]] | None, n_folded: dict[str, int])` — `kept` 는 접는 표만(남길 (cmp_cd, ep, pkey)), 아니면 None.
  - `LedgerScan(slices: dict[str, LedgerSlice], table_fingerprint: str, last_date: dict[fold.Unit, str])`
  - `scan_ledger(lite: sqlite3.Connection, bs: BlobSource) -> LedgerScan`
  - `SliceRecord`(설계 1 의 조각 기록 한 줄) · `SliceHeader(rules_version: str, code_hash: str, year_utc: int)`
  - `load_record(build_dir: Path) -> tuple[SliceHeader, dict[str, SliceRecord]] | None` · `write_record(build_dir: Path, header: SliceHeader, records: Sequence[SliceRecord]) -> None`
  - `stage_code_hash() -> str`
  - `plan(scan: LedgerScan, prev: tuple[SliceHeader, dict[str, SliceRecord]] | None, header: SliceHeader, prev_dir: Path | None) -> SlicePlan` — `SlicePlan(reuse: list[SliceRecord], rebuild: list[str], reasons: dict[str, str])`
- **테스트**(실물 sqlite 스냅샷 — `tests/test_stage_fold.py` 의 `_r` · `_body` · `snap_of`):
  - `test_훑기의_남김_판정은_fold_consecutive_와_같다`(A→A→B→A, 수집 공백, 단위 첫 행)
  - `test_표_지문은_input_fingerprint_와_같은_값이다`
  - `test_같은_날_다시_받으면_그_날짜_지문만_바뀐다`(sha256 변경 · fetched_at 만 변경 두 경우)
  - `test_앞_날짜에_blob_이_끼어들어_접기가_바뀌면_뒤_날짜_지문이_바뀐다`
  - `test_머리가_다르면_전_조각을_새로_짓는다`(rules_version · 코드 해시 · 연도 각각)
  - `test_기록된_파일이_없으면_그_조각만_새로_짓는다`

### W-2 조각 짓기 · 합치기
- **파일**: `src/stage/build.py` · `src/stage/gates.py` · `tests/test_stage_slices.py`.
- **쓰는 것**: W-1 의 `scan_ledger` · `plan` · `SliceRecord` · `write_record`.
- **내놓는 것**:
  - `build.build_sliced(rule, snap, stage_root, build_id=None, …, code_rev=None) -> BuildResult` — 인자 · 반환은 `build_table` 과 같다. `BuildResult` 에 `n_slices_reused: int = 0` · `n_slices_built: int = 0`.
  - `build.SliceDeclined(reason: str)` — 호출자가 일반 빌드로 가는 신호.
  - `gates.len_mismatch(con, rule, view) -> int` — G0 의 길이 검사 식을 떼어 낸 것. `GateContext.len_mismatch: int | None = None` 이 있으면 `g0_declaration` 이 그 값을 쓴다.
  - 파싱 지표 더하기는 `build.py:597-613` 의 식을 `build._sum_metrics(acc, new, where)` 로 떼어 두 길이 같이 쓴다.
- **테스트**:
  - `test_조각_빌드의_content_hash_와_게이트_계수는_전체_빌드와_같다`(stg_fin_wise · stg_fin_wise_q · stg_consensus_monthly · stg_consensus_matrix, 수집일 3개 원장 — 옛 코드에는 `build_sliced` 가 없어 FAIL)
  - `test_둘째_날은_새_수집일만_파싱하고_지난_파일은_같은_inode_다`(파서 호출 기록 + `st_ino`)
  - `test_지난_날짜_원장이_바뀌면_그_조각만_다시_짓고_결과는_전체_빌드와_같다`
  - `test_접는_표는_앞_날짜_blob_이_끼어들어도_전체_빌드와_같다`
  - `test_격리_행이_있는_조각은_reject_파일로_합쳐지고_G7_비율은_표_전체로_잰다`
  - `test_산출_행이_0_인_조각은_파일_없이_계수만_남는다`(빈 응답 · 전부 접힘)
  - `test_합친_해시가_조각_XOR_과_다르면_커밋하지_않는다`(하드링크 파일을 바꿔치기)
  - `test_조각_판은_건전성_C1_C3_C4_C6_을_통과한다`
  - `test_앞_판이_지워져도_조각_판은_읽힌다`(keep 3 GC 뒤)

### W-3 CLI · 끄기 · 판본 · 문서
- **파일**: `src/stage/__main__.py` · `src/stage/model.py`(RULES_VERSION 2.12.0 + 판 메모) · `docs/STAGE_DESIGN.md`(§1 예외에 조각 빌드) · `README.md` 운영 절(끄기 파일 · 수동 첫 판) · `tests/test_stage_slices.py`.
- **동작**: 아침 재사용(7-3) 시도 → 조각 빌드 → 일반 빌드 순서. 결과 줄은 `… hash=<…> slices=<재사용>/<새로> <초>s` — 끝 토큰은 그대로라 `scripts/run_stage_all.sh` 해석이 안 바뀐다.
- **테스트**:
  - `test_조건이_깨지면_사유_한_줄_뒤_일반_빌드`(SLICE_OFF · `_slices.json` 손상 · 조각 빌드 중 예외 — 산출은 전체 빌드와 같다)
  - `test_결과_줄의_끝_토큰은_초이고_run_stage_all_요약이_그대로_읽힌다`
  - `test_조각_대상이_아닌_표는_build_sliced_를_타지_않는다`

### W-4 서버 재연(임시 폴더 · 운영 불변 — 그때 승인)
같은 스냅샷 · 코드 사본으로, 운영 폴더와 MANIFEST 를 건드리지 않고 확인한다. 전부 통과해야 W-5 로 간다.
1. 전체 빌드(지금 코드) 대 조각 빌드(전 조각 새로): 8표 `content_hash` · 행 수 · G1 · G8 계수 동일.
2. 이틀 연속 스냅샷: 첫날 조각 판 위에 둘째 날 조각 빌드 → 둘째 날 전체 빌드와 해시 동일, 새로 지은 조각 = 새 수집일뿐.
3. 하류 동일: 조각 stage 로 지은 equity(WISE 를 읽는 표) · fi 8표 · 모델 점수가 운영 판과 해시 동일 — 행 순서에 기대는 소비자가 없음을 확인.
4. 소요 실측: 표별 원장 훑기(식은 캐시 포함) · 하루 조각 · 표 전체 게이트 · 해시, 그리고 전 조각 재빌드 시간.
5. 거절 연습: SLICE_OFF · 코드 해시 변경 · 지난 날짜 원장 한 행 변경 → 각각 기대한 범위만 다시 짓는지.
6. 같은 입력 2회 → 같은 해시(결정론).

### W-5 배포 · 첫 관측
- 평일 10:30~15:10, 체인 · 락 비었는지 확인, 되돌릴 rev 기록, `deploy.sh --apply --allow-branch ledger-ops`, 해시 대조.
- 배포 직후 같은 창에서 8표를 손으로 한 번 짓는다(빌드 락 아래, 전 조각 — 첫 판). 판본을 넘는 이 판의 `content_hash` 가 그날 아침 판과 같아야 한다(C4).
- 다음 날 아침: 8표 결과 줄 `slices=<N>/1`, stage 소요, C1~C6, 두 판 대조. 5거래일 소요를 진행률 표에 적는다.
- stage 코드를 바꾸는 뒤 배포와 연초 첫 거래일에는 같은 수동 첫 판을 한다 — README 운영 절에 적는다.

### W-6 주간 표본 검증(Q3 권고안일 때)
- **파일**: `src/stage/slices.py`(`verify_sample(rule, snap, stage_root, n: int, seed: int) -> list[str]` — 다른 조각 열쇠 목록) · `scripts/stage_slice_verify.sh`(notify 는 `notify.sh` 로만) · 테스트 `test_표본_검증은_바뀐_조각을_찾고_SLICE_OFF_를_만든다`.
- 크론 한 줄(일요일, 체인 밖)은 서버 변경이라 그때 승인을 받는다.

## 검토 초점
구현 뒤 검토가 먼저 볼 것 — 테스트는 위 작업 칸에 이미 넣었다.
1. 같은 날 다시 받기(`INSERT OR REPLACE`) · 지난 날짜 백필 → 지문이 바뀌어 그 조각(과 접기가 바뀐 뒤 조각)만 다시 짓는가.
2. 산출이 0행인 조각 · 격리 행만 있는 조각 · 날짜 꼴이 아닌 `fetched_date` 값.
3. 합치는 도중 죽었을 때 — tmp 만 남고 MANIFEST · 앞 판이 그대로인가(하드링크는 앞 판 파일을 고치지 않는다).
4. 판정이 한 곳인가 — 게이트 임계 비교가 조각 쪽에 새로 생기지 않았는가(조각은 재기만 하고 판정은 `gates.run_all`).
5. 해가 바뀌는 빌드 · stage 코드가 바뀐 배포 뒤 첫 빌드가 전 조각 재빌드로 가고 결과가 같은가.

## 하루 타임라인 — 지금과 배포 뒤
평일 중앙값(11-23 ~ 12-04 실행분, KRX 장애가 난 12-03 제외). 고정 시각은 외부 자료 공개 시각에만 쓰고 나머지는 앞 단계 끝을 이어 받는다(P9).

| 시각(KST) | 단계 | 지금 | 배포 뒤(추정) |
|---|---|---|---|
| 06:00 | 원장 수집 체인: 휴장 달력 · 키움 종목 목록 → WISE 수집 6.8분(동시에 키움 수집 13.7분 → KIS 신용 27.1분) → 키움 보강 검사 → DART 7.0분 | 06:48 끝 | 같음 |
| 08:10 | 확정 빌드 체인: KRX 전 거래일 자료 2.6분 → 키움 외국인 보유 13.9분 → 병합 · 원장 점검 | 08:27 | 같음 |
| 08:27 | 원장 스냅샷 5.7분 → 문서 프리패스 0.4분 | 08:34 | 같음 |
| 08:34 | **stage 표 69개** | 65.5분(58~72, 최근 72) | 약 44~50분 |
| 09:39 | equity 34표 11.3분 → 카탈로그 · 계약 검사 4.0분 | 15분 | 같음 |
| 09:54 | **확정판 준비**(09:46~10:00) → fi · 모델 0.7분(장 마감 판이 나간 날은 짓기만) → v3 반영 · 두 판 대조 0.3분 → 조용한 손실 검사 5.2분 | 10:00 끝 | 확정판 약 09:32, 끝 약 09:38 |
| 10:30 | 워치독: 확정판 확인 | 여유 약 36분(토요일 20분) | 여유 약 58분 |
| 15:41 | 장 마감 수집(키움 수급 · 종가, 16:00 컷오프) 14.2분 → 장 마감 stage | 15:55 | 같음 |
| 16:30 | 워치독: 장 마감 수집 | | |
| 18:05 | 저녁 DART 수집 9.9분 → 저녁 DART 판(공시 · 재무 stage) 23.6분 → fi · 모델 · 엑셀 0.8분 | **엑셀 발송 18:39**(18:32~18:45) | 같음 |
| 19:40 | 워치독: 저녁 판 | | |
| 21:05 | 키움 저녁 수집(수급 · 공매도) 14분 → 7표 재반영 | 21:19 | 같음 |
| 21:50 | 워치독: 저녁 원장 | | |

- 이 계획이 줄이는 것은 아침 stage 뿐이다. 저녁 엑셀 발송 시각(18:39)은 저녁 DART 수집과 저녁 DART 판(그중 stg_fin 약 19분)이 정하고, 저녁 체인은 WISE 표를 짓지 않는다.
- 토요일은 같은 체인이 금요일 자료로 돌고 확정판 뒤에 주말 보강 엑셀이 나간다(11-28 10:05, 12-05 10:16).
- 15:41 장 마감 수집은 그날 아침 빌드의 종목 목록을 읽는다 — 아침 체인의 실제 한계는 15:41 이고 10:30 은 알림 문턱이다.

## 범위 밖 · 남는 것
- stg_fin · stg_credit_daily 의 요일 톱니 — 표별 `time -v` 결과가 매번 덮여 지난 날과 비교할 수 없다. 측정값을 날짜별로 남기는 일부터가 별도 작업이다.
- 표 전체 파켓을 읽는 게이트(G3 · G6) · 내용 해시 — 조각 단위로 옮기면 남은 선형 항도 없어지지만 판정 자리가 갈린다. 1년 뒤 약 5분(추정)이라 지금은 두지 않는다.
- 아침 재사용(묶음 7-3) 코드 정리 — 조각 빌드가 같은 일을 하므로 지울 수 있지만 별도 PR.
- stage 병렬 빌드 — 예비안(메모리 15GB · 디스크 한 개 · stg_fin 혼자 RSS 6.8GB · 스필 55GB).
