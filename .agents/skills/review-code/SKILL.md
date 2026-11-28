---
name: review-code
description: Use when 현재 브랜치 변경분을 실제 PR base와 비교해 머지 전 코드 리뷰가 필요할 때 — review-code, "코드 리뷰 해줘", "PR 리뷰", "역참조 점검", "레이스 컨디션 검토", "머지 전 점검" 등의 요청 시.
metadata:
  source: michelo.studio 의 review-code. 이 저장소에 맞게 R1 의존 방향을 헥사고날 노드 · facade · `DEPENDS_ON`, 프론트 FSD, 원장 파이프라인으로, R3 · R4 예시를 퀀트 결함 범주(look-ahead · silent corrupt · 비결정)와 run worker · 체인 잠금으로 바꾸고, 유저 스토리 하네스 관점(R6)을 더했다
---

# review-code — PR base 대비 브랜치 코드 리뷰

## Overview

현재 브랜치의 실제 PR base 대비 diff를 6개 관점(의존 방향 · SoT와 책임 분리 · 잠재 버그 · 레이스 컨디션 · DX · 유저 스토리 하네스)으로 리뷰한다.
핵심 원칙: 현재 변경이 만든 구체적인 결함을 보고한다. 기존의 심각한 문제는 본 리뷰와 분리한 참고로, 포맷·스타일은 도구 검사로 구분한다. 리뷰 전 확인 · 분담 · 판정의 공통 정책은 `docs/contributing/review-policy.md` 가 정본이고, 이 스킬은 그 절차를 관점별 체크리스트로 푼다.

## Step 0: 컨텍스트 수집

먼저 PR의 `baseRefName`을 확인한다(스택 PR 은 직전 PR 브랜치). 없으면 `main`이다. 아래 `<base>`와 `<base-ref>`는 확인한 브랜치 및 비교 ref로 대체한다. 아직 커밋·base가 없으면 커밋 간 비교는 할 수 없다고 명시한다. 사용자가 요청한 작업 트리·문서·미추적 파일 리뷰는 해당 파일을 직접 읽어 수행한다.

```bash
git fetch origin <base>
git branch --show-current                # 현재 브랜치·비교 대상 확인
git diff <base-ref>...HEAD --stat       # merge-base 기준
git log <base-ref>..HEAD --oneline
gh pr view --json title,body 2>/dev/null # 열린 PR이 있으면 의도/스코프 파악
```

- 지정된 비교 범위의 diff가 비어 있으면 "리뷰 대상 변경 없음"을 보고하고 종료. 사용자가 미커밋 변경 리뷰를 요청했다면 commit diff만 보고 종료하지 말고 작업 트리·미추적 파일까지 요청 범위에 포함한다.
- PR body·연결 이슈·로드맵 · 기획(`docs/planning/**`)·spec(로컬 `.local/specs/`가 있으면)·결정 장부(`database/docs/DECISIONS.md`)에서 **의도된 범위와 의도적으로 안 한 것**을 먼저 파악한다(리뷰 정책 「리뷰 전에」). 열린 PR이 없으면 커밋 메시지(`git log`)와 spec 문서에서 파악한다. 의도된 제한(Phase 분할 · 인프라만 구축 등)을 결함으로 보고하지 않는다.
- 루트 `AGENTS.md` 읽기 규칙대로 바뀐 파일마다 그 폴더부터 루트까지의 `AGENTS.md`(모듈 레슨 포함)와, 앱 `AGENTS.md` 의 상세 개발 규칙 표에서 작업에 해당하는 문서(`docs/development/` · `backend/docs/development/` · `frontend/docs/development/`)를 읽는다. 바뀐 모듈의 README 도 읽는다. UI 리뷰 요청이나 UI 품질 검토가 포함되면 ui-ux-pro-max도 사용하고 `frontend/docs/development/ui-quality.md` 를 기준으로 본다. 리뷰 근거는 이 문서들에서 인용한다.

### 수용 기준과 구현 연결

영향받는 유저 스토리 · spec의 수용 기준별로 아래 연결을 만든 뒤 실제 경로를 따라 검토한다. 스토리 ID(`US-DM-01` 처럼 `docs/product/user-stories/stories/*.md`)가 있으면 사용하고, 없으면 spec · 결정 장부의 문장·섹션을 인용한다.

