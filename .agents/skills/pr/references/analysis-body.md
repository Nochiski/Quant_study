# PR 본문 형식

> PR 제목·본문 형식과 PR 구조 다이어그램·ERD 판정·작성 기준의 정본이다. 새 PR(pr)과 기존 PR 정리(editing-pr)가 같은 형식을 쓴다 — 두 스킬에 형식을 다시 적지 않는다. 리뷰자 규칙과 PR base·머지 조건은 `docs/contributing/review-policy.md`, 결함 보고 4요소는 issue 스킬의 [결함 보고 형식](../../issue/references/defect-report.md)이 정본이다.

원본: `portal301/michelo_backend_prototype`의 pr 커맨드와 pr-review 규칙. 이 저장소의 옛 `.claude/rules/pr-review.md` 「PR 작성 규칙」 양식(절 이름 · 설계 결정 생략 기준 · 테스트 계획 체크 항목)과 합쳤다.

**제목**은 커밋 관례와 같은 `<type>(<scope>): <한글 요약> (<이슈 · 결정 · 리뷰 항목>)`이다(루트 `AGENTS.md` 「협업 언어」). 예: `fix(equity): fin_std 판본 선택 묶음에 보고서 기간 축 (N-74 · e1.36.0)`. 가리킬 이슈 · 결정이 없으면 괄호를 뺀다. scope 는 바뀐 노드 · slice · 파이프라인 단계 이름(`backtest_run`, `stock_chart`, `equity`)이다.

변경 목적과 최종 동작을 먼저 쓴다. 제약·대안·선택 이유·위험은 사용자와 정한 것(`database/` 작업이면 결정 장부 `database/docs/DECISIONS.md` 의 N- 항목과 플랜 `database/docs/plans/`)에서 가져온다. 다음은 기본 형식이며, 확인되지 않은 항목을 채우려고 사실을 만들지 않는다. 간단한 변경은 설명을 줄여도 구조 다이어그램·ERD 판정·테스트 계획 체크 항목·검증 결과는 남긴다.

```markdown
## 배경

[이슈 링크 + 왜 이 작업이 필요한지 1-2문장. 실제 사용 시나리오(어느 페르소나 · 화면 · 운영 체인)]

## 기존 문제점

[현재 코드에서 구체적으로 뭐가 잘못되었는지 bullet point. 결함이면 결함 보고 4요소(상황 · 인풋 · 에러 위치 · 위험성 + 재현 test) 양식으로]

## 변경 내용

[최종 diff 에서 확인한, 실제로 무엇을 수정했는지 bullet point]

## 제약사항

[변경 불가능한 조건. 예: 기존 API 호환성 필수, 저장 판본 호환, 특정 라이브러리 버전 제약, 운영 체인 시각]
[성과 수치 · 데이터 · 주문에 닿는 변경이면 해당하는 퀀트 위험(look-ahead · 생존 편향 · 결측 대체 · 홀드아웃 · 비용)과 그 판단 한 줄 — 해당 없음이면 그 사유]

## 설계 결정

### N. [결정 사항 제목]

- **선택**: [실제로 선택한 방법]
- **대안**: [고려했지만 선택하지 않은 방법]
- **선택 이유**: [왜 이 방법을 골랐는지]

[범위 제외 · 뒤집은 결정과 그 이유도 여기. 대화 · 로컬 메모에만 있는 결정은 여기로 옮긴다 — 저장소에 남는 곳이 이 본문뿐이다]

## 구조 다이어그램

[대상이면 overview classDiagram(스코프 경계) · 책임 분리 점검 표 · 바뀐 스코프별 상세 classDiagram(<details>).
대상이 아니면 「해당 없음 — <사유>」 한 줄]

## 관련 ERD

[ERD 대상이면 정본 위치 링크 · Mermaid erDiagram · 변경 요약 표.
대상이 아니면 「해당 없음 — <사유>」 한 줄]

## 테스트 계획

- [ ] 기존 테스트 통과 (회귀 확인)
- [ ] 추가 테스트 통과 (새 동작 검증)
- [ ] 문서 갱신 필요 여부 확인 — 아키텍처·스택·규칙 변경 시 `AGENTS.md`·`docs/development/`·`<앱>/docs/development/`·`docs/contributing/`·`.agents/skills/`·README 동반 갱신 (불필요하면 체크만)
- [ ] 사용자 동작 e2e — 더하거나 고친 테스트: `경로 :: 제목` (분기만 바뀌어 vitest 가 지키거나 mock 게이트에서 돌 수 없는 흐름이면 그 테스트를 적는다. 사용자가 보는 동작이 그대로면 "해당 없음", [규칙](https://github.com/Nochiski/Quant_study/blob/main/frontend/docs/development/testing.md))

[PR 직전 로컬 리뷰(pre-pr-review) 요약 — P1 SoT · P2 책임 분리 · 경계 · P3 잠재 버그 — 와 리뷰 라운드 기록 한 줄]
[최종 head 기준으로 실행한 검사 명령과 결과, 기존 실패(main 에서도 실패)와 새 회귀의 구분]
[검증 구분: 실제(실데이터 · 서버 그림자 · 실제 앱) / 가짜(fixture · equity_mock · 가짜 stage 트리) / 미검증]

## 관련 컨텍스트

[관련 이슈/PR 링크, 결정 장부 항목, 스택 PR 이면 base PR, 하지 않은 것]

Closes #이슈번호
```

