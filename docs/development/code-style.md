# Code Generation & Edits

- **기존 SoT / 헬퍼 먼저 찾기 (필수)**: 파일명, 경로 빌더, 네이밍 규칙, 파일 IO, 디렉토리 구조, 식별자 포맷, 지표 계산식 같은 cross-cutting concern 은 새로 작성하기 전에 **반드시 grep 으로 기존 헬퍼/SoT 를 먼저 탐색**한다. 있으면 그것을 import 해서 사용한다. 없는 경우에만 신규 작성하되, 여러 곳에서 쓰이면 공용 모듈에 둔다. 같은 리터럴/규칙(수수료율, 거래일 캘린더, 리샘플링 규칙 등)을 두 파일 이상에 산발하면 한쪽 변경 시 다른쪽이 stale 되는 silent breakage. 의심나면 검색 후 결과를 PR description 에 명시.
- 기존 패턴/구조/의존성 최우선
- **기능/cleanup 분리 원칙** (구 "최소 diff"): 코드를 깨끗하게 만드는 정리(리팩토링·리네이밍·죽은 코드 삭제)는 환영 — 단 **동작 변경과 같은 커밋에 섞지 않는다**
  - 기능 PR 내 소규모 정리 → 별도 `refactor`/`chore` 커밋으로 분리, 동작 불변을 테스트로 확인
  - 대규모 정리(파일 다수, legacy lint 부채 대상화) → 별도 PR
  - 포매터 전체 적용(`ruff format .`)은 금지 — 리뷰 가능한 diff를 파묻는다. 정리는 의도적·국소적으로
- 새 라이브러리 추가 금지 → 기존 의존성 대안 먼저 제시
- 아키텍처 패턴 제안 전: **근본 원인 해결 방법 우선** 제시
- 커밋 전 테스트 통과 필수
  - **기존 실패(baseline) 처리**: main에서 이미 실패하던 테스트는 게이트에서 제외. (1) 내 변경과 관련된 테스트는 통과 필수, (2) 기존 실패 여부는 **격리 재실행 우선**(해당 테스트 파일만 단독 실행 — 내 변경과 무관 영역이면 충분), main 직접 대조가 필요하면 작업 트리를 건드리는 stash/checkout 대신 `git worktree add`로 별도 트리 생성 후 확인(worktree는 가상환경 미공유 — 의존성 설치 먼저), 확인 결과를 PR body에 명시, (3) **새로 깨진 테스트만 blocker**. 기존 실패를 고치겠다고 범위 밖 파일을 같은 커밋에서 수정하지 말 것 — 고치려면 별도 커밋/PR로 분리(기능/cleanup 분리 원칙)
- 커밋 전 lint / type check 0 오류 필수. CI(`.github/workflows/ci.yml`)는 PR diff가 아니라 **전체**를
  검사하므로 로컬도 같은 범위로 돌린다. 명령(backend ruff · pyright, 저장소 루트 `tools/` 의 ruff · pyright)은
  `backend/AGENTS.md` 「검증 명령과 기준」이 정본이다.
  - backend pyright 범위는 `backend/pyproject.toml`의 `[tool.pyright] include`다.
  - 기존 오류를 grandfather하는 diff 기준 게이트는 없다. 오류가 나면 같은 PR에서 고치거나 사유를
    단 라인별 ignore를 둔다(허용 범위는 아래 「주석」 「억제」).
- 로컬 환경은 CI와 같은 extra로 맞춘다(sync · maturin 명령은 `backend/AGENTS.md` 「검증 명령과 기준」, `uv run dev`는 코어가
  없거나 현재 Rust 소스보다 오래됐으면 Rust 확장 빌드를 자동으로 한다). extra가 빠지면 pyright가 없는 모듈을
  오류로 보고한다. 오래된 확장은 엔진이 `CoreUnavailable`로 거절하므로 Rust 소스를 바꾼 뒤에는 다시
  빌드한다.
- lint 룰 무시 시 reason 코멘트 의무:
  - ruff: `# noqa: F401  # reason: ...`
  - pyright: `# pyright: ignore[reportOptionalMemberAccess]  # reason: ...`
  - reason 없는 ignore 금지 — 다음 사람이 왜 껐는지 알아야 함
