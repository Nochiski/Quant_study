# Quant_study — 공통 에이전트 규칙

## 현재 상태와 작업 영역

이 저장소는 한국 주식 퀀트 연구·백테스트·모의 운용 모노레포다. 앱마다 코드·의존성·lockfile 을 자기 폴더에 두고, PR 게이트는 루트 `.github/workflows/ci.yml`(job `backend` · `frontend` · `browser-e2e`)이고, `lang2-plan.yml` 은 닫힌 lang2 계획의 집계 파일이 바뀔 때만 돈다. 앱 명령은 해당 앱 폴더에서 실행한다. 워크플로 파일이 있다고 원격 실행이 성공했다고 보지 않는다.

| 경로 | 역할 | 작업 규칙 |
|---|---|---|
| `backend/` | Strategy Workbench API(`strategy_workbench`, 헥사고날) · 실행 커널(`backtest_engine`, `rust/backtest_core`) | [backend/AGENTS.md](backend/AGENTS.md) |
| `frontend/` | Strategy Workbench 웹(React · Vite · FSD) · Playwright e2e | [frontend/AGENTS.md](frontend/AGENTS.md) |
| `database/` | 서버에 배포되는 일일 파이프라인(원장 → stage → equity → factor_inputs → model → deliver) | [database/AGENTS.md](database/AGENTS.md) |
| `docs/` | 유저 스토리 하네스 · 기획 패키지 · 매뉴얼 · 공통 개발 규칙 · 기여 규칙 | [docs/AGENTS.md](docs/AGENTS.md) |
| `design-system/` | Strategy Workbench 디자인 기준(`strategy-workbench/MASTER.md`) | 프론트 ui-quality 규칙 |
| 루트 `GLOSSARY.md` | 도메인 용어집 — 같은 개념은 표기 하나, 「피할 말」 | [domain-modeling](.agents/skills/domain-modeling/SKILL.md) |
| `.agents/skills/` | 저장소 공용 에이전트 스킬 | 개인 설정 · 자격증명 제외 |
| 루트 `pyproject.toml` · `package.json` · `tools/` | `uv run dev`(백엔드 · 프론트 dev 서버를 함께 띄움) · `uv run server` · CI 검사기(`tools/quant_study_dev`) | 앱 의존성을 두지 않음 |
| `workspace/<이름>/` | 개인 작업 공간 | 남의 폴더는 건드리지 않음 |
| 각 폴더의 `CLAUDE.md` | 같은 폴더의 `AGENTS.md` import | 정책 본문은 `AGENTS.md`에서만 수정 |
| `.local/` | 진행 중 spec(`specs/`), 선택적인 로컬 실행 플랜 · 리뷰 패키지 · 판정 대장(`plans/`), 스킬 산출물(`analysis/` · `canvas/`) | 커밋하지 않음 — 남길 것은 테스트 · 게이트 · 현재 문서 · PR 본문으로 옮김 |

## 편집 전 읽을 것과 적용 범위

### 규칙 관리 원칙 — Codex · Claude 공통

- **공통 정책은 루트 `AGENTS.md`, 앱 정책은 앱 `AGENTS.md`가 정본이다. 모듈 `AGENTS.md`에는 그 모듈을 작업하다 실제로 나온 실수의 레슨만 둔다**([모듈 문서 규칙](docs/contributing/module-docs.md)). 긴 상세 규칙은 `docs/development/`(여러 앱 공통) · `<앱>/docs/development/`(앱 전용)로 분리하고 `AGENTS.md`에는 읽기 진입점과 적용 범위만 둔다 — 같은 원문을 여러 위치에 복제하지 않는다.
- **이 저장소에는 `.claude/` 폴더를 두지 않는다.** 양쪽 도구에 필요한 규칙을 특정 도구의 자동 로더(`.claude/rules` 의 `paths` 주입 등)에만 두지 않는다. `CLAUDE.md`는 같은 폴더의 `AGENTS.md`를 import하는 진입점으로만 두고, 도구별 규칙 본문 · 생성 복제본 · 경로별 주입 hook을 이중 관리하지 않는다. 개인 설정은 각자 사용자 홈의 도구 설정에 둔다.
- **공용 스킬의 정본은 `.agents/skills/` 한 곳이다.** Codex · Claude 모두 같은 스킬 이름과 본문을 쓰고, 도구 전용 커맨드나 같은 동작의 별칭(`.claude/commands` 등)을 추가하지 않는다.
- 규칙 변경 시 루트 시작 · 앱 시작에서 같은 정본으로 도달하는지 확인한다. 실제 읽은 규칙과 검증하지 못한 범위를 구분하고, 중요한 계약은 코드 · CI 에서도 검증한다.