**설계 결정 생략 기준**:

- **작성**: 여러 대안 중 하나를 선택한 경우, 호환성 제약이 있는 경우, 새 패턴 도입
- **생략**: 버그픽스, 변수명/포맷 수정, 문서/테스트 추가 (선택의 여지 없음)

**테스트 계획 체크**: 실제로 한 항목만 체크한다. 실행하지 않은 검사를 통과로 표시하지 않고, 체크 줄 끝이나 아래에 명령 · 결과 · 건수를 적는다. 사용자 동작 e2e 칸의 의무는 `frontend/docs/development/testing.md` 가 정본이다. 검사 명령과 어느 head 의 결과를 적는지는 [리뷰 라운드](../../pre-pr-review/references/review-rounds.md) 「검사는 메인이 돌린다」를 따른다.

**링크**: 저장소 파일에 링크를 걸 때는 전체 URL(`https://github.com/Nochiski/Quant_study/blob/<브랜치 또는 커밋>/<경로>`)로 건다 — PR 본문에서는 저장소 상대 경로 링크가 열리지 않는다. 링크 없이 위치만 가리킬 때는 백틱 경로(`database/src/equity/sql/fin_std.sql`)로 쓴다. 이슈·PR은 `#번호`(다른 저장소면 `owner/repo#번호` 또는 전체 URL)다. 스택 PR이면 base PR을 「관련 컨텍스트」에 적는다. 로컬 메모(`.local/`)는 링크하지 않는다.

**화면 이름**: 화면·기능은 사용자가 보는 이름(「화면 › 패널 › 단계」, 버튼 문구)으로 가리킨다. 문구 키(`frontend/src/shared/config/messages.ts`)·폴더·컴포넌트 이름을 우리말로 옮겨 부르지 않는다(`research.ide.*` → 「연구 IDE 화면」 ✗, `research.ide.send` 를 「send 버튼」 ✗). 화면에 보이는 문구로 쓰고, 코드 위치가 필요하면 괄호로 덧붙인다 — 예: 「연구」 편집기의 「실험으로 보내기」 버튼(`features/edit-strategy`). 화면이 없는 동작(서버 일일 체인 · CLI · 모의 운용)은 실행 주체와 결과를 사람이 보는 곳(일일 리포트, 텔레그램 알림, 주문안 파일)으로 가리킨다.