- `[tool.pyright]` / `[tool.ruff]` 설정 변경(룰 켜기/끄기, 모드 변경, exclude 추가)은 **사용자 확인 필수**
- 신규/수정 함수에는 타입 힌트 필수 (args + return)
- 프로덕션 코드에서 `assert` 금지 — 명시적 예외(`ValueError`/`RuntimeError`/`TypeError`) 사용. `tests/`는 pytest 표준이므로 예외
- 공용 API 함수/클래스에 docstring 권장 (Args/Returns/Raises) — 무엇이 공개 계약인지는 아래 「주석」 절
- 산출물(백테스트 결과, 리포트 파일 등)의 존재/내용을 단언하는 테스트 작성 금지 — 상세: `docs/development/testing.md`

## 주석

저장소의 모든 소스 주석(Python · TS/JS · Rust · 셸 · CI 워크플로 · 설정 파일)에 적용한다. no-comments 스킬의 keep-list · 범위 · 모든 단계보다 이 절이 우선한다.

새로 쓰는 주석과 기존 주석은 기준이 다르다. 판정은 base(PR 이면 그 base, 「주석 정리」 요청이면 `main`)와 비교한다 — base 에 같은 내용이 없던 주석이 「새로 쓰는 주석」이고, 나머지는 「기존 주석」이다. 코드를 옮기거나 들여쓰기만 바뀌어 diff 의 `+` 줄이 된 주석, 한글로 옮긴 주석, 가리키는 경로만 바꾼 주석은 기존 주석이다.

- **적용 범위**: PR 직전에 no-comments 를 그 PR diff 에 돌린다(pre-pr-review Step 0). diff 를 받으면 고친 함수 · 블록 안의 주석만, 「주석 정리」 요청으로 파일을 받으면 그 파일 전체를 본다. 가리키는 경로만 바꾼 주석 줄은 정리 대상이 아니다. 범위 밖 주석 정리는 별도 커밋 · PR 로 한다(위 기능 / cleanup 분리 원칙).
- 생성물(`frontend/src/shared/api/generated/**`, `backend/openapi.json`)의 주석은 손대지 않는다. 그 원본(OpenAPI 로 나가는 docstring)을 고치면 루트 `AGENTS.md` 「계약과 검증」대로 다시 생성한다.

### 새로 쓰는 주석

- **기본은 이름 · 타입 · 테스트로 설명한다.** 새로 쓰는 주석은 아래 중 하나여야 한다:
  - 라이선스 · 저작권 헤더(들여온 코드의 고지)
  - 우리가 못 바꾸는 외부 제약 때문에 생긴 동작 — 법령 · 세제 · 거래소 규정, 브로커 API(키움 등) · 데이터 벤더 · OS(Windows 경로 · 프로세스 · 인코딩) · 라이브러리 버그 회피. 외부 출처(법령 번호 · 공지 URL)를 함께 적어도 된다
  - 공개 계약 docstring — OpenAPI 로 나가는 FastAPI 라우트 · 스키마 docstring, 다른 노드 · slice 가 쓰는 facade · port 의 Args/Returns/Raises, owner 모듈의 「무엇의 owner 인지」. 역할 한 줄과 타입이 말하지 못하는 단위 · 범위 · 실패만 쓴다
  - 모듈 docstring 의 책임 설명 — 그 모듈이 맡는 것 · 맡지 않는 것과 그렇게 나눈 이유(이 저장소의 관례). 파일 · 심볼 목록이나 사용처는 쓰지 않는다
  - 판본 상수(`*_VERSION`) 옆의 판본별 의미 이력 — 앱 문서가 이력 자리로 정한 곳(예: `database/README.md` 가 가리키는 `RULES_VERSION`)
  - 스크립트 · CLI 머리의 사용법 · 환경 변수 계약, 앱 문서가 규칙의 정본으로 지정한 모듈 머리 주석(예: `database/README.md` 가 가리키는 판정 모듈)
  - 소비자 쪽에서 owner 모듈을 가리키는 주석 — strategy-workbench-sot 「소유는 코드로 드러낸다」가 허락한 자리에서만
  - **출처 주석** — 코드만 읽어서는 알 수 없는 결정 · 규칙의 근거를 **커밋되어 열어 볼 수 있는 출처**로 가리키는 주석. 기준은 이 한 가지이고 아래는 예다: 이슈 · PR(`#123`), PR 에 남은 리뷰 항목(`#591 리뷰 P2-1`), 결정 장부(`N-xx`), 유저 스토리 ID(`US-SM-07`), 기획 패키지(`docs/planning/<initiative>/` — `research-to-trading S07 ②` · `lang2 P2-09`)와 database 플랜(`database/docs/plans/` 의 플랜 이름과 `T1.2`), 커밋된 spec(이름을 붙여 `run-worker spec D6`), 규칙 문서와 현재 명세의 절 · 결정 · 게이트 번호(`docs/development/error-messages.md` 「보안 예외」, `EQUITY_GATES §0-3` · `EQUITY_DESIGN §9 결정 8`). 번호가 여러 문서 · initiative 에서 겹치면 그 이름을 붙인다(GLOSSARY 의 「피할 말」도 따른다). 지난 기획 · spec 은 「왜 이렇게 됐나」의 근거로만 가리키고 지금 동작의 정본으로 인용하지 않는다(`docs/AGENTS.md`). 가리킨 문서를 옮기면 같은 PR 에서 인용도 고친다. 출처가 있어도 코드가 이미 말하는 내용이면 쓰지 않는다
  - 미룬 일의 `TODO(#123)`(그 이슈가 열려 있는 동안만 — 이번에 못 고친 놀라운 동작은 이슈 + `TODO(#)` 로 남긴다), 도구 지시(`# fmt: skip`, `# pragma: no cover - <사유>`), mock 이 real · fake 를 못 쓰는 이유(`# mock: …`, testing 「테스트 대역: real > fake > mock」), 억제의 사유와 단언 `@ts-expect-error` 의 사유(아래 「억제」), `Any` 를 쓴 이유(`# reason: …`, 아래 「Pyright 사용 룰」 2)