| 수용 기준·출처 | 기대 동작 | 구현·소비처 | 검증 근거 |
|---|---|---|---|
| 스토리 ID · spec 의 AC 또는 섹션 | 정상·오류·취소·경계 입력의 기대 결과 | 진입점 → 도메인·상태·저장 경로, 기존 소비처 | 해당 경로를 검증하는 테스트(태그 e2e 포함)·최소 재현·정적 근거와 실행 상태 |

- 문서에 적힌 기준이 실제 분기·응답·부수효과에서 충족되는지 확인한다. 테스트 파일이 존재한다는 사실만으로 해당 계약을 검증한다고 판단하지 않는다.
- 제약·범위 제외·관련 ERD의 소유권·관계와도 대조한다. spec과 다른 동작을 찾으면 의도된 변경인지 확인하고, 확인되지 않은 의도를 추측하지 않는다.
- 근거가 없는 기준·테스트는 미확인으로 표시한다. spec이 없으면 그 한계를 명시하고 확인 가능한 기존 계약으로 리뷰를 이어간다. 결함 판정에 필요한 정보만 확인하며 spec 인터뷰를 반복하거나 새 요구사항을 만들어내지 않는다.
- 이 연결을 후속 버그·SoT·책임 경계 검토와 검증 범위 선택에 사용한다. 결과에는 계약 불일치와 미검증 항목을 남긴다.

## Step 1: 실행 방식

기본은 같은 컨텍스트에서 R1~R6를 관점당 한 번씩 검토한다. 도구 이름·호스트 종류에 관계없이 같은 체크리스트를 사용한다. 분담이 허용되고(리뷰 라운드로 도는 리뷰는 사용자 · 환경이 막지 않는 한 허용된 것으로 본다) 서브에이전트 도구가 있으면 독립 관점을 나누되 환경의 동시 실행 제한을 따른다. 이 저장소의 분담 관례는 Opus 서브에이전트 리뷰어 3개 병렬(SoT / 책임 분리 · 경계 / 잠재 버그)이다 — 관점 배정은 pre-pr-review 의 P1 · P2 · P3 를 따른다. 각 담당자에게 실제 base·대상 파일·PR 의도·제외 범위·앱 규칙과 해당 관점을 전달하고(리뷰어 프롬프트에 스코프 제약과 의도적으로 넣지 않은 항목을 명시 — 리뷰 정책 「리뷰 방식」), 코드 수정 없는 리뷰로 한정하고, 포그라운드로 끝까지 돌아 완료 보고로 끝내게 한다.

특정 제품의 Workflow·Task·Skill API, `/cr`, `/workflows`를 필수로 요구하지 않는다. 도구가 없다고 관점을 생략하지 않는다.

통과해야 다음으로 가는 리뷰(PR 직전 pre-pr-review, 구현 전 grill-me spec 절차 7절의 spec 리뷰)는 리뷰어 수 · 🔴 검증 · 수정 뒤 재리뷰 · 통과 조건을 pre-pr-review 의 리뷰 라운드가 정한다. 이 스킬의 관점과 판정 기준은 그 안에서 그대로 쓴다.

## Step 2: 6개 리뷰 관점

각 관점의 산출물: `파일:라인` + 심각도 + 무엇이 왜 문제인지 + 수정 제안. **이번 변경이 새로 만들거나 악화시킨 문제를 보고한다.** 변경 위치와 영향받는 기존 코드·소비처를 함께 확인하며, diff의 `+` 라인 여부로 결함의 신규·기존을 판정하지 않는다. 삭제·설정·스키마·공용 정본 변경으로 수정하지 않은 소비처가 깨진 경우도 현재 변경의 회귀다.

리뷰 결과에는 SoT 탐색에 사용한 주요 검색어와 확인한 기존 정본·호출자 위치를 짧게 남긴다. 정본을 확정하지 못했으면 그 한계를 명시한다.