확정된 닫기 대상이 있을 때만 마지막에 `Closes #이슈번호`를 둔다.

## 구조 다이어그램 — 판정과 작성 기준

구조 다이어그램은 리뷰어가 「어디까지가 프론트 · 백엔드 · 엔진 · 원장(database) 인가, 이 변경에서 어느 노드 · 함수가 무엇을 맡고 누가 누구를 부르는가, 의존 방향과 책임 분리를 지키는가」를 보게 하려고 넣는다. ERD(무엇을 저장 · 주고받는가)와 다르다 — 구조 다이어그램은 **어느 코드가 그것을 맡고 부르는가**를 Mermaid `classDiagram` 으로 그린다. 둘 다 대상이면 둘 다 넣는다.

### 1. 넣을지 먼저 판정한다

| 넣는다 | 「해당 없음 — <사유>」 한 줄로 둔다 |
|---|---|
| 동작이 노드 · slice · 파이프라인 단계 둘 이상에 걸쳐 바뀐다 | 한 함수 · 한 파일 안의 버그픽스 |
| 스코프 경계(프론트 ↔ 백엔드 HTTP · SSE, 백엔드 ↔ 엔진, 백엔드 ↔ 원장 파일)를 건너는 호출 · 읽기를 더하거나 바꾼다 | 화면 문구 · 스타일만 |
| 새 노드(`<layer>/<responsibility>`) · facade · port · 어댑터 · slice · 파이프라인 단계를 만든다 | CI · 워크플로 · 의존성 버전 |
| 책임을 옮긴다(리팩터라도 판정 · 상태 · 호출 주인이 바뀌면 대상), `DEPENDS_ON` 을 바꾼다 | 테스트만 · 문서 · 스킬 · 규칙만 |

판단이 애매하면 넣는 쪽을 택한다.

### 2. 두 단계로 그린다 — overview 와 스코프별 상세

**Overview(본문에 펼쳐 둔다, 항상)** — 스코프마다 `namespace` 하나: `Frontend`(`frontend/src`) · `Backend`(`backend/src/strategy_workbench`) · `Engine`(`backend/src/backtest_engine` + Rust `backend/rust/backtest_core`) · `Database`(`database/src` 일일 파이프라인). 외부 시스템(키움 모의 · 텔레그램 · LLM 공급자 · KRX · DART · KIS)이 있으면 `External`, 루트 개발 도구면 `Tools`(`tools/quant_study_dev`). 노드는 노드 · slice · 서비스 클래스 단위로 12개 안팎까지. 스코프를 건너는 화살표가 이 그림의 주인공이다 — 라벨에 계약을 쓴다:

| 경계 | 계약(라벨) |
|---|---|
| 프론트 → 백엔드 | 생성 SDK 함수와 HTTP 메서드 · 경로(`createChartLine` · `POST /api/v1/stock-chart/lines`), SSE 경로 |
| 백엔드 → 엔진 | `adapters/outbound/backtest_engine` · `adapters/outbound/engine_portfolio` 가 부르는 `backtest_engine` 공개 진입점 · Rust 확장 함수 |
| 백엔드 → 원장 | import 없음 — 원장 파일 계약(`<table>/MANIFEST.json` 의 `current_build`, 필드 대응 `database/docs/EQUITY_FIELD_MAP.md`), 하위 프로세스(`ledger_sync`) |
| 원장 단계끼리 | 앞 단계가 쓴 표 이름(`stg_fin` → `fin_std`) |

이 PR이 닿지 않는 스코프는 빼고, 경계를 건너는 상대만 그 스코프의 노드 하나로 둔다.

**스코프별 상세(바뀐 스코프마다 하나, `<details>` 로 접는다)** — `namespace` 를 그 스코프의 레이어로 나눈다.

