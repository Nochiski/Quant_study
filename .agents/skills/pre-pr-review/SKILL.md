---
name: pre-pr-review
description: Use when PR 을 올리기 직전 로컬에서 최종 diff 를 리뷰할 때 — pr 스킬이 `gh pr create` 전에 부른다. "PR 올리기 전 리뷰", "올리기 전에 점검", "pre-pr-review", "SoT · 책임 분리 · 잠재 버그 · 영향 범위 봐줘" 요청에도 쓴다.
metadata:
  source: michelo.studio 의 pre-pr-review. 이 저장소에 맞게 관점을 이 저장소의 리뷰 관례(Opus 리뷰어 3개 병렬 — SoT / 책임 분리 · 경계 / 잠재 버그)로 다시 나누고 영향 범위를 책임 분리 · 경계 관점에 넣었으며, 유저 스토리 하네스 확인과 이 저장소의 생성물 · 계약 경계(OpenAPI · SDK, 원장 파일 계약, 엔진, run worker)로 바꿨다
---

# pre-pr-review — PR 직전 로컬 리뷰

## Overview

CI 의 자동 코드 리뷰는 두지 않는다. 대신 PR 을 만들기 직전에 **최종 diff** 를 로컬에서 세 관점으로 리뷰하고, [리뷰 라운드](references/review-rounds.md) 통과 조건을 채웠을 때만 PR 을 연다. 리뷰 전 확인 · 판정의 공통 정책은 `docs/contributing/review-policy.md` 가 정본이다.

| 관점 | 묻는 것 | review-code |
|---|---|---|
| P1. SoT | 같은 사실의 정본이 하나인가, 이번 변경이 기존 정본을 재사용하는가, 파생 상태 · 캐시의 갱신 주인이 하나인가 | R2(1 · 2 · 3 · 5) |
| P2. 책임 분리 · 경계 | 의존 방향 · facade · `DEPENDS_ON` · FSD 를 지키는가, 판단 · 상태가 맞는 층에 있는가, 바뀐 이름 · 계약 · 경로 · 설정을 쓰는 코드 · 문서 · 테스트 · CI · 유저 스토리가 모두 따라왔는가(영향 범위) | R1 · R2(4) · R6 |
| P3. 잠재 버그 | 정상 · 오류 · 취소 · 경계 입력에서 이번 변경이 틀린 결과 · 예외 · 누수 · 경합 · look-ahead · 조용한 값 대체를 만드는가 | R3 · R4 |

판정 기준(신규 · 기존 구분, 인과 · 재현, 심각도, 보고 금지 목록)은 review-code와 같다. 이 스킬은 PR 직전에 돌 범위와 P2 영향 범위 절차를 정한다. 같은 체크리스트를 여기 다시 적지 않는다.

리뷰어 수 · 🔴 검증 · 수정 뒤 검사와 재리뷰 · 통과 조건 · 기록은 리뷰 라운드가 정한다. 아래 Step 1 ~ 3 은 각 리뷰어가 보는 내용이다.

## Step 0: 비교 범위