- **쓰지 않는 근거**: 열어 볼 수 없는 출처 — 커밋되지 않는 `.local/specs/` 의 번호, 어느 spec 인지 이름이 없는 `spec D6` — 와 번호 없이 과정을 늘어놓는 서사("기존 A였는데 B로 바꿈", "리뷰 반영"). 이력은 git · PR 이 보존한다.
- 설명이 필요한 놀라운 동작은 이름 변경 · 함수 추출 · 타입으로 먼저 고친다. 「지우지 마라」 · 「바꾸기 전에 상의」 류 제약은 테스트 · 게이트 · 타입으로 막는다.

### 기존 주석 정리

- **지우는 것은 아래뿐이다** — 그 밖의 기존 주석(이름 없는 옛 `spec Dn`, 모듈 docstring, 사용법 머리 주석, 판본 이력, 긴 설명 등)은 남긴다. 드는지 확실하지 않으면 남긴다:
  - 주석 처리된 죽은 코드
  - 번호 없는 TODO, 닫힌 이슈를 가리키는 TODO
  - 번호 없이 과정을 늘어놓는 서사
  - 바로 옆 코드 · 이름 · 타입이 이미 말하는 내용의 되풀이
  - 고친 코드와 맞지 않게 된 설명 — 고치거나 지운다
  - 아래 「억제」가 지우라고 한 억제와 그 사유
  - 사람이 승인해 테스트 · 게이트 · 타입으로 실제로 옮긴 제약 주석
- 「지우지 마라」 · 「바꾸기 전에 상의」 류 기존 제약 주석은 위 마지막 경우가 아니면 지우지 않는다. 테스트 · 게이트 · 타입으로 옮길 길을 제안한다.
- 기존 주석을 한글로 옮길 때(협업 언어) 그 안의 출처 · 근거 번호는 그대로 옮긴다.

### 억제