| 스코프 | namespace(레이어, 의존 방향 순) | 정본 |
|---|---|---|
| 프론트 | `app` · `pages` · `widgets` · `features` · `entities` · `shared` | `frontend/docs/development/fsd.md` (`frontend/eslint.config.js` 의 `boundaries/dependencies`) · `frontend/docs/development/api-state.md` |
| 백엔드 | 진입 `adapters_inbound`(`http_api` · `*_cli`) · 구현 `adapters_outbound` → `application` → `domain`, 조립 `bootstrap` | `backend/docs/development/package-boundary.md` (`backend/tests/architecture/test_dependency_direction.py`) |
| 엔진 | `backtest_engine`(`engine` · `ports` · `adapters` · `data` · `types`) · `backtest_core`(Rust) | `backend/docs/development/package-boundary.md` 의 실행 커널 항목 |
| 원장 | 파이프라인 단계 `ledger_sync` · `stage` · `equity` · `factor_inputs` · `model` · `deliver`, 체인 `daily` | `database/AGENTS.md` · `database/docs/DECISIONS.md` |

표는 namespace 이름을 고르는 길잡이다. 어느 방향이 허용되는지는 늘 오른쪽 정본을 따른다. 백엔드에서 자주 보는 것:

- 노드는 `<layer>/<responsibility>`(`application/backtest_run`, `adapters/outbound/equity_duckdb`)이고, 다른 노드는 `<node>.facade.<responsibility>` 로만 import 하며 그 노드를 `facade/__init__.py` 의 `DEPENDS_ON` 에 선언한다. facade 우회 deep import 는 위반이다.
- application → application 은 다른 유스케이스의 outgoing port 를 소비할 때만, 정본에 선언된 화살표만 허용된다. adapter → adapter 는 선언된 공용 책임(`sqlite_store` · `engine_portfolio`) 재사용만이다.
- 커널(`backtest_engine`)을 import 하는 노드는 `adapters/outbound/backtest_engine` · `adapters/outbound/engine_portfolio` 둘이다 — 이 경계는 게이트가 없어 리뷰로 지킨다.
- `bootstrap` 만 concrete adapter 를 고르고 주입한다.

노드는 실제 클래스 · 모듈 · 훅, 멤버는 이 PR이 부르거나 바꾼 공개 함수 · 상태다. 노드 이름 라벨에 노드 경로를 붙인다(`class StockChartService["application/stock_chart · StockChartService"]`). 노드 20개 안팎을 넘으면 흐름(저장 · 실행 · 조회 등)별로 도표를 나눈다. 다른 스코프는 `Boundary` namespace 하나에 접점(SDK 함수 · HTTP 경로, 엔진 진입점, 원장 표)만 둔다. 바뀐 스코프가 하나이고 overview 노드가 6개 이하면 overview 하나로 끝내도 된다 — 그 밖에는 바뀐 스코프마다 상세를 둔다.

### 3. 작성 기준