PR 본문 리뷰를 포함하면 spec 인터뷰 결과와 최종 diff의 일치, 본문이 pr 의 PR 본문 형식(절 이름 · 설계 결정 생략 기준 · 테스트 계획 네 체크 항목)을 따르는지, 구조 다이어그램 · ERD 판정과 (대상이면) 본문에 직접 렌더되는 구조 다이어그램이 실제 import · 호출 · `DEPENDS_ON` 과 맞는지, 관련 ERD가 작성 기준에 맞는지, 정본 링크·실제 검증 결과도 확인한다. 제약·의도를 재인터뷰하는 단계로 바꾸지 않는다.

### R1. 의존 방향 (레이어 역참조)

백엔드(`backend/src/strategy_workbench`)는 `backend/docs/development/package-boundary.md` 기준이다:

```
adapters/inbound  ─┐
                   ├─> application ─> domain
adapters/outbound ─┘
bootstrap ─> application + adapters      (concrete adapter 를 고르는 유일한 composition root)
```

- **노드(`<layer>/<responsibility>`) 사이 import 는 `<node>.facade.<responsibility>` 로만, `facade/__init__.py` 의 `DEPENDS_ON` 에 선언한 노드만** — 선언 안 된 cross-node import · facade 우회 deep import · 순환은 `backend/tests/architecture/test_dependency_direction.py` 가 막는다. 새 위반을 whitelist 에 넣어 통과시키는 변경은 결함이다.
- **application → application** 은 다른 유스케이스의 outgoing port 를 소비할 때만, package-boundary 에 선언된 화살표만 허용된다. 유스케이스 로직을 빌리려는 새 화살표는 위반이다. **adapter → adapter** 는 선언된 공용 책임(`sqlite_store` · `engine_portfolio`) 재사용만이다.
- **domain · application 이 pydantic · pyarrow · duckdb 를 import**, PyYAML import, 공급자 SDK(`anthropic` · `openai`)의 자기 adapter 밖 import 는 `test_forbidden_imports.py` 가 막는다. 문자열 import 는 게이트가 못 보니 리뷰로 본다.
- **실행 커널(`backtest_engine` · `rust/backtest_core`) import 는 `adapters/outbound/backtest_engine` · `adapters/outbound/engine_portfolio` 둘만** — 게이트가 없어 리뷰로 지킨다.
- **backend 는 `database/src` 를 import 하지 않는다** — 원장은 파일 계약(`<table>/MANIFEST.json` 의 `current_build`, `database/docs/EQUITY_FIELD_MAP.md`)으로만 읽는다.
- 신규/기존 판별은 diff `+` 라인이 아니라 **실제 리뷰 base 기준 그 import(심볼 단위)가 이미 존재했는가** — 파일 이동·리네임·분할은 위반이 아니다. `git show <base-ref>:<원본 경로>`로 대조한다 (이동/리네임이면 원본 경로 기준). 리뷰 base에 없던 신규 파일의 import는 전부 신규로 취급.
- 검사 방법: 변경된 `.py` 파일의 import 문 전수 확인(절대 · 상대 표기 모두) + 노드 위치 · `DEPENDS_ON` 대조.

프론트엔드는 `frontend/docs/development/fsd.md` 기준으로 `app → pages → widgets → features → entities → shared` 방향과 같은 레이어 slice 간 import 금지(`npm run lint` 의 `boundaries/dependencies`), slice 외부 import 의 `index.ts` public API 경유(린트가 막지 않아 리뷰로 본다), 모든 REST · SSE 호출의 `shared/api` 생성 SDK 게이트웨이 경유와 수기 DTO mirror 금지(`frontend/docs/development/api-state.md`)를 확인한다. 공용 API 변경은 같은 checkout의 생성 SDK(`frontend/src/shared/api/generated/`)와 소비처도 추적한다.

`database/` 는 파이프라인 방향(원장 → stage → equity → factor_inputs → model → deliver)을 따른다 — 뒤 단계가 앞 단계 산출물을 읽는다. 정본은 `database/AGENTS.md` · `database/docs/DECISIONS.md` 다.

### R2. SoT와 책임 분리