- **꼴**: Python `# noqa: <rule>  # reason: …` · `# pyright: ignore[<rule>]  # reason: …`(위 「lint 룰 무시 시 reason 코멘트 의무」, 아래 「Pyright 사용 룰」), TS `// eslint-disable-next-line <rule> -- 사유` · `// @ts-expect-error <사유>`, Rust `#[allow(<lint>, reason = "…")]`, 셸 `# shellcheck disable=SCxxxx  # reason: …`. `# type: ignore` 와 룰명 없는 `# pyright: ignore` 는 금지 꼴이다. 허용 꼴의 룰 이름은 억제를 빼고 그 검사를 돌려 나온 이름을 쓴다(pyright 룰 이름이지 mypy 코드 `attr-defined` 가 아니다). 타입 계약을 단언하는 테스트의 `@ts-expect-error` 는 억제가 아니라 단언이라 이 항목들을 따지지 않는다.
- **새 억제**: 사유를 단 허용 꼴로만 넣는다(위 「lint 룰 무시 시 reason 코멘트 의무」 — 사유를 단 라인별 억제는 둘 수 있다. 검사에서 꺼진 룰을 의도 표식으로 적는 `noqa: BLE001  # reason: …` · `pyright: ignore[reportPrivateUsage]  # reason: …` 같은 관례도 그대로다 — 꺼진 룰은 아래 정확성 · 안전 룰 목록에 들지 않는다). 아키텍처 게이트에는 새 위반을 억제로 통과시키지 않는다 — eslint `boundaries/*` 억제를 두지 않고, 새 위반을 아키텍처 게이트 테스트(`backend/tests/architecture/`)의 허용 목록에 넣지 않으며, owner · 방향을 다시 설계한다(허용 목록은 owner 선언 자리이지 위반을 통과시키는 자리가 아니다. 새 게이트가 기존 위반을 기준선으로 두면 그 기준선은 기존 것만 담고 줄어들기만 한다)(`frontend/docs/development/fsd.md`, `backend/docs/development/package-boundary.md`). 정확성 · 안전 룰 — 이 저장소에서는 pyright 의 타입 오류, TS 타입 오류(`@ts-expect-error`), eslint `react-hooks/*` 로 닫는다 — 를 우리 코드에서 끄는 새 억제는 우리가 못 바꾸는 외부 제약(위 외부 제약 항목 · 아래 「Pyright 사용 룰」 3의 stub 부재 최후 수단)이나 테스트가 대역을 주입하는 경우(testing 「테스트 대역: real > fake > mock」), 테스트가 타입이 막는 값(계약 밖 값 · wire 모양 · 생성 SDK 보다 새 값)을 일부러 넣어 거절 · 정규화 · 대체 동작을 검증하는 경우에만 두고, 그 밖이면 억제 대신 근본을 고친다. 허용되는 범주인데 사유가 없거나 금지 꼴로 썼으면 고칠 대상이지 지울 대상이 아니다 — 사유는 코드에서 확인할 수 있으면 달고 아니면 작성자에게 묻도록 보고하고, 금지 꼴은 허용 꼴로 바꿔 쓴다.
- **기존 억제**:
  - 쓸모없어진 억제(그 룰이 켜져 있고 그 파일을 검사하는 CI 단계에서 억제를 빼도 오류가 나지 않는 것)는 사유째 지운다. 판정은 억제를 빼고 그 검사를 다시 돌려 본다(ruff 는 `RUF100`, pyright 는 `reportUnnecessaryTypeIgnoreComment` 가 꺼져 있어 쓸모없어진 억제를 스스로 알리지 않는다). CI 가 그 파일을 검사하지 않으면(`database/` 의 ruff · pyright, 셸, `backend/reference/`, `workspace/`) 판정할 수 없으니 남긴다. 검사에서 꺼진 룰의 억제(`noqa: BLE001` 처럼)는 CI 에서 억제할 것이 없지만, 그 사유가 설계 근거인 경우가 많아 이 정리에서는 남긴다 — 꺼진 룰 억제를 한꺼번에 걷는 일은 설정 변경과 함께 별도로 한다(`[tool.ruff]` · `[tool.pyright]` 변경은 사용자 확인).
  - 사유가 없으면 「reason 없음」으로 보고한다. 사유를 코드 · 이력(git log · PR)에서 확인했을 때만 단다.
  - 금지 꼴은(쓸모없어진 것이 아니면 — 판정할 수 없으면 아닌 것으로 본다) 사유를 확인했으면 허용 꼴로 바꾸고, 확인하지 못하면 「금지 꼴 · reason 없음」으로 보고한다(그냥 지우면 오류가 다시 드러난다).
  - 위 세 항목은 정확성 · 안전 룰을 끄는 기존 억제에도 그대로 쓴다. 이 정리에서 하지 않는 것은 타입 · 코드를 고쳐 억제를 없애는 일뿐이다 — 그것은 근본 원인을 고치는 별도 커밋에서 하고, 위 「새 억제」의 허용 범주 밖인 기존 정확성 억제는 그 대상으로 보고한다.

## 협업 가독성 룰 (Clean Code)

