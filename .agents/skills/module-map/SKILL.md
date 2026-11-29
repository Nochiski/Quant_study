---
name: module-map
description: Python 모듈·서브패키지의 구조, 클래스, 데이터 흐름과 외부 호출 관계를 Graphviz SVG 및 오프라인 HTML 뷰어로 시각화한다. 리팩토링 전에 현재 구조를 분석하거나 모듈 구조 다이어그램을 요청할 때 사용한다.
metadata:
  source: portal301/michelo_backend_prototype .claude/skills/module-structure-visualize + .agents/skills/source-command-module-structure-visualize. michelo.studio 를 거쳐 turbot 에 맞게 바꿨다 — 대상은 `backend` 헥사고날 노드 · `backtest_engine` · `database/src`, 외부 호출자 분석은 facade · `DEPENDS_ON` 기준, 산출물은 git 미추적 `.local/analysis/`
---

# Module Map

Python 서브패키지를 받아 클래스 계층·데이터 흐름·외부 호출 관계를 렌더링된 SVG 여러 장 + 단일 HTML 뷰어로 산출한다. "리팩토링/새 레이어 추가가 필요해 보이는데 뭘 해야 할지 모르겠다" 상황에서 쓴다.

## 언제 쓰는가

- 특정 서브패키지가 커져서 구조 파악 자체가 먼저 필요할 때
- 한 기능이 헥사고날 층 여럿에 걸친 경우 (예: `adapters/inbound/http_api` → `application/backtest_run` → `domain/backtest` → `adapters/outbound/run_worker_process`), 또는 전략 문서 1.0 · 1.1 · 1.2 같은 판 분기
- 같은 port 의 구현이 여럿 공존하는 경우 (예: `equity_mock` · `equity_duckdb`, `llm_anthropic` · `llm_openai` · `llm_scripted`)
- 외부 라이브러리(duckdb · pyarrow · ruamel.yaml · 공급자 SDK)에 얹혀 있어서 "어디까지가 이 모듈의 책임인지" 가 흐려진 경우
- 노드의 `facade/` 표면과 실제 사용처가 어긋나 public surface 가 흐려진 경우

## 프리리퀴짓

### Graphviz 설치 확인

```bash
dot -V   # graphviz 버전이 나오면 OK
```

없으면 OS 별로 설치:

| OS | 명령 |
|---|---|
| Windows (winget) | `winget install Graphviz.Graphviz` |
| Windows (scoop) | `scoop install graphviz` |
| Windows (choco) | `choco install graphviz` |
| Windows (수동) | https://graphviz.org/download/ 에서 설치 후 `dot.exe` 가 PATH 에 있어야 함 |
| macOS | `brew install graphviz` |
| Ubuntu/Debian | `sudo apt-get install -y graphviz` |

설치 후 새 쉘에서 `dot -V` 로 재확인. Windows 에서 winget/scoop 로 깔았는데 `dot` 이 인식 안 되면 PATH 반영 위해 터미널을 새로 연다.

### 기타

- 현재 메인 워크트리에 다른 작업이 돌고 있으면 분석용 워크트리를 별도로 만들어 거기서 작업
- 분석 전용 worktree가 필요하면 저장소 밖 또는 이미 제외된 경로에 둔다. 분석을 위해 `.gitignore`를 자동 변경하지 않는다
- 파이썬은 `uv run` 으로 돌린다(backend 테스트는 `backend/` 에서 `uv run pytest …`, database 테스트는 루트에서 `uv run --project backend pytest database/tests`). 스킬 자체가 파이썬을 돌리지는 않지만, 분석 중 보조 스크립트를 쓸 경우 이 규약을 따른다. Windows 에서 한글을 다루는 보조 스크립트는 `python -c` 대신 파일로 쓰고 `PYTHONUTF8=1` 로 돌린다

## 입력 (사용자에게 확인할 것)