1. PR 의 base 를 정한다 — 열린 PR 이 없으면 `main`, 스택 PR 이면 직전 PR 브랜치(리뷰 정책 「PR base 와 머지 조건」). `git fetch origin <base>` 뒤 `<base-ref>` = `origin/<base>`. 다른 세션의 fetch 로 `origin/main` 이 움직일 수 있으니 리뷰 시작 때 base 끝 SHA 를 적어 둔다.
2. 커밋하지 않은 변경이 있으면 먼저 알린다 — PR 에 실릴 것은 커밋뿐이다. 리뷰 범위는 `git diff <base-ref>...HEAD`(three-dot)다.
3. 리뷰어를 돌리기 전에 no-comments를 같은 범위에 돌리고, 받아들인 수정을 커밋한다 — 남길 주석 · 적용 범위 · TODO 의 저장소 규칙은 `docs/development/code-style.md` 「주석」 절, ignore 사유는 같은 문서의 「lint 룰 무시 시 reason 코멘트 의무」다. 코드 변경이 없는 PR(문서 · 스킬만)은 건너뛴다.
4. 의도와 제외 범위를 PR 본문 초안 · 연결 이슈 · spec · 기획(`docs/planning/**`) · 결정 장부(`database/docs/DECISIONS.md`) · 커밋 메시지 · 사용자 지시에서 파악한다(리뷰 정책 「리뷰 전에」). 의도된 제한을 결함으로 보고하지 않는다.
5. 루트 `AGENTS.md` 읽기 규칙대로 바뀐 파일마다 그 폴더부터 루트까지의 `AGENTS.md`(모듈 레슨 포함)와 앱 `AGENTS.md` 상세 개발 규칙 표 중 해당 문서를 읽는다. UI 변경이면 ui-ux-pro-max도 쓰고 `frontend/docs/development/ui-quality.md` 를 기준으로 본다. 사용자 동작이 바뀌면 `docs/contributing/user-story-harness.md` 를 읽는다. 리뷰어에게 넘길 것(이번 변경에 닿는 문서 경로 · 이미 돌린 검사 결과)은 리뷰 라운드 1단계를 따른다.

```bash
git diff <base-ref>...HEAD --stat
git diff <base-ref>...HEAD --name-status   # 삭제(D) · 이름 변경(R) 을 따로 본다 — P2 영향 범위의 출발점
git log <base-ref>..HEAD --oneline
```

## Step 1: P1 SoT

review-code R2(SoT 와 책임 분리)의 1 · 2 · 3 · 5 를 그대로 적용한다. 특히:

- 바뀐 개념의 이름 · 이전 이름 · 키 · 경로 · 계산식으로 **기존 정본을 먼저 찾는다** — 변경 파일 밖, 프론트 · 백엔드 양쪽, 원장 규약(`database/docs/EQUITY_*.md` · `database/src/equity`), 생성물의 원본(`backend/openapi.json` 을 만드는 `http_api` 계약 모듈), `GLOSSARY.md` 까지. 정본을 못 찾았으면 미확정이라고 적는다.
- 같은 규칙 · 상수 · 스키마의 사본을 새로 만들었는지(프론트가 공식 · validation · status transition 을 복제, mock · duckdb 어댑터가 서로 다른 값), 정본을 우회하는 경로가 생겼는지, 파생 상태 · 캐시의 갱신 주인과 캐시 키 구성이 맞는지 본다(`docs/development/strategy-workbench-sot.md`).

## Step 2: P2 책임 분리 · 경계

review-code R1(의존 방향) · R2 의 4(경계별 책임) · R6(유저 스토리 하네스)를 적용한다. 그리고 이번 변경이 **건드리지 않은 곳**이 깨지는지 찾는다(영향 범위). diff 의 `+` 줄 밖이 대상이다.

1. **바뀐 표면 목록을 만든다** — `--name-status` 와 diff 에서:
   - 지우거나 이름을 바꾼 파일 · 노드 · facade 파일 · 함수 · 클래스 · 상수 · 설정 키 · CLI 인자 · 환경 변수(`STRATEGY_WORKBENCH_*` · `QL_*`)
   - 시그니처 · 반환 · 예외가 바뀐 공개 함수 · port, `DEPENDS_ON`, HTTP 경로 · 요청 · 응답 · 오류 코드(`*.error.<code>` 로 번역되는 코드 포함), SSE 이벤트, 저장 포맷(SQLite DDL · artifact · 전략 문서 판 · revision), 원장 표 · 열 · 판본 규약 · 필드 대응
   - 워크플로 · lockfile(`uv.lock` · `package-lock.json`) · 공용 스크립트 · `tools/quant_study_dev` 검사기