1. 편집하거나 리뷰하기 전에, 대상 파일(리뷰면 바뀐 파일)마다 그 폴더부터 저장소 루트까지 있는 `AGENTS.md`(이 파일 · 앱 · 모듈 레슨)를 대화에 없으면 직접 읽는다. 이미 대화에 있으면 다시 읽지 않는다. Claude Code 는 대상 파일을 열면 그 경로의 `CLAUDE.md`(→ `AGENTS.md`)가 자동으로 들어온다(새 파일이면 그 폴더의 기존 파일을 연다).
2. 자동으로 들어오지 않는 경우 — Codex(저장소 루트에서 시작하면 이 파일만 들어온다), 지침 없이 시작한 서브에이전트, 파일을 열지 않고 diff 만 보는 리뷰 — 는 대상 경로의 상위 폴더마다 `AGENTS.md`가 있는지 보고(`git ls-files`) 읽는다.
3. 코드 작업 전 아래 「여러 앱 공통 개발 규칙」 표와 앱 `AGENTS.md`의 상세 개발 규칙 표에서 「적용 내용」이 작업과 겹치는 문서를 읽는다. 겹치는지 판단할 수 없으면 읽고, 표에 없는 새 문서가 있으면 그것도 확인한다. 반대 앱 규칙은 그 앱에도 영향이 있을 때 읽는다.
4. 리뷰는 [리뷰 정책](docs/contributing/review-policy.md), 사용자 동작을 바꾸는 작업은 [유저 스토리 하네스](docs/contributing/user-story-harness.md), 모듈 README · AGENTS 작성은 [모듈 문서 규칙](docs/contributing/module-docs.md)을 읽는다. spec · 기획 작업은 `docs/` 의 AGENTS.md 를 읽는다.
5. 두 앱을 함께 바꾸는 작업은 양쪽 규칙과 공통 계약을 모두 읽는다. 문서의 관련 경로 표시는 읽기 범위를 설명하며 자동 glob 주입 기능이 아니다.

하위 규칙은 공통 게이트 · 안전 규칙을 완화하지 않는다. 서로 양립할 수 없는 지침은 임의로 우회하지 말고 충돌 위치와 영향을 알린다.

### 여러 앱 공통 개발 규칙

| 문서 | 적용 범위 | 적용 내용 |
|---|---|---|
| [code-style](docs/development/code-style.md) | 모든 `*.py`(「주석」 절은 모든 소스 주석) | 주석(새로 쓰는 주석 · 기존 주석 정리 · 억제), 기존 헬퍼 재사용, 기능 / 정리 커밋 분리, ruff · pyright 게이트, ignore 사유, 네이밍 |
| [python](docs/development/python.md) | 모든 `*.py` · `pyproject.toml` | 성공 / 실패는 튜플 대신 Result 값 타입으로 |
| [error-messages](docs/development/error-messages.md) | 모든 `*.py` | 예외 · 로그의 재현 컨텍스트, 사용자 대면 문장의 언어, 보안 마스킹 |
| [testing](docs/development/testing.md) | `backend/` · `database/` · `tools/` 의 Python, `backend/rust/` | 테스트를 언제 쓰나 · 어떻게 쓰나 · 언제 지우나, real > fake > mock, 산출물 단언 금지, 런타임 상태 경로 격리 |
| [strategy-workbench-sot](docs/development/strategy-workbench-sot.md) | `backend/` · `frontend/` · `database/src/equity/` · 관련 기획 | 사실은 한 곳만 소유, owner 는 코드(docstring · import)로 드러냄, 금지 목록 |
| [holdout-window](docs/development/holdout-window.md) | `backend/` · `database/` · `docs/` | 홀드아웃은 실험이 관리 — 앱에 날짜 관문을 넣지 않음, IS · OOS · 홀드아웃 용어 |

## 공용 스킬 선택