1. **대상 모듈 경로** — 필수. 저장소 루트 기준 실제 위치를 확인한다. 단일 노드(`backend/src/strategy_workbench/<layer>/<responsibility>/`), 실행 커널(`backend/src/backtest_engine/`), database 단계(`database/src/<stage>/`), 개발 도구(`tools/quant_study_dev/`), 또는 여러 노드를 묶은 "스택"(예: `http_api` 라우트 + `application/backtest_run` + `domain/backtest` + outbound adapter)
2. **feature 이름** — 기본값: 경로 또는 도메인명. 산출물 경로 계산에 사용
3. **포함할 하위 영역** — 기본 모두. 스킵하고 싶은 서브패키지가 있으면 명시
4. **산출물 위치** — 기본은 저장소 루트 `.local/analysis/<feature>/` 다. `.local/specs/` 와 같이 git 에 넣지 않는다(`.gitignore` 가 `/.local/` 을 뺀다). 공유할 결론은 산출물을 커밋하지 말고 PR 본문 · 이슈 · spec 에 옮긴다

## 워크플로우

### Step 1 · 대상 확정 + 워크트리 준비

- 대상 모듈 디렉터리 구조를 `find` 로 대강 스캔해 크기 추정
- 기존 작업과 격리가 필요하면 확인한 분석 기준 ref에서 커밋하지 않을 읽기 전용 worktree를 만든다(브랜치를 만들지 않는다). 현재 브랜치·미커밋 변경을 분석해야 하면 이를 보존해 대상에 포함한다. `superpowers` 플러그인은 필수 의존성이 아니다. 예:
  ```bash
  git worktree add --detach "../turbot-structure-analysis" <base-ref>
  ```
- 분석 산출물 디렉터리 (기본, 분석을 시작한 checkout 의 루트 기준 — 분석용 worktree 를 지워도 남는다):
  ```
  .local/analysis/<feature>/
  ├── dot/   (Graphviz 소스)
  └── svg/   (렌더 결과)
  ```

### Step 2 · 구조 매핑 (3개 관점)

서브에이전트 사용이 허용되고 도구가 있으면 아래 관점을 파일 수정 없는 분석으로 분담한다. 동시 실행 수는 환경 제한을 따른다. 그렇지 않으면 같은 관점을 순서대로 직접 수행한다. 분담 시 각 에이전트에게 분석 대상의 절대 경로와 read-only 범위를 명시한다.

1. **에이전트 A — 클래스/데이터 흐름 (핵심 책임 파일 중심)**
   - 클래스 인벤토리 (base/subclass/composition, 공개 메소드)
   - 상속/컴포지션 그래프
   - forward 흐름 (입력 → 도메인 객체) · 호출 체인을 `file:line` 으로
   - reverse 흐름 (도메인 객체 → 출력)
   - 판 · 구현 분기 (전략 문서 판, 같은 port 의 adapter 여럿, `STRATEGY_WORKBENCH_EQUITY_ADAPTER` 같은 bootstrap 선택)
   - 페인포인트 (중복, 레이어 오염, owner 아닌 곳의 규칙 복제)

2. **에이전트 B — 데이터 모델 + 부속 모듈**
   - 데이터 모델 (domain 값 타입 — dataclass · `StrEnum`, HTTP 계약 DTO — `adapters/inbound/http_api/_*_contract.py` 의 pydantic, port 의 `Protocol`). domain · application 은 pydantic 을 import 하지 않는다(`backend/tests/architecture/test_forbidden_imports.py`)
   - 파일 쪼개짐 이유 (`_models.py` 류가 여럿이면 중복 여부)
   - validator / transform / IO / migration (`document_codec` 의 판 올리기, `*_sqlite` 스키마 마이그레이션, run worker 프로토콜 직렬화)
   - 부속 모듈 (outbound bridge · cache · 결과 투영 등)
   - 서브모듈 간 파일→파일 import 그래프
   - 페인포인트 (silent fallback, 역방향 의존 등)