**먼저 저장소의 기존 코드에서 정본을 찾는다.** 변경 파일에서 사용한 구현이 있다는 사실만으로 정본이라고 판단하지 않는다. PR base에 이미 존재하던 구현·설정·스키마·헬퍼와 실제 읽기·쓰기 사용처를 관련 도메인 전체에서 검색한다. 프론트 · 백엔드에 걸친 계약이면 양쪽을, 백엔드 ↔ 원장 계약이면 `database/` 쪽 정본까지 확인한다. 생성물(`openapi.json` · 생성 SDK · runtime schema fixture)·캐시·런타임 데이터는 원본과 구분한다. 판정 기준은 `docs/development/strategy-workbench-sot.md`(owner 는 코드로 드러내고, 대장 문서를 두지 않는다)다.

1. **기존 정본 탐색:** 바뀐 개념의 이름·이전 이름·필드·키·경로·계산식·공개 진입점을 `rg`로 찾는다. 관련 README·AGENTS·spec·`GLOSSARY.md` 를 읽고 호출자·writer·소비처를 추적한다. owner 모듈은 docstring 이 자기가 무엇의 owner 인지 말한다. 파일이 이동·분할되었으면 원본 경로와 `<base-ref>`의 구현도 확인한다. 정본이 여러 후보로 갈리면 소유권과 갱신 경로를 확인하고, 근거가 없으면 미확정이라고 보고한다.
2. **정본 재사용과 중복:** 이번 변경이 기존 스키마·상수·경로 빌더·검증·변환 규칙을 재사용하는가. 같은 사실의 사본을 새로 만들거나 기존 정본을 우회하는가 — 특히 프론트의 팩터 · 지표 공식 · 전략 validation · 서버 status transition 복제, 어댑터의 도메인 변환 재구현, 원장 규약을 backend 가 다시 적는 자리(그 자리는 owner 를 가리켜야 한다). 생성 SDK·문서는 생성 원본과 구분하고 수동 미러·이중 갱신 의무가 생기는지 확인한다.
3. **상태와 파생값의 소유:** 서버 상태(query cache)·클라이언트 상태(draft · 선택 ID · 패널 배치)·도메인 런타임 상태의 주인이 명확한가. 서버 응답을 client store 에 한 벌 더 두거나, 파생 가능한 값(실행 plan · composite score)을 원본으로 저장하거나, 파생값 사본·리셋 규칙이 소유자 밖에 생겨 불일치할 수 있는가. 캐시 키가 입력 전부(`spec_hash` · `environment_hash` · 해소된 파라미터 · 데이터 snapshot · registry/engine version · seed)를 담는가.
4. **경계별 책임:** inbound adapter 의 wire DTO·오류 매핑, domain 의 계산·판정, application 의 유스케이스 · port, outbound adapter 의 저장·외부 I/O(도메인 정책을 새로 판단하지 않음), 프론트의 상태·표현·조립 책임이 맞는 층에 있는가. `shared`에 도메인 판단이 새거나 조회가 숨은 상태 변경을 수행하는가. 단순 pass-through 래퍼 · facade 가 정본을 찾기 어렵게 만드는지도 확인한다.
5. **변경의 일관성:** 정본을 바꾸면서 기존 소비처를 남겨 다른 값·동작을 사용하게 했는가. 이번 변경으로 제거·대체한 경로의 호출자가 남아 있는가. mock · duckdb 두 equity 어댑터처럼 같은 계약의 구현이 둘이면 둘 다 따라왔는가. 의도적인 캐시·읽기 모델·계약 경계 변환은 자동으로 중복 결함이라 단정하지 않고 갱신·무효화·변환 계약이 명확한지 확인한다.

finding에는 **기존 정본 위치와 이번 변경 위치를 함께 인용**하고, 어떤 입력·갱신에서 두 값이나 책임이 어긋나 어떤 문제가 생기는지 설명한다. 기존 정본을 찾지 않은 채 새 추상화·함수 분리부터 제안하지 않는다. 함수 길이·책임 개수·원칙명만으로 결함을 만들지 않는다. 기존 코드 탐색에서 발견한 변경 전 부채는 현재 변경이 만든 문제와 구분해 Step 4의 참고로 보고한다.

### R3. 잠재 버그