1. **경계** — 모든 노드는 namespace 하나에 속한다. 스코프를 건너는 화살표는 계약으로만 잇는다: 프론트 → 백엔드는 생성 SDK(`frontend/src/shared/api` 게이트웨이) · SSE 경로, 백엔드 → 엔진은 두 엔진 어댑터, 백엔드 → 원장은 파일 계약 · 하위 프로세스. raw `fetch`, 엔진 어댑터 밖의 커널 import, 백엔드의 `database/src` import 처럼 계약을 건너뛴 화살표가 실제로 있으면 숨기지 않고 그대로 그린 뒤 점검 표에 ❌로 적는다.
2. **노드 = 실제 심볼** — 코드 이름 그대로 쓰고 위치는 라벨로 붙인다. 함수 모음 모듈은 `<<module>>`, React 컴포넌트 · 훅은 `<<component>>` · `<<hook>>`, 노드의 facade 파일은 `<<facade>>`, port(`Protocol`)는 `<<port>>`, 원장 표는 `<<table>>`. 코드에 없는 계층 · 매니저 · 인터페이스를 지어내지 않는다.
3. **멤버** — 이 PR이 부르거나 바꾼 공개 함수 · 상태만, 시그니처는 짧게(`+create_line(draft) ChartLineView`). private · 무관한 멤버는 넣지 않는다.
4. **화살표** — 방향은 의존 방향(부르는 쪽 → 불리는 쪽)이다. `..>` 부른다 · import, `-->` 참조를 들고 있다, `*--` 소유한다(수명이 같다), `<|--` 상속, `..|>` 구현(어댑터 → port). 라벨은 부르는 함수 이름이나 계약이다. 콜백 · 구독 · SSE 는 등록하는 쪽 → 받는 쪽으로 그리고 라벨에 「구독」을 붙인다. 원장 단계는 읽는 쪽 → 읽히는 표로 그린다.
5. **변경 표시** — 바뀐 노드는 annotation 을 `<<신규>>` · `<<변경>>` · `<<삭제>>` 로 쓴다(annotation 은 하나라 변경 표시가 종류 표시보다 앞선다). 멤버는 이름 앞에 `+[신규] fn()` 처럼 붙인다 — 뒤에 붙이면 반환 타입으로 렌더된다. 지운 의존 · `DEPENDS_ON` 항목은 도표 아래 변경 요약에 적는다.
6. **정본** — 이 변경이 다루는 판정 · 상태 · 값의 owner 모듈(docstring 이 owner 라고 말하는 곳, `docs/development/strategy-workbench-sot.md`)에 `note for <노드> "정본: <무엇>"` 을 단다. 같은 판정 · 값을 두 노드가 각각 계산하면(프론트가 지표 공식을 다시 계산, 어댑터가 도메인 변환을 다시 구현) 둘 다 그리고 점검 표에 적는다.
7. **책임 분리 점검 표** — overview 아래에 둔다. 스코프 경계 · 레이어를 건너는 의존과 정본마다 한 줄: | 의존 · 정본 | 규칙 | 지킴 | 근거(`file:line`) |. 규칙은 위 정본의 의존 방향(프론트 FSD · slice `index.ts` 경유, 백엔드 레이어 · facade 경유 · `DEPENDS_ON` 선언 · application 화살표 목록), 프론트의 SDK 경유, 커널 import 두 노드, 백엔드 ↔ 원장 파일 계약, 정본 하나다. 도표에 보이는 스코프 경계 · 레이어 건넘은 같은 노드 · slice 안의 호출을 빼고 모두 표에 오른다. 위반은 ✅로 바꾸려고 도표를 고치지 않는다 — ❌와 사유(기존 부채 · 이 PR이 더함)를 남긴다.
8. **근거** — 화살표마다 실제 import · 호출이 최종 head 에 있어야 한다. 백엔드 노드 의존은 `DEPENDS_ON` 과 import 를 함께 본다. 확인하지 못한 의존은 점선에 「확인 필요」를 달거나 빼고 본문에 적는다.
9. **Mermaid 문법** — namespace 이름은 ASCII 식별자(공백 · 한글 · `/` 없음)이고 중첩되지 않는다. 관계 · note 는 namespace 블록 밖에 쓴다. 표시 이름 · 경로는 `class Id["라벨"]` 로 준다. `direction LR` 을 기본으로 한다.

### 4. 모양

````markdown
## 구조 다이어그램