3. **에이전트 C — 외부 호출자 + public API surface**
   - 모듈 경로로 시작하는 import 전부 grep (`backend/src` 다른 노드 + `bootstrap` + `backend/tests` + `database` · `tools`)
   - 노드 `facade/` 파일의 `__all__` 노출 vs 실제 사용 경로 비교 → facade 를 우회한 deep import 추출. `facade/__init__.py` 의 `DEPENDS_ON` 선언 vs 실제 import 대조
   - 선언 위반은 게이트 결과로 확인한다: `backend/` 에서 `uv run pytest tests/architecture -q`. 게이트가 보지 않는 것(커널 `backtest_engine` 을 import 하는 노드가 둘뿐인지, 문자열 import)은 grep 근거로 따로 적는다 — 규칙은 `backend/docs/development/package-boundary.md`
   - 모듈이 의존하는 외부 패키지 (first-party + third-party)
   - tests 파일 커버리지 맵 (`backend/tests/` 의 `domain/` · `application/` · `contract/` · `integration/` · `test_adapters_<어댑터>.py`)
   - 순환 의존 위험

각 에이전트 산출은 **구조화된 마크다운 + file:line 필수**. 분량 무제한 (문서용 원자료). 목표는 **다이어그램 개수가 아니라 정보 밀도** — 근거(file:line) 없이는 항목을 싣지 않는다.

### Step 3 · DOT 파일 생성

`dot/` 아래에 번호 순서로 배치. **9종은 최소 골격이지 타겟이 아니다** — 모듈 특성에 맞춰 빼거나 더 넣는다. 예를 들어 SSE 스트림(백테스트 진행 · AI 어시스턴트 답)이나 run worker IPC 가 핵심인 모듈이면 "이벤트 전파 시퀀스" 다이어그램을 추가한다.

기본 골격 (각 항목은 필요 시에만):

| # | 파일명 | 내용 |
|---|---|---|
| 01 | `01_package_deps.dot` | 파일 단위 import 그래프 (cluster 로 서브패키지 그룹화, 점선=lazy, 점=re-export) |
| 02 | `02_class_hierarchy.dot` | ABC + 서브클래스 + composition (◇=HAS-A, △=IS-A, 점선=런타임 디스패치) |
| 03 | `03_{domain}_schema.dot` | 핵심 도메인 객체 composition (판별 유니언이면 discriminator 명시) — HTML 라벨 사용 시 `<tt>` 금지, Graphviz 미지원 |
| 04 | `04_flow_forward.dot` | 입력 → 도메인 객체 흐름 |
| 05 | `05_flow_reverse.dot` | 도메인 객체 → 출력 흐름 |
| 06 | `06_flow_{module_a}.dot` | 부속 모듈 A 흐름 |
| 07 | `07_flow_{module_b}.dot` | 부속 모듈 B 흐름 |
| 08 | `08_flow_io.dot` | IO / migrations / 버전 관리 파이프라인 |
| 09 | `09_external_callers.dot` | facade 표면 vs deep import · 미선언 의존 (빨간 점선=스멜) |

**DOT 공통 스타일 (일관성 유지)**:
```dot
graph [fontname="Segoe UI", fontsize=11, bgcolor="#fafbfc", nodesep=0.35, ranksep=0.8, pad=0.25];
node  [fontname="Segoe UI", fontsize=10, shape=box, style="rounded,filled"];
edge  [fontname="Segoe UI", fontsize=9];
```
**색 규약**:
- 코어 모델: `#cfe8ff` (파랑)
- Legacy / deprecated 영역: `#ffe0b0` (앰버)
- Public API 노출: `#dcfce7` (녹색)
- Deep import / 스멜: `#fecaca` (빨강)
- 옛 판 변환(예: 전략 문서 1.0 → 1.1 올리기): `#fde68a` (노랑)
- 지금 판 변환: `#fed7aa` (주황)
- 부속 모듈: `#ffd0d0` (분홍) / `#c7f3d3` (민트)