- None/빈 컨테이너 미처리, 경계값(0, 음수, off-by-one), 예외 삼킴(`except: pass`), 잘못된 조건 반전.
- 리소스 누수 (파일/소켓/프로세스/DuckDB · SQLite 연결 — try/finally·context manager 부재), mutable default argument.
- **퀀트 결함 범주** — look-ahead bias(공개일 · recommended lag · PIT available-date 무시), silent corrupt(결측을 0 · 직전 값으로 채움, 실제 0 · 결측 · 미수집 · masked 구분을 잃음, 단위 혼동 `ret_pct` ↔ 비율 · `fee_bps`), 당시 유니버스 누락(생존 편향), 비결정(seed · 정렬 순서 · 시간대), 데이터 손실(판본 선택 · 묶음 키 누락으로 행이 사라짐), 홀드아웃 구간 오염(`docs/development/holdout-window.md`), 설정한 adapter 실패 시 mock 으로 조용한 fallback.
- 성공 · 실패를 위치형 튜플로 돌려 사유를 잃음 — Result 값 타입(`docs/development/python.md`).
- 오류 메시지에 진단 컨텍스트(입력값·식별자·기간·기대vs실제) 누락, 사용자 대면 문장을 backend 가 한글로 완성하지 않거나 `code` 없이 보냄 — `docs/development/error-messages.md`.
- 프로덕션 코드 `assert` 사용 (금지 — 명시적 예외로).

프론트엔드에서는 서버 응답 복제·파생 상태 중복, stale closure, React 밖 콜백이 읽는 상태의 commit 시점 동기화(`frontend/docs/development/react-effects.md`), 요청 실패·취소 후 상태, 오류 코드 번역 누락(서버 원문 노출), 문구 키 불일치도 확인한다. Python 전용 규칙을 TS/TSX에 그대로 적용하지 않는다.

### R4. 레이스 컨디션 / 동시성

- 공유 상태(module-level 변수, 싱글턴 캐시)에 lock 없는 동시 접근, lock 획득 순서 불일치(데드락).
- async 함수 · SSE 핸들러 내 블로킹 호출(time.sleep, 동기 HTTP, 무거운 동기 IO · DuckDB 질의) — 이벤트 루프 정지.
- check-then-act(TOCTOU): 존재 확인 후 사용 사이에 상태가 바뀔 수 있는 패턴(단일 running claim · 요청 UUID 멱등성 · 파일 존재 확인 후 쓰기).
- thread/process 경계를 넘는 객체 공유 — run worker 프로세스(IPC 프로토콜 · 예비 worker · 취소와 완료의 선형화, `adapters/outbound/run_worker_process`), `run_thread` 데몬 스레드, Windows · Linux 의 프로세스 그룹 · 파이프 차이.
- shutdown/cleanup 경로의 순서 의존성(lock 잡은 채 join 대기, 부모 사망 뒤 남은 staging 디렉터리).
- `database/` 체인: 원장 · 빌드 잠금, 앞 작업의 끝을 감지해 잇는 순서, 자정을 넘는 크론 · 워치독의 날짜 판정.

프론트엔드에서는 비동기 응답 순서 역전·unmount 후 갱신, effect 구독 해제, 중복 이벤트·요청도 확인한다.

### R5. DX / 0-컨텍스트 가독성

다른 개발자가 **이 코드만 보고** 맥락을 파악할 수 있는가:

- 함수/변수 이름이 실제 동작과 일치하는가(POLA · 명령-조회 분리). 숨은 전제(특정 호출 순서, 특정 상태 선행)가 코드에 드러나는가.
- 매직 넘버/리터럴에 근거가 없는가 (상수화 + 단위 표기).
- 수익률·기간·금액 변수에 단위 접미사(`ret_pct`, `window_days`, `fee_bps`, `cash_krw`), 시계열에 기준 시점·주기(`close_daily`, `ts_utc`, `ret_1d`)가 있는가 (`docs/development/code-style.md` 「협업 가독성 룰」).
- 도메인 개념을 `GLOSSARY.md` 의 표기로 쓰고 「피할 말」을 쓰지 않았는가.
- 주석 처리된 죽은 코드, 이슈번호 없는 TODO(`# TODO(#123): ...` 형식이 아님), 사유 없는 `# noqa` · `# pyright: ignore[...]` 가 새로 들어왔는가.
- 공개 계약(OpenAPI 로 나가는 docstring, 다른 노드 · slice 가 쓰는 facade · public API)의 docstring·타입 힌트 부재.
- 우리가 못 바꾸는 외부 제약(플랫폼 workaround, 외부 라이브러리 버그 회피)에 주석이 없는가. 우리 코드가 설명 없이 읽히지 않으면 주석을 요구하지 말고 이름 · 구조를 고치라고 지적한다(no-comments).