```mermaid
classDiagram
    direction LR
    namespace Frontend {
        class useChartDrawing["features/draw-chart-line · useChartDrawing"] {
            <<변경>>
            +[신규] 앵커 고정
        }
        class sdk["shared/api · createChartLine"] {
            <<module>>
        }
    }
    namespace Backend {
        class chart_routes["adapters/inbound/http_api · _chart_routes"] {
            <<module>>
        }
        class StockChartService["application/stock_chart · StockChartService"] {
            <<변경>>
            +create_line(draft) ChartLineView
        }
        class ChartDrawingStore["application/stock_chart · ChartDrawingStore"] {
            <<port>>
        }
        class SQLiteChartDrawingStore["adapters/outbound/research_sqlite · SQLiteChartDrawingStore"] {
            <<변경>>
        }
    }
    useChartDrawing ..> sdk
    sdk ..> chart_routes : POST /api/v1/stock-chart/lines
    chart_routes ..> StockChartService : create_line()
    StockChartService ..> ChartDrawingStore : save()
    SQLiteChartDrawingStore ..|> ChartDrawingStore
    note for StockChartService "정본: 화면 ↔ 저장 가격 변환"
```

| 의존 · 정본 | 규칙 | 지킴 | 근거 |
|---|---|---|---|
| `useChartDrawing` → 백엔드 | 생성 SDK 경유(raw `fetch` 금지) | ✅ | `features/draw-chart-line/model/use-chart-drawing.ts:…` |
| `_chart_routes` → `StockChartService` | inbound → application, facade 경유 · `DEPENDS_ON` 선언 | ✅ | `_chart_routes.py:…` |
| `SQLiteChartDrawingStore` → port | outbound 가 application port 구현, 도메인 정책 재판단 없음 | ✅ | `_chart_drawing_store.py:…` |
| 화면 ↔ 저장 가격 변환 | 정본 하나(`application/stock_chart`) — 어댑터 · 프론트가 다시 계산하지 않음 | ✅ | … |

<details><summary>백엔드 상세</summary>

```mermaid
classDiagram
    direction LR
    %% 자리표시 — 아래 namespace 마다 실제 노드를 채운다(빈 namespace · ... 는 렌더되지 않는다)
    %% namespace adapters_inbound / application / domain / adapters_outbound / bootstrap / Boundary
```

</details>
````

위는 모양 예시다 — 멤버 · 메서드 이름 · `file:line` 은 지어낸 것이니 옮겨 쓰지 않는다. 이름 · 관계 · 근거는 실제 코드에서 가져온다.

### 5. 아직 끝나지 않은 본문

- 대상인데 overview 가 없거나, 스코프가 namespace 로 갈리지 않아 어디부터 프론트 · 백엔드 · 엔진 · 원장인지 보이지 않는다.
- 스코프를 건너는 화살표에 계약 라벨이 없다.
- 점검 표가 없거나, 도표에 보이는 경계 · 레이어 건넘이 표에서 빠졌다.
- 바뀐 스코프가 둘 이상이거나 overview 노드가 6개를 넘는데 바뀐 스코프의 상세가 없다.
- 코드에 없는 노드 · 화살표가 있거나, 이 PR의 변경 표시가 없다.

## 관련 ERD — 판정과 작성 기준

PR ERD는 리뷰어가 「이 변경이 어떤 데이터·상태를 읽고 쓰며 무엇이 바뀌는가」를 도표 하나로 보게 하려고 넣는다. 데이터가 없는 변경을 엔티티 모양으로 그리지 않고, 데이터가 바뀌는 변경에서 빠뜨리지 않는다. 이 저장소에는 뷰별 ERD 문서가 없다 — ERD 는 PR 본문에만 Mermaid 로 그리고, 이름 · 키 · 관계의 정본은 아래 위치의 코드 · 계약이다.

| 데이터 | 정본 위치 |
|---|---|
| 워크벤치 저장 표(SQLite) | 그 표를 만드는 어댑터의 DDL(예: `adapters/outbound/research_sqlite/_schema.py` 의 `backtest_runs` · `trial_ledger` · `chart_drawing`) |
| API · SSE 요청 · 응답 · 오류 | `backend/openapi.json` 의 스키마 이름과 그것을 만드는 `http_api` 계약 모듈 |
| 도메인 값 · 식별자(`spec_hash` · `environment_hash` · `run_id` · `strategy_id` · revision) | owner 모듈(`domain/<domain>`, `application/<use_case>/ports/outgoing`) |
| 원장 표 · 판본(`MANIFEST.json` 의 `current_build`) · 필드 대응 | `database/docs/EQUITY_DESIGN.md` · `database/docs/EQUITY_FIELD_MAP.md` · 그 단계의 SQL(`database/src/equity/sql/`) |
| 프론트 상태 | 서버 데이터는 query cache(`entities/*/model/*-queries.ts`), UI 상태는 그 slice 의 owner(`frontend/docs/development/api-state.md`) |