2. **표면마다 사용처를 저장소 전체에서 찾는다** — 이전 이름으로도 찾는다.
   ```bash
   git grep -n "<이전 이름>" -- . ':!**/node_modules/**' ':!frontend/src/shared/api/generated/**'
   git grep -n "<경로 · 키>" -- backend frontend database docs tools .github .agents
   ```
   코드 · 테스트 · e2e(`frontend/e2e/**` 의 test id · 문구 · API path) · 문서(README · AGENTS · `docs/development/` · `database/docs/` 현재 문서) · 워크플로 · 스킬을 모두 본다. 진행 중인 작업의 spec(로컬 `.local/specs/` 는 `git grep` 에 잡히지 않으니 따로 찾는다)은 따라 고치고, 지난 기록(`docs/planning/**` 의 닫힌 계획 · `docs/superpowers/**` · `database/docs/archive/` · 결정 장부의 지난 항목)은 고치지 않는다 — 영향 목록에서 뺀다.
3. **경계를 넘는 계약은 반대편까지 본다.**
   - 백엔드 API · 스키마 · 오류 코드 → `frontend/` 에서 `npm run api:generate` 로 다시 만든 `openapi.json` · 생성 SDK 가 같은 PR 에 들었는지, 그 프론트 typecheck · 관련 테스트(오류 코드 전수를 대조하는 `*-error-contract.test.ts` 류) 결과로 프론트 소비처 · MSW 핸들러 · e2e 스펙(`frontend/docs/development/testing.md`)을 본다. 재생성과 typecheck 는 메인이 돌려 넘긴다(리뷰 라운드 「검사는 메인이 돌린다」) — 리뷰어가 생성기를 돌리지 않는다.
   - 전략 문서 모델 · runtime schema → backend 가 다시 만든 공유 fixture(`backend/tests/fixtures/strategy_documents/`)와 프론트의 `readBackendFixture` 소비처, 문서 판 업그레이드(`UPGRADE_STEPS`) · 은퇴 판 revision(`backend/tests/frozen_revision_rows.py`).
   - SQLite DDL · 저장 포맷 → 그 어댑터의 마이그레이션 · 기존 DB 호환 · 그 표를 읽는 다른 어댑터 · 테스트.
   - equity 포트 · 필드 계약 → 두 구현(`equity_mock` · `equity_duckdb`)과 대조 테스트(`backend/tests/contract/`), 원장 쪽 필드 대응(`database/docs/EQUITY_FIELD_MAP.md`, `database/scripts/check_field_map.py`).
   - 원장 표 · 판본 규약 → 그 표를 읽는 뒤 단계(`factor_inputs` · `model` · `deliver`)와 backend 의 원장 읽기 어댑터(`equity_duckdb` · `ledger_prices` · `scope_signal`), 규칙 판본(`RULES_CHANGED`) · 게이트(`database/docs/EQUITY_GATES.md`).
   - 엔진 · Rust 확장 → 두 엔진 어댑터, run worker 프로토콜 · 코드 지문(`adapters/outbound/run_worker_process`)과 Windows run worker 테스트.
   - 노드 · facade · `DEPENDS_ON` 목록 → 아키텍처 게이트(`backend/tests/architecture/`)와 package-boundary 의 선언 목록.
   - 사용자 동작 → 관련 스토리 파일 · 태그 e2e · traceability 표(user-stories README 「검사 도구」의 `--write` 로 다시 쓴 결과).
   - 워크플로 · action → 그 job 이 도는 범위가 바뀌는지, 같은 명령을 들고 있는 앱 `AGENTS.md` 「검증 명령과 기준」 · 「검증 명령과 e2e」 절 · 문서.
4. **영향받은 곳을 검증한다** — 사용처의 테스트를 직접 돌리고, 돌리지 못한 것(실데이터 `real-equity` · 서버 그림자 · 원격 CI · Windows 전용 단계)은 「미검증」으로 적는다. 리뷰어로 돌 때는 결함 재현에 필요한 테스트만 돌리고, 나머지 사용처 테스트는 「돌려 볼 테스트」로 메인에게 넘긴다(메인이 돌린다 — 리뷰 라운드 「검사는 메인이 돌린다」).

