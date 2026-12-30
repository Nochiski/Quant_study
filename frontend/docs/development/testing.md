# 프론트 테스트는 사용자 동작과 wire 경계를 검증한다

이 규칙은 `michelo.frontend`의 `testing.md`와 `e2e-impact.md`를 차용한다. 쓰나·지우나의 판단 기준
(트리거가 있을 때만 쓴다, 깨뜨릴 현실적인 버그를 댈 수 있어야 한다, 지우는 것도 개선이다, 커버리지는 기준이 아니다)은
루트 `docs/development/testing.md`와 같고, 아래는 그것을 프론트 경로에 적용한 것이다.

## 언제 쓰나

- **쓴다**: `shared/lib/**`·`entities/*/model/**`·`features/*/model/**`의 분기·계산·변환(문서 source ↔ spec ↔ projection,
  wire 응답 → 화면 모델, 폼 검증), 사용자 상호작용으로 화면 상태가 바뀌는 UI(입력 → 요청 → 결과·오류 표시), 버그 수정의 재현 테스트,
  backend 계약 키(문구 키·오류 코드)의 누락 가드
- **쓰지 않는다**: 분기 없는 표시 컴포넌트, props 전달·레이아웃·스타일만 바꾼 변경, `shared/api/generated/**` 생성물,
  re-export·상수·i18n 문구 수정, 라우트 등록 배선. 생성 SDK 타입과 `tsc`가 이미 잡는 것(필드 이름·필수 여부)은 테스트로 다시 보지 않는다
- 같은 사용자 동작을 단위 테스트와 Playwright e2e에서 겹쳐 검증하지 않는다. 사용자가 화면에서 확인하는 결과(수용 기준)와 렌더 회귀는 e2e가, 그 결과를 만드는 분기·계산·변환과 wire 경계는 vitest가 맡는다. 화면에 한 줄을 더 보이는 정도의 표시 변경은 e2e 하나로 충분하다

## 언제 지우나

- MSW 응답이나 mock이 돌려준 값을 그대로 단언하고 대상 코드는 거의 거치지 않는 테스트
- 렌더만 하고 "보인다"만 단언하는 존재 테스트(상호작용·조건 분기 없음)
- 내부 state·CSS class·자식 컴포넌트 구조에 결합해 동작이 같아도 리팩터링하면 깨지는 테스트
- 같은 입력 조건을 같거나 더 엄격한 단언으로 보는 테스트를 댈 수 있는 중복 테스트
- 실패 중인 테스트와 계약 가드(문구 키 집합, yaml12 manifest, 공유 fixture round-trip)는 지우지 않는다 — 루트 `docs/development/testing.md` §언제 지우나와 같다

- 사용자 대면 동작이 같을 때 깨지는 내부 구현 테스트를 만들지 않는다. 내부 state, private
  method, 자식 컴포넌트, CSS class를 직접 단언하지 않는다.
- query 우선순위는 role > label > text > test id다. role을 줄 수 있는 요소에 test id로
  우회하면 컴포넌트 접근성을 먼저 고친다.
- 상호작용이나 조건 분기가 없는 단순 존재 테스트는 만들지 않는다.
- API 모듈 자체를 mock하지 않고 MSW로 wire 요청·응답·오류를 검증한다.
- YAML/JSON source ↔ StrategySpec ↔ projection(JSON/Form/Graph/Diff) round-trip은
  property/generative test로 lossless를 검증한다. GUI 트랜잭션(Form/Graph 연산 → source → spec)은
  `source-transactions.property.test.ts`(임의 문서·연산에서 tree 동등·범위 밖 바이트·주석 보존)와 route 테스트
  (Form 값 변경 → source 문자열에 주석·순서 유지 → compile)로 검증한다. 삭제된 Quick/Advanced 편집 모델을 테스트나
  fixture에서 다시 만들지 않는다.
- YAML 1.2 허용/거부 집합의 owner는 `backend/tests/fixtures/strategy_documents/yaml12/manifest.json`
  하나다. frontend `yaml` cross-runtime test와 backend codec test가 같은 manifest를 실행하며, 한쪽
  fixture만 추가·수정하지 않는다.
- backend 모델에서 생성되는 공유 fixture(`backend/tests/fixtures/strategy_documents/runtime-schema.json`,
  `quality_momentum.*`)의 owner는 backend다. frontend 테스트는 `readBackendFixture`로 읽기만 하고
  복사본이나 손으로 쓴 축약본을 만들지 않는다. 모델이 바뀌면 backend가
  `uv run python tools/export_runtime_schema.py`로 재생성한 결과를 그대로 쓴다.