### 1. 넣을지 먼저 판정한다

| ERD를 넣는다 | 「해당 없음 — <사유>」 한 줄로 둔다 |
|---|---|
| 저장 데이터(SQLite 표 · artifact 파일 · 전략 문서 · revision · 원장 표 · 판본)의 구조·키·의미, 마이그레이션 · 문서 판 업그레이드 | 화면 문구·표시명·용어만 바꾸는 이름 변경 |
| API · SSE 요청·응답·오류 계약 | CI·워크플로·secret 이름, 의존성 버전 |
| 식별자·관계·cardinality·소유권(누가 쓰고 누가 읽나), 캐시 키 구성 | 테스트만 바꾸는 변경(대기 · 뷰포트 · fixture 선택) |
| 서버·클라이언트 상태의 주인 · 파생 규칙 · 리셋 규칙 | 계약이 그대로인 리팩터 · 포맷 · 죽은 코드 정리 |
| 특정 데이터 값(상태 · 플래그 · 결측 구분)이 화면 동작이나 체인 판정을 정하는 변경 | 문서 · 스킬 · 규칙만 바꾸는 변경 |

- 한 PR에 대상과 비대상이 섞이면 대상 영역만 그리고, 나머지는 「〈영역〉은 해당 없음 — 사유」로 한 줄씩 적는다.
- 사유는 구체적으로 쓴다 — 「화면 문구만 바뀐다, 키 · 저장 · API 그대로」. 판단이 애매하면 넣는 쪽을 택한다.

### 2. 넣을 때의 작성 기준

1. **범위** — 이 PR이 읽고 · 쓰고 · 바꾸는 엔티티와, 그것을 이해하는 데 필요한 바로 옆 엔티티까지만 넣는다. 어느 것과도 이어지지 않은 엔티티를 넣지 않는다. 영역이 둘 이상이면(예: 워크벤치 저장 · 원장 표) 소제목을 단 작은 도표로 나눈다.
2. **이름** — 정본 위치의 이름을 그대로 쓴다(DDL 표 이름, OpenAPI 스키마 이름, 원장 표 이름). 특정 파일 · 행 같은 인스턴스가 아니라 종류를 이름으로 쓴다.
3. **식별자** — 엔티티마다 `PK`, 관계를 잇는 쪽에 `FK` 속성(`int accepted_order FK`), 유일성은 `UK`로 표시한다. 키가 없는 단일 문서는 속성 주석에 「run 당 하나」처럼 밝힌다. 원장 표는 grain(예: 법인 · 기간 말일 · 보고서 종류)을 PK 로 적는다.
4. **관계** — 라벨은 관계의 뜻을 짧은 동사구로 쓴다(「시도로 센다」, 「null 이면 따른다」, 「가리킨다」). 파일 경로 · API · 스크립트 이름은 라벨에 넣지 않는다. cardinality는 코드 · DDL의 제약(NOT NULL · UNIQUE · REFERENCES · 개수 제한)에 근거한다 — 근거 없는 `||--||`를 쓰지 않는다.
5. **속성** — 타입 · 이름 · 키와 짧은 제약(enum 값, null의 뜻, 범위, 단위)만 쓴다. 화면 · 이력 · 저장 위치 · 설명 문장은 속성 주석에 넣지 않는다(저장 위치 · 쓰는 곳은 아래 SoT 표로).
6. **변경 표시** — 이 PR이 바꾼 속성 · 관계의 주석 앞에 `[신규]` · `[변경]` · `[삭제]`를 붙인다. 도표 아래에 「변경 요약」 표(대상 · 이전 → 이후)를 둔다. 저장 · 관계가 그대로이고 읽고 쓰는 쪽만 바뀌면 그 사실을 표로 보인다.
7. **클라이언트 상태** — 동작이 화면 상태로 정해지면 그 상태의 주인(query cache 항목, slice 의 UI 상태, 컴포넌트 로컬 상태)을 엔티티로 넣고 무엇에서 파생 · 리셋되는지 보인다. 파생값은 저장된 것처럼 그리지 않고 변경 요약 · 주석에 「파생」으로 적는다(파생 값을 원본으로 저장하지 않는다 — `docs/development/strategy-workbench-sot.md`).
8. **소유권** — 쓰는 곳 · 읽는 곳이 바뀌면 도표 아래에 SoT 표(데이터 · owner 모듈 · 쓰는 곳 · 읽는 곳)를 둔다. owner 는 대장 문서가 아니라 코드 위치로 적는다.
9. **정본과의 관계** — 정본 위치(DDL · OpenAPI 스키마 · 원장 설계 문서 절)를 링크하고, 이 PR이 그 정본을 고쳤는지 한 줄 적는다. 도표와 정본이 다르면 정본(코드 · 문서)부터 맞춘다.
10. **미확정** — 확인하지 못한 관계는 점선(`..`)에 「확인 필요」를 달거나 도표에서 빼고 본문에 적는다. 관계 · 테이블을 지어내지 않는다. 제안 모델은 지금 모델과 다른 도표로 나눈다.