- **「UI 리뷰해줘」, 「화면 리뷰」, 「UX 검토」, 「접근성 봐줘」 요청에는 [ui-ux-pro-max](.agents/skills/ui-ux-pro-max/SKILL.md)를 우선 사용한다.** 코드 리뷰에 UI 품질 검토도 포함되면 `review-code`와 함께 적용한다.
- **PR을 올리기 직전에는 [pre-pr-review](.agents/skills/pre-pr-review/SKILL.md)로 최종 diff를 로컬 리뷰한다**(SoT · 책임 분리, 잠재 버그, 영향 범위). CI 에는 자동 코드 리뷰를 두지 않는다.
- 일반 코드 리뷰는 [review-code](.agents/skills/review-code/SKILL.md), 구조 시각화는 [module-map](.agents/skills/module-map/SKILL.md), 설계 후보 비교 자료는 [discussion-canvas](.agents/skills/discussion-canvas/SKILL.md)를 사용한다.
- 기획 인터뷰 · spec 작성 · 유저 스토리 정리(「spec 써줘」, 「유저스토리 정리」, 「기획 인터뷰」), 구현 전 「spec 리뷰」, 계획 · 설계 결정을 끝까지 묻기(「grill me」, 「따져 봐」)는 [grill-me](.agents/skills/grill-me/SKILL.md)를 사용한다. 용어 정리 · 이름 짓기 · 용어집 편집은 domain-modeling 을 사용한다.
- 구조 개선 후보 찾기(「아키텍처 개선」, 「구조 개선 후보」)는 [improve-codebase-architecture](.agents/skills/improve-codebase-architecture/SKILL.md), 모듈 인터페이스 · seam 설계는 [codebase-design](.agents/skills/codebase-design/SKILL.md)을 사용한다.
- PR 작성은 [pr](.agents/skills/pr/SKILL.md)(PR 본문 형식의 정본), 기존 PR 본문 정리는 [editing-pr](.agents/skills/editing-pr/SKILL.md), 이슈 작성은 [issue](.agents/skills/issue/SKILL.md)(결함 보고 4요소 형식의 정본)를 사용한다. 외부 생성 · 수정은 실제 사용자 요청 범위를 따른다.
- 주석 정리(「주석 정리」, 「no-comments」)는 [no-comments](.agents/skills/no-comments/SKILL.md), 같은 지적이 반복되는 실수를 구조로 막기(「correct」, 「같은 실수 못 하게」)는 [correct](.agents/skills/correct/SKILL.md), 「왜 이렇게 만들었어」는 [why](.agents/skills/why/SKILL.md), 작은 diff 가 다른 곳에서 깨뜨릴 것 찾기(「blast radius」, 「이거 뭐 깨져?」)는 [blast-radius](.agents/skills/blast-radius/SKILL.md)를 사용한다. 기술 문서 · README 를 쓰거나 다듬어 달라는 요청(「technical-writing」, 「unslop」, 「문서 다듬어」)에는 [technical-writing](.agents/skills/technical-writing/SKILL.md)과 [unslop](.agents/skills/unslop/SKILL.md)을 사용한다.
- 원칙 이름으로 지시받거나(「더하기 전에 빼기로 가」) 설계 · 리팩터 · 디버깅 · 검증을 시작할 때는 [principles](.agents/skills/principles/SKILL.md) 목차에서 「적용할 때」가 겹치는 원칙을 읽는다.
- 외부 출처에서 가져온 위 스킬들([고지](.agents/skills/THIRD-PARTY-NOTICES.md))이 저장소 규칙 — code-style 의 주석 · TODO · ignore 사유, 협업 언어, `AGENTS.md` · spec 템플릿 · PR 본문 형식 — 과 다르면 저장소 규칙을 따른다.
- 이 저장소에는 Claude 전용 스킬 자동 등록 폴더가 없다. Claude 는 `CLAUDE.md → AGENTS.md → 해당 SKILL.md`로 읽고 수행하며, `/스킬명` 메뉴 등록을 보장한다고 안내하지 않는다. 스킬의 로컬 스크립트 · 데이터는 저장소에 포함된 경로를 쓰고 개인 홈 경로에 의존하지 않는다.

## 협업 언어

이 절이 저장소 협업 언어의 정본이다.