- 은퇴 버전(1.0·1.1) revision row는 공개 API로 만들 수 없다(저장은 현재 버전 문서만 받는다).
  seeding의 owner는 `backend/tests/frozen_revision_rows.py` 하나다 — backend 테스트는 그 함수
  (`seed_frozen_rows`·`seed_retired_1_1_row`·`seed_retired_1_1_document_row`)를, e2e와 매뉴얼 촬영 스크립트는 그 CLI(기본은 1.0 row,
  `STRATEGY_WORKBENCH_E2E_SEED_SCHEMA=1.1`이면 원문이 있는 1.1 row)를 부른다. Playwright는 `STRATEGY_WORKBENCH_E2E_DB`
  (격리 SQLite 경로)와 `STRATEGY_WORKBENCH_E2E_SEED_SUFFIX`(시도별 고유 전략 id)를 환경 변수로
  넘겨 부른다. frontend에 row를 만드는 스크립트나 SQL을 따로 두지 않는다.
- backend가 발행하는 문구 키(`description_key`, `x-description-key`)는 backend가 owner다. frontend는
  번역만 소유하되, runtime schema fixture의 키 집합이 `messages.ko`에 모두 있는지 단언하는
  테스트로 누락을 막는다. `tOptional`은 없는 키를 조용히 삼킨다.
- UI/API/i18n 변경 시 관련 Playwright spec의 test id, 문구, API path 영향을 검색하고 함께
  수정한다.
- mock 성공 경로뿐 아니라 PIT 경고, invalid spec, failed/pruned trial, cancellation, 부분 결과
  표시를 테스트한다.

## 사용자 동작의 수용 기준과 e2e

- 사용자가 보는 동작을 더하거나 바꾸는 PR은 같은 PR에서 그 동작을 지키는 테스트를 더하거나 고친다.
  수용 기준은 문서가 아니라 테스트가 소유한다. 새 사용자 흐름과 화면에서 확인하는 결과는 브라우저 e2e가
  맡고(제목은 그 결과로 쓰고, 그 결과를 실제로 단언한다), 그 흐름 안의 분기·오류·빈 상태는 「언제 쓰나」의
  분담대로 vitest가 맡는다. 동작이 바뀌었는데 둘 다 그대로면 결함이다. 동작을 없앴으면 그 테스트도 고치거나
  지운다. 문구·스타일만 바꾼 변경은 그 문구를 단언하는 기존 e2e를 따라 고치는 것으로 충분하다.
- mock 릴리스 게이트에서 돌 수 없는 흐름(실데이터에서만 보이는 화면 등)은 그 계약을 지키는 backend·vitest
  테스트가 수용 기준이다. PR 본문 e2e 칸에 그 테스트를 적고 브라우저 확인은 미검증으로 적는다.
- 계약(API 응답·오류 코드·fixture)을 바꾸는 PR은 영향받는 e2e를 같은 PR에서 고치고 머지 전에 다시 실행한다.
  증상에 맞춰 기대값을 깎지 않는다.
- 사용자 흐름 하나를 처음부터 끝까지 도는 새 e2e는 `frontend/e2e/stories/<페르소나 약자 소문자>.<주제>.spec.ts`에
  둔다(페르소나는 `docs/product/personas.md`). 같은 흐름을 도는 e2e가 이미 있으면 새 파일로 복제하지 않고 그 spec 파일에 더한다 — 앞 단계가 같은
  흐름의 연속이면 기존 테스트에 단언을, 따로 확인할 결과면 새 테스트를 더한다.
- 기존 e2e 제목의 `US-*` 번호와 `@story`·`@US-*` 태그는 코드 주석·커밋이 가리키는 이름표라 그대로 둔다.
  새 테스트에는 번호도 태그도 새로 붙이지 않는다.
- 릴리스 게이트의 e2e에 `test.skip`·`test.fixme`·`test.fail`·`test.only`를 남기지 않는다. 앞 셋은
  `npm run lint`(`eslint.config.js`의 e2e 블록 — 어느 객체의 `.skip`·`.fixme`든, `.fail`은 `test`·`testInfo`·`info`),
  `test.only`는 CI의 `forbidOnly`,
  어느 project에도 수집되지 않는 spec 파일은 `playwright.config.ts`가 읽힐 때 막는다. 조건부 `return`처럼
  테스트가 조용히 일찍 끝나는 꼴은 게이트가 못 잡으니 리뷰로 본다. opt-in spec(어느 폴더든 `workbench.real-equity.spec.ts`)은 릴리스
  게이트에서 돌지 않으므로 그것만으로 사용자 동작을 지킨다고 보지 않는다.