- **변수명에 단위/기준 포함**: 수익률·기간·금액은 단위 접미사(`ret_pct`, `window_days`, `fee_bps`, `cash_krw`), 시계열은 기준 시점·주기 명시(`close_daily`, `ts_utc`, `ret_1d`). 단위/시간대 혼동은 백테스트 결과를 조용히 왜곡한다
- **놀람 최소화 (POLA)**: 함수는 이름이 약속한 것만 한다 — 숨은 부수효과 금지 (예: `get_prices()`가 내부에서 캐시 파일까지 덮어씀)
- **명령-조회 분리 (CQS)**: 상태를 바꾸는 메서드와 값을 읽는 메서드를 분리. 조회는 몇 번을 불러도 결과가 같아야 한다
- **pass-through 래퍼 금지**: 단순 위임만 하는 함수/클래스는 신규 작성 금지, 발견 시 제거 대상
- **죽은 코드 금지**: 주석 처리된 코드는 삭제한다 (이력은 git이 보존). TODO는 이슈번호 필수 — `# TODO(#123): ...`, 번호 없는 TODO 금지

## Pyright 사용 룰 (정공법 우선)

pyright 단독 type checker 기준 (mypy 미사용). 아래 우선순위로 타입 정공법을 지킨다.

### 1. `# type: ignore` 금지, `# pyright: ignore[<rule>]` 만 허용

- `# type: ignore`는 PEP 484 표준이라 mypy/pyright 둘 다 무시 — **어떤 룰을 끄는지 명시 안 됨**
- 항상 `# pyright: ignore[<룰명>]` 형태로 명시
- `# pyright: ignore` (룰명 없음)도 금지 — 적용 범위가 너무 넓어짐
- 반드시 `# reason: ...` 코멘트 동반

### 2. `Any` 강력 지양 — 대안 우선

`Any`는 type checker를 완전 무력화 → 타입 안전성 잃음. 다음 순서로 대안 시도.

| 의도 | 대안 |
|---|---|
| "어떤 값이든 받지만 내부에선 거의 안 씀" | `object` (가장 안전, 거의 모든 연산 차단) |
| "입력 타입 = 출력 타입" 보존이 필요한 제네릭 함수 | `TypeVar` |
| duck-typing 인터페이스 (메서드 시그니처만 맞으면 OK) | `Protocol` |
| 외부 dict-like JSON 응답 (데이터 API 등) | `dict[str, object]` 또는 `TypedDict` |
| `*args`/`**kwargs` 패스스루 wrapper | `*args: Any, **kwargs: Any` 허용 (단, reason 코멘트) |

`Any`를 정말 써야 하는 경우 `# reason:` 코멘트로 정당화 필수.

### 3. 외부 untyped 라이브러리 처리 우선순위

stub 없는 lib(데이터 벤더 SDK, 브로커 API 클라이언트, 일부 지표 라이브러리 등)은 pyright가 `reportUnknownMemberType` / `reportAttributeAccessIssue` / `reportCallIssue` 등을 쏟아낸다. 다음 순으로 대응:

1. **PyPI stub 패키지 우선** — `types-*` / `*-stubs` 가 있으면 dev 의존성으로 추가 (단, 사용자 확인 후)
2. **로컬 stub 생성** — `pyright --createstub <module>` → `backend/typings/<module>/` 에 보관, 실 사용 부분만 수동 보정
3. **Typed wrapper helper 한 곳에 집중** — 호출처마다 ignore 흩뿌리지 말고 helper 함수/팩토리 1개에서만 처리
4. **Protocol 래핑** — lib 일부 인터페이스만 추상화하면 충분할 때
5. **최후의 수단**: 호출 사이트에 `# pyright: ignore[<rule>]  # reason: <lib명> stub 부재` — 그리고 후속 cleanup 백로그 추가

내부(우리 작성) 코드에서 발생한 pyright 에러는 ignore 금지 — 근본 fix 우선(예외는 위 「주석」 「억제」의 「새 억제」가 정한 범주).

### 4. 점진적 strictness

- `basic` 모드에서 시작 — `strict` 승격은 별도 마일스톤
- 파일 단위 strict opt-in (`# pyright: strict` 파일 상단) 도 사용자 확인 필수
- 신규 모듈은 `Any` 0개를 목표로 작성 권장

## 관련 규칙

- 결과/실패 값 설계: `docs/development/python.md`
- 예외/로그 메시지 진단 디테일: `docs/development/error-messages.md`
- 테스트를 언제 쓰고 언제 지우나: `docs/development/testing.md`