### R6. 유저 스토리 하네스

`docs/contributing/user-story-harness.md` 「리뷰어」 절을 적용한다.

- 변경이 사용자 동작을 바꾸는데 관련 스토리(`docs/product/user-stories/stories/*.md`)의 상태 · 수용 기준 · e2e 태그가 그대로면 🔴(blocking)다.
- 스토리 e2e가 수용 기준의 화면 결과를 실제로 단언하는가. 태그만 붙고 기준의 결과를 단언하지 않으면 결함이다.
- `구현됨-e2e`로 올린 스토리의 e2e가 전체 e2e 게이트(`npm run test:e2e`)에서 실제로 돌았는가 — opt-in project(`real-equity`)만으로 주장하지 않는다. traceability 표를 손으로 고쳤거나, 스토리 태그 spec 에 `test.skip` · `test.fixme` · `test.only` 가 있으면 결함이다.
- 사용자 동작이 바뀌지 않는 PR 은 「해당 없음」이 맞는지만 본다.

## Step 3: 인과관계와 재현·검증

보고 전 각 finding에 대해 다음을 확인한다. 분담한 경우에도 같은 기준으로 근거를 재검토한다.

1. **원인과 기준선:** 어떤 변경이 어떤 입력·상태에서 기존 계약을 깨는지 추적한다. 실제 리뷰 base의 구현·호출자와 비교해 새 발생 또는 악화를 확인한다. 삭제된 코드·이동 전 파일·설정·스키마 변경도 원인에 포함한다. base에서도 같은 원인·영향으로 발생하던 문제만 pre-existing으로 분류한다. 원인이 불확실하면 신규·기존을 단정하지 않는다.
2. **도달 가능한 경로:** 실제 진입점·사용처·상태 전이를 따라 해당 입력이 도달하는지 확인한다. 기대 결과는 수용 기준 또는 확인한 기존 계약에 연결한다. 의도된 범위 제외·실행되지 않는 경로를 결함으로 만들지 않는다.
3. **최소 검증:** 가능한 경우 해당 동작을 지키는 기존 테스트나 최소 재현으로 기대 결과와 실제 결과를 대조한다. 회귀 판별에 필요하면 같은 입력을 base와 변경 후에 비교한다(main 대조는 stash · checkout 대신 `git worktree add` 로 — `docs/development/code-style.md`). 변경 경로를 실제로 실행하는 좁은 검증부터 선택한다. 서버 · 원장 · 모의 계좌 접근은 기존 안전 규칙(`database/AGENTS.md` 「서버 운영」)과 요청 범위를 따른다 — 운영 데이터 대신 가짜 stage 트리 · `equity_mock` · 임시 폴더 실행을 먼저 쓴다.
4. **증거의 수준:** 실행해 확인했으면 명령·입력·관찰 결과를 적는다. 실행하지 않았어도 코드·계약에서 확정할 수 있으면 정적 근거와 미실행 사실을 적는다. 런타임 가정이 남으면 확인 필요 항목으로 분리하고 미확인 전제·필요한 검증을 밝힌다. 환경 실패·재현 실패·테스트 부재를 결함 재현이나 검증 통과로 표시하지 않는다.
5. **보고 가치:** 확인한 영향이 실제 사용자 동작·데이터·백테스트 결과 · 운용 주문·호환성·책임 경계에 어떤 문제를 만드는지 설명한다. 테스트 부재나 추상적인 원칙 위반만으로 동작 결함을 단정하지 않는다.

## Step 4: 보고