**엣지 규약**:
- solid = 모듈 수준 import / 기본 흐름
- `style=dashed` = lazy import / 조건부 / 런타임 디스패치
- `style=dotted, arrowhead=empty` = facade 파일의 re-export(`__all__`)
- `color="#dc2626", style=dashed` = deep import 스멜

### Step 4 · DOT → SVG 렌더

```bash
BASE="<분석을 시작한 checkout 의 절대 경로>/.local/analysis/<feature>"
for f in "$BASE"/dot/*.dot; do
  name=$(basename "$f" .dot)
  dot -Tsvg "$f" -o "$BASE/svg/${name}.svg" || exit 1
done
```
모두 OK 여야 함. 실패 시 오류 메시지 확인 (흔한 원인: HTML 라벨에 `<tt>`·`<kbd>` 등 미지원 태그).

### Step 5 · `index.html` 뷰어 생성

단일 HTML, 오프라인에서 Chrome 더블클릭으로 열림. 좌측 고정 사이드바 네비 + 메인 카드 섹션.

**필수 섹션 순서**:
1. 개요 · 다이어그램 표기 규칙 (색/엣지 규약 표)
2. 각 DOT 를 `<section>` 으로 — `<object type="image/svg+xml" data="svg/XX.svg">` + `Open SVG fullscreen` 링크 + `View .dot source` 링크
3. 구현별 기능 매트릭스 (같은 port 의 adapter 가 여럿일 때 — 예: `equity_mock` 과 `equity_duckdb` 가 답하는 필드 · 실패 사유)
4. Public API 사용 현황 표 (노출 여부 × 외부 사용처)
5. 페인포인트 (심각도 HIGH/MED/LOW 색분류, file:line 근거 포함)
6. 레이어링 관찰 (backend 는 `adapters → application → domain` · `bootstrap` 조립 기준, frontend 를 볼 때는 FSD `app → pages → widgets → features → entities → shared` 기준으로 현재 깨진 경로들)
7. 리팩토링 힌트 (가볍게, 2-6개 후보)

**데이터 밀도 우선**: 표는 최소 3열 이상 (이름 · 위치 · 특이사항), 페인포인트는 file:line 필수, "관찰했지만 확인 못 한 것" 은 "한계" 섹션에 따로 명시.