- 기본 응답은 한국어로 한다. 실제 파일 · 설정 · 검증 결과를 확인해 설명한다.
- 새로 작성하거나 수정하는 코드 주석, TODO, lint / type ignore 사유는 한글로 작성한다.
- GitHub Issue 의 제목 · 본문 · 댓글과 PR 의 제목 · 본문 · 리뷰 댓글은 한글로 작성한다.
- 식별자, 공개 API 필드명, 프로토콜 용어, 라이브러리 · 제품 고유명처럼 번역하면 계약이 달라지는 문자열은 원문을 유지하고 설명만 한글로 쓴다.
- 기존 영문 주석을 범위 밖에서 일괄 번역하지 않는다. 해당 코드를 수정할 때 한글로 정리한다. 가리키는 경로만 바꾼 주석 줄은 수정으로 보지 않는다.
- 커밋 메시지는 `type(scope): 한글 요약 (#이슈·리뷰 항목)` 형식으로 쓴다(예: `fix(equity_duckdb): … (#245 리뷰 P3-4)`).
- 제품이 사용자에게 보이는 문장(진단 · 경고 메시지)의 언어는 협업 언어가 아니라 제품 계약이다. [error-messages](docs/development/error-messages.md)의 「사용자 대면 문장과 내부 메시지의 언어」 절을 따른다.

## 공통 작업 원칙

- **도메인 개념은 루트 [GLOSSARY.md](GLOSSARY.md)의 표기로 쓰고 「피할 말」을 쓰지 않는다** — 화면 문구 · 문서 · 주석 · 이슈 · PR · 커밋 · 새 식별자 이름 모두. 용어집에 없는 개념에 새 말을 지어야 하면 이미 쓰는 말이 없는지 먼저 찾는다.
- 기능 변경과 이동 · 포맷 · 리네이밍 · 대규모 정리를 분리한다. 변경 범위 밖에 포매터를 적용하지 않는다.
- 구현 · 리뷰 전 관련 도메인의 **기존 코드 전체에서 SoT를 먼저 찾는다.** 기존 스키마 · 상수 · 헬퍼 · 상태 소유자 · 읽기 / 쓰기 사용처를 검색하고, PR base 의 구현 · 이동 전 경로까지 확인한다. 확인한 정본을 재사용하며 새 사본 · 파생 상태 · 우회 경로가 만드는 불일치와 책임 경계를 검토한다. 정본을 확정하지 못했으면 추측 대신 그 한계를 명시한다.
- 증상이 아니라 근본 원인을 고친다. 새 라이브러리를 들이기 전에 기존 의존성의 대안을 먼저 찾는다.
- 숫자 · 기간 · 비용처럼 결과를 바꾸는 값은 보수적으로 고른다. 백테스트에서 조용한 값 대체(결측을 0 · 직전 값으로 채우기), look-ahead(공개일 · lag 무시), 당시 유니버스 누락은 성과 왜곡으로 직결된다.
- 규칙 변경이 작업 목적에 포함될 때만 `AGENTS.md`와 상세 개발 문서를 수정한다. 다른 작업을 통과시키기 위해 게이트를 바꾸지 않는다.
- `.venv`, `node_modules`, 캐시, 로그, 원장 · 시세 데이터(`*.csv` · `*.parquet` 등, 손계산 fixture 예외는 `.gitignore`), 런타임 상태(`backend/.local/`), 개인 설정 · MCP 자격증명 · API 토큰 · 키를 커밋하지 않는다. 공개 저장소라 서버 주소 · 홈 경로 · 계정명을 넣지 않는다(테스트는 `203.0.113.x` 문서용 주소를 쓴다).
- 새 checkout(워크트리)에서는 다른 checkout 의 `.venv` · `node_modules` 를 빌려 실행하지 않는다 — 백엔드는 editable 설치라 그 checkout 의 코드가 import 된다. 백엔드 준비는 [backend/AGENTS.md](backend/AGENTS.md)의 검증 명령을 따른다.

## 계약과 검증