### 3. 모양

```mermaid
erDiagram
    backtest_runs ||--o| trial_ledger : "시도로 센다"
    backtest_runs }o--o| STRATEGY_REVISION : "저장 revision 을 가리킨다"
    RUN_QUERY_CACHE }o--|| backtest_runs : "상태를 폴링한다"
    backtest_runs {
        int accepted_order PK
        text run_id UK
        text status "queued | running | succeeded | failed | cancelled"
        text spec_hash "64자"
        text strategy_id FK "null = 인라인 문서"
        int revision FK "null = 인라인 문서"
        text error_code "[신규] RunFailureCode, null = 실패 아님"
    }
    trial_ledger {
        int accepted_order PK, FK
        text lineage_id "null = 계열 없음"
        text trial_key "64자"
    }
    RUN_QUERY_CACHE {
        text run_id FK "서버 응답 캐시"
        text failure_sentence "파생: error_code 번역"
    }
```

| 변경 요약 | 이전 | 이후 |
|---|---|---|
| 실패한 run 의 결과 화면 | 서버 원문을 본문으로 보임 | `error_code` 번역 문장을 본문으로, 원문은 접힌 진단 상세(파생: 번역) |
| `trial_ledger` | 그대로 | 그대로(읽는 쪽만 바뀜) |

위도 모양 예시다 — 표 이름은 실제 DDL 에서 가져왔지만 상태 값 · 관계 · 변경은 지어낸 것이다. 실제 PR 에서는 정본 위치에서 확인한 것만 쓴다.

### 4. 아직 끝나지 않은 본문

- 「관련 ERD」의 안내 문장이 그대로 남았다.
- ERD 대상인데 링크만 있거나, 빈 도표 · 가짜 관계가 있다.
- ERD 대상이 아닌 변경(CI · 테스트 · 문구 · 문서)에 워크플로 · 화면 요소를 엔티티처럼 그렸다 — 「해당 없음 — 사유」로 바꾼다.
- 데이터 · 상태가 바뀌는 변경인데 「해당 없음」이다.
- PK · FK가 없거나, 관계 라벨이 경로 · 도구 이름이거나, 이 PR의 변경이 표시되지 않았다.