- 심각도: 🔴 머지 전 수정 필수 (버그·의존 방향 신규 위반·레이스 컨디션·사용자 동작 변경인데 스토리 그대로) / 🟡 수정 권장 / 🔵 DX 제안.
- 🔴 결함은 issue 의 [결함 보고 형식](../issue/references/defect-report.md) 4요소(상황·인풋·에러 위치·위험성, 위험성에 범주 명시)로 기술한다.
- finding마다 원인이 된 변경 위치와 영향받는 경로, 기대 계약·수용 기준, 검증 근거를 연결한다. 실제 실행 결과·정적 판단·미확인 가정을 구분한다. 삭제가 원인이면 삭제 전 위치와 현재의 관련 변경 위치를 설명하고, 원격 인라인 코멘트를 붙일 수 있는 라인이 없다는 이유로 결함을 누락하지 않는다.
- 관점별 결과를 모두 표기 — 0건인 관점도 "R4 레이스 컨디션: 이슈 없음"처럼 검사했음을 명시.
- **참고 (pre-existing)**: base에서도 같은 원인·영향으로 발생하던 심각한 문제는 현재 변경의 blocker와 분리한 "참고" 섹션에 위치·근거를 짧게 적는다. 이번 변경이 영향 범위를 넓히거나 발생 조건을 새로 만들었다면 악화된 부분은 현재 변경의 finding으로 보고한다.
- **의도된 제한 vs 빠진 것**: PR 의도와 교차 검증해 「의도된 제한」과 「실수로 빠진 것」을 나눠 적는다(리뷰 정책).
- **확인 필요·검증 한계:** 실행하지 못한 관련 테스트·수용 기준과 남은 가정·이유를 짧게 적는다. 확정된 결함과 미확인 의심을 같은 수준으로 보고하지 않는다.
- 기본 출력은 **대화 내 보고**. PR 코멘트 게시는 사용자가 요청할 때만.

## 보고 금지 목록 (high-signal 필터)

- pre-existing 이슈를 **본 리뷰 finding(🔴/🟡/🔵)으로** 보고하는 것 — 심각한 것은 "참고" 섹션으로만 (Step 4)
- 포맷/스타일 (ruff·pyright·ESLint·cargo fmt · clippy 등 도구가 잡는 영역)
- grandfathered import (리뷰 base에 이미 있던 역참조)
- 구체 지점 인용 없는 막연한 원칙 지적
- "X 가 deprecated", "Y 가 stale" 같은 한 줄 지적을 결함으로 — cleanup 으로 분리한다(결함 보고 형식)
- reason이 있는 억제를 설명 없이 일괄 위반으로 보고하는 것. 실제 결함·게이트 우회인지 별도로 확인한다

## Common Mistakes

- `git diff <base-ref>..HEAD`(two-dot) 사용 → base 쪽 변경이 리뷰에 섞임. 반드시 three-dot(`...`, merge-base 기준).
- 역참조 신규/기존 판별을 diff `+` 라인으로 수행 → 파일 이동/리네임이 신규 위반으로 오탐. 실제 리뷰 base 기준 심볼 단위로 대조.
- diff `+` 라인 밖의 실패를 모두 기존 문제로 분류 → 삭제·공용 정본 변경으로 깨진 기존 소비처를 누락. 원인이 된 변경과 실패 경로를 연결해 판정한다.
- spec · 스토리를 읽기만 하고 수용 기준·오류 경로·테스트를 연결하지 않음 → 계약 누락을 놓침. 관련 기준별 구현·검증 근거를 추적한다.
- 호출 경로 추측이나 환경 실패를 재현 결과로 보고 → 근거가 없는 결함 확정. 실제 관찰·정적 증거·미확인 가정을 구분한다. Windows 에서만 실패하는 테스트는 main 트리에서 같은 테스트 id 로 대조한 뒤 판정한다.
- 직렬 모드에서 6개 관점을 한 번에 훑기 → 관점별 체크리스트 누락. 관점당 한 패스.
- PR 의도 파악 없이 리뷰 시작 → 의도된 제한(Phase 분할 등)을 결함으로 오보.

코드는 `backend/` · `frontend/` · `database/` · `tools/`, CI는 루트 `.github/workflows/ci.yml` 하나다. 문서에 적혀 있어도 실제 코드·워크플로에 없는 구현·게이트를 검증했다고 보고하지 않는다(예: 커널 import 경계 · slice `index.ts` 우회는 게이트가 없다).