**HTML 최소 스타일**:
- `display: grid; grid-template-columns: 260px 1fr;` 레이아웃
- 섹션 카드: `border-radius: 10px; padding: 1.1rem 1.25rem;`
- 페인포인트 리스트는 `border-left: 4px solid` 로 심각도 색 표시 (HIGH=#dc2626, MED=#d97706, LOW=#059669)
- SVG 영역: `overflow: auto; max-width: 100%;` 로 큰 그림 자연 스크롤
- 모바일 대응: `@media (max-width: 900px)` 에서 grid 해제

**검증**: Python `html.parser` 로 태그 밸런스 체크 (stack 빈 상태, errors 0). SVG 참조가 실제 파일로 존재하는지 확인.

### Step 6 · `README.md` 생성

`analysis/` 폴더의 README.md 로 짧게 — "어떻게 여는지 + 포함된 것 + DOT 수정 후 재렌더 커맨드 + 한계"만. 여는 법을 찾으려고 스크롤하지 않아도 되는 분량.

### Step 7 · 크롬에서 열기 제안

```bash
# Windows
start "" "<absolute path to index.html>"
# macOS
open "<absolute path to index.html>"
# Linux
xdg-open "<absolute path to index.html>"
```
사용자가 원할 때만 실행. 자동 실행 금지.

## 페인포인트 분류 스키마

각 항목은 아래 틀로 작성:
- **ID**: `P-NN`
- **심각도**: HIGH / MED / LOW
- **제목**: 한 줄 요약 (한글 가능)
- **본문**: 증거 (`file:line` 필수) + 왜 문제인지

**심각도 기준**:
- HIGH: 제품 코드 / facade · HTTP 계약에 영향, 또는 결과 수치를 틀리게 할 수 있는 것(look-ahead · 규칙 복제), 리팩토링 전에 풀어야 할 선결 조건
- MED: 유지보수성·안정성 저하, 확장 시 걸림돌
- LOW: 쌓이면 나쁘지만 당장은 무해한 냄새

## 성공 기준

- `.local/analysis/<feature>/index.html` 이 Chrome 에서 오프라인 더블클릭으로 열리고, 모든 SVG 가 표시됨
- DOT 파일 전부 `dot -Tsvg` 로 재생성 가능
- 페인포인트는 `file:line` 근거가 있는 것만 싣는다 — 개수를 채우려고 근거 없는 항목을 만들지 않는다(근거 있는 것이 없으면 "없음"이 정답)
- 외부 호출자 맵에서 "public API 표면" vs "deep import" 가 구분되어 있음
- HTML 태그 밸런스 검증 통과 (자동)

## 피할 것 (함정)

- **DOT HTML 라벨에서 `<tt>`, `<kbd>` 등 Graphviz 미지원 태그 쓰지 말기** → 렌더 실패. `<font>`, `<b>`, `<i>`, `<br/>`, table/tr/td 만 안전.
- 다른 작업의 파일을 덮어쓰지 않는다. 분석 입력과 출력 위치를 구분하고 격리가 필요하면 전용 worktree를 사용한다.
- **SVG 사전 렌더 안 하고 viz.js CDN 으로만 넘기지 말기** → 오프라인에서 안 열림. Graphviz 있으면 사전 렌더가 정답.
- **bash `cd` 뒤에 절대 경로 변수 만들어 쓰기** → Windows/bash 상호작용에서 `cd` 세션이 깨지면 상대경로가 터짐. `BASE=` 변수로 절대 경로 유지.
- **에이전트에 "main 워크트리 경로" 주지 말기** → 반드시 분석용 워크트리의 절대 경로를 주고 "read-only" 명시.
- **리팩토링 제안에 너무 강하게 기울지 말기** → 목적은 "구조 파악". 제안은 "관찰 → 자연스러운 이동" 수준의 후보 제시까지.
- **"9종 채우기" 에 매달리지 말기** → 모듈 특성에 맞게 다이어그램을 빼거나 추가. 데이터 밀도가 기준.

## 출력 구조 (기본)

```
.local/analysis/<feature>/
├── index.html          단일 진입 뷰어
├── README.md           안내
├── dot/
│   ├── 01_package_deps.dot
│   ├── 02_class_hierarchy.dot
│   ├── ...
│   └── 09_external_callers.dot
└── svg/
    └── <동일 파일명>.svg
```

## 실제 모델에서 작성

과거 프로젝트의 전체 분석 산출물을 스킬 예제로 복사하지 않는다. 대상 코드·확정 spec·현재 문서에서 실제 모듈과 관계를 확인해 다이어그램을 만든다. 예제에 있던 클래스·관계·경로를 현재 구조처럼 재사용하지 않는다.

이 스킬은 한 모듈의 의존성·클래스·호출 흐름을 Graphviz로 깊게 분석한다. PR 본문의 구조 다이어그램(이 PR이 바꾼 범위만, frontend · backend · database 경계를 나눈 Mermaid)과 데이터 ERD(`erDiagram`)를 대체하지 않는다 — 둘은 pr 의 PR 본문 형식 작성 기준을 따른다. 이 스킬의 분석 결과를 PR 구조 다이어그램의 근거로 쓸 수는 있다.

산출물을 저장소에 남기자는 요청이 오면 위치는 `docs/AGENTS.md` 의 위치 표와 사용자 요청으로 정한다. 대상 코드가 아직 없으면 경로를 만들어 존재하는 것처럼 분석하지 않는다.