## Step 3: P3 잠재 버그

review-code R3(잠재 버그) · R4(레이스 컨디션)를 적용한다. 바뀐 함수마다 정상 · 오류 · 취소 · 경계(빈 값 · 0 · None · 결측 · 최대 · 달력 밖 날짜) 입력을 따라가고, 실행 가능한 가장 좁은 테스트 · 최소 재현으로 확인한다. 실행하지 못한 것은 미확인으로 남긴다.

## Step 4: 판정과 보고

- 결과는 대화로 보고한다. 관점마다 결과를 적는다 — 0건이면 「P3 잠재 버그: 이슈 없음」.
- 심각도 · 형식은 review-code Step 4 와 같다(🔴 머지 전 수정 필수 · 🟡 수정 권장 · 🔵 제안, 🔴 는 issue 의 결함 보고 형식).
- P2 영향 범위는 「바뀐 표면 → 찾은 사용처 → 따라왔나 · 검증」 표로 남긴다.

| 바뀐 표면 | 사용처(검색어) | 따라왔나 | 검증 |
|---|---|---|---|
| | | 예 / 아니오(결함) / 의도된 제외 | 실행 결과 · 정적 근거 · 미검증 |

- 🔴 는 리뷰 라운드 2단계 검증에서 확정된 것만 센다. 리뷰어 출력의 🔴 표식 수를 결함 수로 쓰지 않는다.
- **리뷰 라운드 통과 조건을 채우기 전에는 PR 을 열지 않는다.** 고친 뒤에는 이 스킬을 처음부터 다시 돌지 않는다 — 1단계의 확정 🔴 는 리뷰 라운드 3단계(수정 확인)를 거쳐 4단계 최종 리뷰로 가고, 최종 리뷰 뒤의 확정 🔴 는 3단계만 받는다(설계 · 계약이 바뀌면 최종 리뷰를 다시 연다). 🟡 · 🔵 는 사용자에게 알리고 PR 본문 「테스트 계획」에 남긴다.
- PR 본문 「테스트 계획」에 「PR 직전 로컬 리뷰(pre-pr-review): P1 · P2 · P3 결과 요약」과 리뷰 라운드 기록 한 줄을 넣는다. 검사 결과를 적는 기준은 리뷰 라운드 「검사는 메인이 돌린다」다.

## Common Mistakes

- 변경 파일만 읽고 끝냄 → P2 영향 범위의 핵심(지운 · 바꾼 이름의 남은 사용처)을 놓친다. 이전 이름으로 저장소 전체를 찾는다.
- 백엔드 계약만 고치고 `npm run api:generate` 를 돌리지 않음 → 프론트가 옛 타입으로 typecheck 를 통과하고 CI 의 생성물 diff 단계에서 깨진다. `openapi.json` · SDK 를 둘 다 바꾼 PR 은 main 을 merge 한 뒤 다시 생성한다(`frontend/AGENTS.md`).
- 사용자 동작을 바꾸고 스토리 · 태그 e2e 를 그대로 둠 → 하네스 위반(🔴). traceability 표는 손으로 고치지 않고 검사기로 다시 쓴다.
- 커밋하지 않은 작업 트리를 리뷰하고 PR 을 엶 → 리뷰한 것과 PR 에 실린 것이 다르다.
- 고칠 때마다 새 리뷰어 한 명에게 전체 diff 를 처음부터 맡김 → 라운드마다 기다림이 쌓이고, 덜 고친 항목 · 수정이 만든 회귀를 전체 리뷰에서 다시 찾느라 끝나지 않는다. 지적은 리뷰 라운드 1단계에서 병렬로 모으고 수정은 3단계에서 수정 diff 로 확인한다.
- CI 가 돈다고 e2e · 실데이터 · 서버 확인을 대신했다고 적음 → 실행하지 않은 검증은 미검증으로 적는다(루트 `AGENTS.md` 「계약과 검증」).