- 기능 · 공용 API · 스키마 변경은 관련 spec 을 먼저 확정한다. spec 의 범위 제외 항목을 구현하지 않는다. hotfix 는 사후 spec 을 허용한다.
- 사용자 동작을 바꾸는 PR 은 같은 PR 에서 유저 스토리 · 수용 기준 · e2e 태그를 갱신한다([유저 스토리 하네스](docs/contributing/user-story-harness.md)). 구현 전 main 또는 스택 base 에서 관련 e2e 기준선을 기록한다.
- 기존 실패 · 환경 실패와 새 회귀를 구분한다. 계약 변경과 영향받는 테스트 · 문서를 함께 갱신한다. 검증하지 못한 항목은 명시한다.
- `backend/openapi.json` 과 프론트 생성 SDK(`frontend/src/shared/api/generated/`)는 커밋되는 생성물이다. API 계약을 바꾸면 `frontend/` 에서 `npm run api:generate` 로 둘 다 다시 만들어 같은 PR 에 넣는다(CI 가 `git diff --exit-code` 로 본다). 생성물을 손으로 고치지 않는다.
- 백엔드 ruff · pyright · pytest · cargo(fmt · clippy · test), 프론트 typecheck · lint · test · build, e2e 기준을 유지한다. 게이트는 PR diff 가 아니라 전체 범위다. 커버리지는 머지 기준이 아니다 — 테스트는 testing 문서의 작성 · 삭제 기준으로 판단한다. 기준 하향 · 실패 테스트의 삭제 · 불필요한 skip · 사유 없는 lint / type 억제로 우회하지 않는다.
- CI · lockfile · 공유 계약 · 에이전트 규칙 변경은 영향받는 앱까지 검증한다. CI 성공만으로 실행되지 않은 e2e 가 통과했다고 보고하지 않는다.
- 실행 플랜 작성 · 존재 · 커밋이나 spec / plan 파일명 일치를 구현 선행 조건으로 요구하지 않는다(예외: `database/` 는 자기 플랜 관례를 따른다). 계약은 코드 · 테스트 · 게이트가 지키게 하고, 결정 · 검증 결과는 PR 본문에 남긴다.

### Spec 인터뷰와 PR 작성

- **요구사항 · 제약사항 · 설계 대안과 선택 이유 · 위험 · 수용 기준 · 데이터 관계는 spec 인터뷰에서 확인한다. PR 작성을 위한 별도 문답 절차를 반복하지 않는다.** **spec 은 저장소 루트 `.local/specs/` 에 로컬로 두고 커밋하지 않는다 — 지금 동작의 정본은 코드 · 테스트 · 게이트이고, 스토리는 `docs/product/user-stories/` 로, 설계 결정 · 대안 · 범위 제외는 PR 본문으로 옮긴다**(`docs/` 의 AGENTS.md 「저장과 변경」).
- **PR 은 확정된 spec 인터뷰 결과, 최종 diff, 실제 검증 결과에서 작성한다.** 중간 커밋 일지를 나열하거나 제약 · 선택 이유 · 테스트 결과를 추측해서 채우지 않는다.
- **데이터 · 계약 · 상태에 닿는 PR 본문에는 관련 ERD 를 Mermaid `erDiagram` 으로, 코드의 의존 · 책임이 바뀌는 PR 본문에는 구조 다이어그램을 Mermaid `classDiagram` 으로 직접 표시한다. 대상이 아니면 「해당 없음 — 사유」 한 줄을 쓴다.** 판정표와 작성 기준의 정본은 `pr` 스킬의 PR 본문 형식이다.

## Git 과 리뷰

- 작업 전 현재 브랜치와 작업 트리 상태를 확인한다. 기존 변경을 덮어쓰지 않는다. 다른 세션과 공유하는 stash 를 이름 없이 쓰지 않는다.
- 작업 브랜치는 `<type>/<내용>`(소문자 kebab-case, 예: `fix/…` · `feat/…` · `docs/…`)으로 만든다. 사용자 이름 같은 개인 접두어를 붙이지 않는다 — 대소문자를 구분하지 않는 Windows 파일시스템에서 대소문자만 다른 접두어의 ref 가 한 폴더로 겹쳐 packed-refs 를 다시 쓸 때 브랜치 이름이 바뀔 수 있다. PR base · 스택 PR · 머지 조건은 [리뷰 정책](docs/contributing/review-policy.md) 「PR base 와 머지 조건」이 정본이다.
- 브랜치 보호가 없어 `gh pr merge --auto` 는 CI 전에 바로 머지된다. 쓰지 않는다 — checks 를 확인한 뒤 일반 머지한다.
- push 와 force push 는 사용자가 승인한 범위에서만 실행한다. rebase 충돌이나 commit skip 이 발생하면 중단하고 해결 방향을 확인한다. 변경을 자동으로 버리지 않는다.
- 리뷰 결함은 결함 보고 4요소(상황 · 인풋 · 에러 위치 · 위험성 — `issue` 스킬의 결함 보고 형식)로 설명한다. 기존 부채를 새 위반으로 오인하지 않는다. 리뷰 thread 처리는 실제 수정 · 검증과 일치해야 한다.
- 원격 저장소 설정 · 배포 · 권한 변경은 사용자가 그 작업을 요청했을 때만 한다. 서버 배포는 [database/AGENTS.md](database/AGENTS.md)의 절차만 따른다.
