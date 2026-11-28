# 리뷰 라운드 — 통과해야 하는 리뷰의 진행 구조

PR 직전 리뷰(pre-pr-review)와 구현 전 spec 리뷰(grill-me spec 절차 7절)가 이 구조로 돈다. 무엇을 볼지(관점)는 각 스킬이, 결함 판정(신규 · 기존, 인과 · 재현, 심각도 정의, 🔴 보고 형식, 보고 금지)은 review-code가 정한다(spec 리뷰의 🔴 정의는 grill-me spec 절차 7절) — 2단계는 그 정의로 후보의 심각도를 다시 볼 뿐 새 기준을 두지 않는다. 여기는 리뷰어 수 · 순서 · 검증 · 멈춤 조건과 그 결과를 어디에 남기는지, 메인이 돌릴 검사를 정한다.

## 왜 이렇게 도는가

- 리뷰 한 번은 결함을 다 찾지 못한다. 같은 관점이라도 독립 리뷰어마다 다른 결함을 찾는다. 그래서 여러 명이 본다 — 차례로가 아니라 한 번에 동시에.
- 고칠 때마다 새 리뷰어에게 전체를 다시 맡기면, 손대지 않은 곳에서 매번 새 지적이 나와 끝나지 않는다. 널리 쓰이는 리뷰 도구(Anthropic 공식 code-review 플러그인, 관리형 Code Review 의 재리뷰, superpowers, PR-Agent, CodeRabbit)도 새 리뷰어의 전체 리뷰는 한 번이고, 재리뷰는 없거나 앞선 지적과 수정 diff 를 중심으로 본다.
- 그래서 넓게 병렬로 모으고(1단계), 🔴 는 검증을 통과한 것만 세고(2단계), 수정은 수정 diff 로 확인하고(3단계), 새 리뷰어가 최종 diff 전체를 한 번 본다(4단계). 그 뒤는 수정 diff 만 본다.

## 리뷰어는 Opus 서브에이전트다

- 리뷰어 · 검증자 · 확인 리뷰어는 모두 Opus 서브에이전트로 띄운다(에이전트 호출에 model `opus` 를 지정한다). 할 일이 좁은 검증자는 낮은 effort 로 충분하다.
- 맡길 때 「포그라운드로 끝까지 돌고 완료 보고로 끝내라 — 코드를 고치지 말라」고 지시한다. 백그라운드로 완료 알림을 기다리다 멈추는 일이 있으니, 오래 걸리면 메인이 결과 파일 · 워크트리 상태를 직접 확인한다.
- 리뷰어 프롬프트에는 리뷰 정책 「리뷰 방식」대로 스코프 제약과 의도적으로 넣지 않은 항목을 적는다 — 아래 리뷰 패키지가 그 자리다.

## 리뷰 패키지와 판정 대장

- **리뷰 패키지** — 리뷰어 · 검증자 · 확인 리뷰어에게 넘길 것을 파일 하나로 만들어 모두 같이 읽게 한다(`.local/plans/<브랜치>-review-package` 마크다운 파일, git 미추적 — 파일 이름의 `<브랜치>` 는 `/` 를 `-` 로 바꾼다, 예: `Nochiski-fix-equity-version-fold-review-package`). 리뷰어마다 브리프를 따로 쓰면 서로 어긋난다. 담을 것은 1단계 「리뷰어에게 넘길 것」이다. head 가 바뀌면 새로 쓴다.
- **판정 대장** — 메인은 후보 · 판정 · 근거 · 해소 여부 · 남은 지적과 단계 진행(최종 리뷰를 받은 head, 최종 리뷰를 다시 연 횟수, 🔴 마다 고친 횟수, 리뷰할 때의 base)을 대장 파일에 적는다(`.local/plans/<브랜치>-review-ledger` 마크다운 파일, git 미추적). 컴팩션 · 세션 이어 받기 · 다른 에이전트가 이어 받은 뒤에는 대화 기억보다 이 판정 대장과 `git log` 를 먼저 읽는다. 대장이 없으면(새 checkout · 다른 워크트리) 남아 있는 기록 한 줄에서 이어 받는다 — PR 은 본문 「테스트 계획」, spec 리뷰는 spec 의 「리뷰 기록」. 기록도 없으면 1단계부터 돈다. 대장은 공유 정본이 아니다 — PR · spec 에 남길 것(기록 한 줄, 남은 지적, 미검증)을 여기서 옮긴다.

## 1단계 — 넓게: 독립 리뷰어 여럿을 동시에

- 리뷰어 3명을 같은 시점에 띄운다. 변경 파일이 3개 이하이고 바뀐 줄(추가 + 삭제)이 150줄 이하면 2명이다. 리뷰어끼리 결과를 보지 않는다.
- 각자 스킬의 관점 전체를 본다. 먼저 깊게 볼 관점을 하나씩 나눠 맡긴다(pre-pr-review 는 A=P1 SoT · B=P2 책임 분리 · 경계 · C=P3 잠재 버그, spec 리뷰는 grill-me spec 절차 7절의 A · B · C). 2명이면 P1 · P3 를 한 명이 맡고 P2(영향 범위 포함)는 따로 둔다 — 작은 변경일수록 바뀐 표면의 남은 사용처를 놓치기 쉽다. spec 리뷰는 앞 두 관점을 한 명이, 마지막 관점(C)을 따로 둔다.
- 리뷰어에게 넘길 것(리뷰 패키지):
  - 비교 범위(`git diff <base-ref>...<리뷰 head>`, spec 리뷰는 리뷰 사본 경로 — grill-me spec 절차 7절)와 의도 · 제외 범위. 리뷰 head 는 맡길 때의 40자 SHA 다 — 리뷰 도중 메인이 커밋하거나 작업 트리의 브랜치를 바꿀 수 있으니, 리뷰어 · 검증자 · 확인 리뷰어는 읽기와 검색을 모두 그 SHA 로 한다(`git show <SHA>:<경로>`, `git diff ...<SHA>`, `git grep -n <패턴> <SHA> -- <경로>`). 작업 트리(`rg` · 파일 열기)는 그 SHA 가 체크아웃돼 있고 커밋하지 않은 변경이 없을 때만 쓴다. 스킬 · 이 문서의 명령에 쓴 `HEAD` 도 맡길 때의 SHA 로 바꿔 넘긴다.
  - 설계 근거는 「검증할 주장」으로 적는다 — 전제로 넘기면 리뷰어가 그쪽으로 끌린다. 「이것은 지적하지 말라」는 넣지 않는다. 의도된 제외는 근거(spec · 기획 · 결정 장부 · 사용자 지시)와 함께 적는다. 4단계에서 앞 판정을 근거와 함께 넘기는 것은 예외다 — 억제 목록이 아니라 판정 이력이고, 새 증거가 있으면 다시 낸다.
  - 이번 변경에 닿는 규칙 문서 경로(반대편 앱의 영향 문서, 예: 백엔드 계약을 바꾸면 `frontend/docs/development/api-state.md` · `testing.md`, 사용자 동작이 바뀌면 `docs/contributing/user-story-harness.md`). 리뷰어는 이 목록부터 읽고, 읽기 범위 자체는 review-code Step 0 을 따른다.
  - 메인이 이미 돌린 검사 명령과 결과(최신 head 기준).
- 리뷰어는 전체 lint · typecheck · 테스트 스위트를 다시 돌리지 않는다. 결함 재현에 필요한 가장 좁은 테스트만 돌리고, P2 에서 찾은 사용처의 테스트는 「돌려 볼 테스트」 목록으로 메인에게 돌려준다(아래 「검사는 메인이 돌린다」).
- 🔴 후보는 review-code Step 4 의 🔴 보고 형식(결함 보고 4요소)과 근거 수준(실행 · 정적 · 가정)을 갖춰야 2단계로 간다. 갖추지 못한 지적은 🟡 이하로 받되, 메인이 읽고 🔴 정의에 맞으면 형식을 채워 2단계로 보낸다.

## 2단계 — 검증: 🔴 후보를 반박해 본다

- 메인이 후보를 모아 같은 원인끼리 합친다. 리뷰어 본문의 🔴 표식 수가 아니라 이 후보 목록으로 센다.
- 후보마다 그 지적을 내지 않은 검증자에게 「이 지적이 틀렸음을 보여라」를 맡긴다. 후보 원문, 리뷰 패키지, 그 리뷰의 🔴 정의(review-code Step 4, spec 리뷰는 grill-me spec 절차 7절), 관련 파일을 함께 넘긴다. 같은 지적이 뒤 단계에 다시 나오면 판정 대장의 앞 판정과 근거도 넘기고, 그 근거가 지금도 맞는지 따로 확인하게 한다. 후보가 여럿이면 검증자도 동시에 띄운다.
- 반박이 되는 근거:
  - 코드 · 계약으로 보인 도달할 수 없는 경로.
  - 이미 처리하는 위치(인용).
  - 의도된 제외(spec · 기획 · 결정 장부 · 사용자 지시 인용).
  - base 에서도 같은 원인 · 영향으로 생긴다(pre-existing — 「참고」로 옮긴다).
  - 같은 입력으로 실행해 기대 결과가 나왔다(실행 근거).
- **재현하지 못했다는 것은 반박도 판단 불가도 아니다.** 정적 근거로 성립하는 후보(레이스 · Windows 전용 경로 · 실데이터 의존 등)는 그 정적 경로가 틀렸음을 보여야 반박이다(review-code Step 3 의 4번). 「런타임에 실제로 그렇게 되는지 확인하지 못했다」는 말로 판단 불가로 돌리지 않는다.
- 판정은 넷이다. 리뷰어가 붙인 심각도를 그대로 받지 않는다.
  - **확정** — 반박하지 못했고 그 리뷰의 🔴 정의(review-code Step 4 의 머지 전 수정 필수, spec 리뷰는 grill-me spec 절차 7절)에 맞는다. 이것만 🔴 다.
  - **🟡 로 내림** — 반박하지 못했지만 🔴 정의에 맞지 않는다(review-code Step 4 로 🟡 · 🔵 인 지적). 그 정의를 적용한 예: 리뷰 · 작업 절차를 정하는 문서 · 스킬이 안전한 쪽으로 물러나는 결함(전체 재리뷰로 돌아감, 다음 단계로 가지 못하고 멈춤)의 비용 · 문구 문제는 머지 전 수정 필수가 아니다. 코드 · 워크플로 · 스크립트가 잘못 실패하거나 멈추는 것, 절차 문서가 결함을 흘리는 쪽으로 빠지는 것은 Step 4 의 버그라 내리지 않는다. 검증자가 이유를 붙이고, 확정으로 세지 않는다.
  - **반박** — 근거와 함께 버린다.
  - **판단 불가** — 검증 뒤에도 리뷰어 근거가 「가정」 수준이거나, 검증자가 리뷰어의 정적 경로 중 한 단계가 코드로 입증되지 않았음을 그 위치와 함께 보였을 때만 쓴다. 🟡 로 내려 PR 본문 「테스트 계획」의 미검증 · 확인 필요 항목에 남긴다(spec 리뷰는 spec 의 「리뷰어 판단 요청」).
- 메인은 확정이 아닌 판정(🟡 로 내림 · 반박 · 판단 불가)의 근거를 직접 대조한다 — 인용한 위치를 열어 확인하고, 근거가 위 목록 · 조건에 맞지 않으면 확정으로 둔다. 판정은 판정 대장에 적는다.

## 3단계 — 수정과 수정 확인

- 확정 🔴 를 고친다. 반영하기로 한 🟡 도 여기서 함께 고친다. 수정을 커밋한 뒤 메인이 검사를 다시 돌린다(아래 「검사는 메인이 돌린다」). 확정 🔴 수정은 동작을 바꿔도 이 확인을 먼저 받는다.
- 처음부터 다시 리뷰하지 않는다. 확인 리뷰어 1명에게 확정 🔴 목록, 수정 diff, 리뷰 패키지를 넘겨 아래를 본다. 수정 diff 는 수정분만 담는다(spec 리뷰는 grill-me spec 절차 7절의 리뷰 사본 diff).
  - base 를 다시 받지 않았으면 `git diff <첫 수정 전 커밋>..<수정 head>`(같은 브랜치의 직선 이력이라 two-dot 이다).
  - base 를 merge 했으면 `git log -p --first-parent --no-merges <첫 수정 전 커밋>..<수정 head>`(수정 커밋들)에 더해 `git show --remerge-diff <merge 커밋>`(충돌 해결분만). 이 변형은 받아 온 쪽이 모두 PR base 일 때만 쓴다 — 그 사이 first-parent 이력의 merge 커밋마다 첫 부모를 뺀 부모(`git rev-list --parents -n 1 <merge>` 의 셋째 칸부터) 하나하나가 `git merge-base --is-ancestor <부모> origin/<base>` 를 통과해야 한다. 하나라도 아니면(다른 브랜치를 함께 받음, 예: 스택 PR 이 base 인 직전 PR 브랜치 대신 main 을 받음 · 옥토퍼스 merge) 받아 온 내용이 이 변형에 보이지 않으니 two-dot `git diff <첫 수정 전 커밋>..<수정 head>` 를 넘긴다.
  - rebase 했으면 `git range-diff <옛 base>..<옛 head> <새 base>..<수정 head>`(옛 head 는 rebase 직전 head — 충돌을 푼 커밋의 변화)와, 새 이력에서 range-diff 가 옛 마지막 리뷰 커밋과 짝지은 커밋부터 `git diff <그 커밋>..<수정 head>`(그 뒤 수정분)를 함께 넘긴다. range-diff 는 그대로 옮겨진 커밋의 본문을 보여 주지 않는다. 짝이 없으면(그 커밋이 새 base 에 이미 들어가 빠졌으면) `git diff <새 base>...<수정 head>` 전체를 넘긴다. 다른 세션의 fetch 로 `origin/main` 이 움직였을 수 있으니 옛 base 는 기록의 40자 SHA(merge-base)로 쓴다.
  1. 각 🔴 가 해소 · 부분 · 미해소 중 무엇인가.
  2. 이 수정 diff 가 새로 깬 것이 있는가.
  3. base 를 다시 받았으면(충돌이 없어도) 양쪽을 본다 — 새로 들어온 변경이 이 PR 의 바뀐 표면을 쓰는지, 그리고 이 PR 이 호출 · 참조하는 기존 심볼 · 계약 · 정본을 새 base 가 바꿨는지(`git diff <옛 base> <새 base> -- <그 경로>`). 둘 다 `openapi.json` · 생성 SDK 를 바꿨으면 글자 병합 결과를 믿지 않고 다시 생성한다. spec 리뷰는 A · C(spec 이 기대는 사실 · 정본 · 사용처가 새 base 에서도 그대로인지).
  4. 이 diff 가 설계 · 계약을 바꾸는가 — 메인의 분류가 맞는지 본다(4단계 「다시 여는 경우」). 메인과 확인 리뷰어 중 하나라도 바꾼다고 보면 바꾼 것으로 친다.
- 확인 리뷰어가 수정 diff 밖(손대지 않은 곳)에서 찾은 지적은 판정 대장에 적는다. 🔴 후보면 2단계 검증을 거쳐 고치되, 그 때문에 최종 리뷰를 다시 열지 않는다.
- spec 리뷰에서 고치다가 사용자가 확인한 스토리 · 수용 기준 · 설계 결정이 바뀌면, 그 부분을 「초안 — 사용자 확인 필요」로 표시하고 사용자에게 알린다. 리뷰를 통과했다고 확정으로 쓰지 않는다.
- 부분 · 미해소가 있으면 다시 고치고 이 단계만 되풀이한다. 수정이 새로 깬 것은 🔴 후보로 2단계 검증을 거친다. 같은 🔴 가 세 번 고쳐도 해소되지 않거나, 고치려면 범위 밖 변경(spec 의 범위 제외, 서버 운영 데이터 · 배포, 다른 앱의 계약)이 필요하면 사용자에게 보고하고 그 🔴 는 답을 기다린다.

## 4단계 — 최종 리뷰: 새 리뷰어가 최종 diff 전체를 한 번

- 1단계의 확정 🔴 가 3단계 확인에서 모두 해소된 head 에서, 앞 단계를 보지 않은 리뷰어 2명이 최종 diff 전체를 동시에 본다. 넘길 것은 리뷰 패키지이고(관점은 1단계의 2명 규칙대로 나눈다), 검사 결과는 최신 head 기준이다. 앞 단계에서 반박 · 🟡 로 내림 판정을 받은 지적은 근거와 함께 넘긴다 — 새 증거가 있을 때만 다시 낸다.
- 최종 리뷰의 후보도 2단계 검증을 거친다. 확정 🔴 는 3단계로 고치고 수정 확인만 받는다 — 최종 리뷰를 다시 열지 않는다. 🟡 · 🔵 는 반영하거나 판정 대장의 남은 지적으로 둔다(PR 「테스트 계획」에 옮긴다).
- **통과 조건: 마지막 설계 · 계약 변경 뒤의 head 에서 최종 리뷰를 받았고(다시 열어야 할 최종 리뷰가 남지 않았다), 모든 🔴 후보가 2단계 판정을 받았고, 미해소 확정 🔴 가 없다**(1단계 · 최종 리뷰 · 3단계에서 확정한 🔴 가 모두 3단계 확인에서 해소). 이 조건을 채우기 전에는 PR 을 열지 않는다.
- **최종 리뷰를 다시 여는 경우는 하나다** — 최종 리뷰 뒤 설계 · 계약이 바뀌는 수정(사용자의 추가 요청, 🔴 를 고치려고 설계를 바꾼 경우, base 충돌 해결이 계약을 바꾼 경우 포함). 메인이 분류하고 3단계 확인 리뷰어가 확인한다(3단계 4번). 그 밖의 head 변경(🔴 · 🟡 수정, 문구 · 테스트, CI 실패 수정, base 재수신)은 그 diff 에 3단계만 받는다.
- 최종 리뷰를 두 번째로 다시 열게 되면 변경 표면이 큰 신호다. 지금까지 확정한 🔴 목록과 분할 제안(스택 PR 이나 같은 PR 의 항목별 직렬 커밋)을 사용자에게 한 번 보고하고, 답을 기다리지 않고 리뷰를 계속한다.
- PR 을 연 뒤 head 가 바뀌면(어느 경로든) 본문 「테스트 계획」의 기록 · 검사 결과를 새 head 기준으로 고친다. 다시 연 최종 리뷰나 3단계 확인이 끝나기 전에는 머지하지 않고, 기록도 그것을 마친 뒤 고친다. 머지 조건(CI 전체 job green)은 리뷰 정책 「PR base 와 머지 조건」이다.
- 기록 줄만 고친 변경(spec 의 「리뷰 요약」에 기록을 적는 것 등)은 head 변경으로 치지 않는다. spec 리뷰의 head 변경은 spec 이 바뀌었거나(새 리뷰 사본) base 를 다시 받은 경우다.

## 검사는 메인이 돌린다

리뷰어는 검사 스위트와 생성기를 돌리지 않는다(같은 작업 트리를 함께 쓰면 생성물이 엇갈린다). 메인이 언제 무엇을 돌리는지는 다음과 같다 — 리뷰가 어느 경로로 끝나든 빠지지 않는다. 여기서 「메인」은 리뷰를 맡기고 결과를 모으는 에이전트다.

### 무엇을 돌리나

명령의 정본은 CI(`.github/workflows/ci.yml`)이고, 같은 명령을 앱 `AGENTS.md` 가 옮겨 둔다 — `backend/AGENTS.md` 「검증 명령과 기준」, `frontend/AGENTS.md` 「검증 명령과 e2e」. CI 는 PR diff 가 아니라 전체를 검사하므로 고른 단계는 그 범위 전체로 돌린다. 변경이 닿는 곳에 따라 고른다:

| 변경이 닿는 곳 | 돌릴 CI 단계(job · 실행 위치) |
|---|---|
| `backend/src` · `backend/tests` · `backend/pyproject.toml` | `backend` job 전체(`backend/`): `uv sync --locked --extra parquet --extra equity --extra llm` · `uv run maturin develop --manifest-path rust/backtest_core/Cargo.toml --release` · `uv run pytest -q` · `uv run ruff check src tests examples scripts tools` · `uv run pyright` |
| `backend/rust/backtest_core` | 위에 더해 `cargo fmt … -- --check` · `cargo clippy … --all-targets -- -D warnings` · `cargo test … --no-default-features`(`--manifest-path rust/backtest_core/Cargo.toml`), 확장을 다시 빌드한 뒤 pytest |
| 어시스턴트 · `llm` extra · 공급자 SDK 의존 | 「Assistant contract tests without extras」 — `uv sync --locked` 뒤 maturin 을 다시 깔고 그 step 의 파일 목록(`tests/integration/test_assistant_http_api.py` … `tests/architecture`)만 pytest. 끝나면 extra 포함 동기화로 되돌린다(`uv sync` 는 extra 와 maturin 확장을 함께 지운다) |
| run worker · 프로세스 · 인코딩 경로 | `browser-e2e` job 의 「Windows run worker tests」(`backend/` 에서 `uv run pytest -q tests/integration/test_run_worker_process.py tests/integration/test_run_worker_spare.py tests/integration/test_run_worker_termination.py tests/test_run_worker_protocol.py`) — Linux 에서만 돌렸으면 Windows 는 미검증으로 적는다 |
| `database/` | 루트에서 `uv run --project backend pytest database/tests -q` · `uv run --project backend python database/scripts/check_field_map.py`. 서버 확인(지난 날짜 재판정 · 임시 폴더 그림자)은 `database/AGENTS.md` 「관문」 · 「서버 운영」 절차대로, CI 밖이다 |
| `tools/` · 루트 `pyproject.toml` · `uv.lock` | 루트에서 `uv lock --check` · `uv run --locked python -m unittest discover -s tools/tests -p 'test_*.py'` · `uv run --project backend ruff check tools` · `uv run --project backend pyright tools` |
| 어디든(병합 · 충돌 해결 뒤 특히) | 루트에서 `uv run --locked python -m quant_study_dev.conflict_markers` |
| `frontend/src` · 백엔드 API · 스키마 · 오류 코드 | `frontend` job 전체(`frontend/`): `npm ci` · `npm run api:generate` 뒤 `git diff --exit-code -- ../backend/openapi.json src/shared/api/generated` · `npm run typecheck` · `npm run lint` · `npm run test` · `npm run build` |
| 화면 동작 · e2e · 유저 스토리 | `browser-e2e` job: 루트에서 `PLAYWRIGHT_JSON_OUTPUT_NAME=<임시 json> node frontend/e2e/run-playwright.mjs --list --reporter=json` 뒤 `uv run --locked python -m quant_study_dev.user_story_trace --playwright-list <임시 json>`, 그리고 `frontend/` 에서 `npm run test:e2e`. 스토리를 바꿨으면 먼저 `uv run python -m quant_study_dev.user_story_trace --write` |
| CI 워크플로 자체 | 바뀐 step 이 부르는 명령을 로컬에서 같은 위치로 돌리고, 원격 실행 결과는 PR 의 checks 로 확인한다 |

- 일부 e2e 만 돌릴 때는 `frontend/AGENTS.md` 의 Windows `--grep` 주의와 `frontend/e2e/README.md` 의 잠금 · 포트 규칙을 따른다. 여러 checkout 의 e2e · 백엔드 전체 테스트 · 긴 실데이터 run 을 동시에 돌리지 않는다(결과와 측정이 서로 오염된다).
- 실패가 main 에서도 나는지(기존 실패)는 해당 테스트만 격리 재실행하거나 `git worktree add` 로 만든 main 트리에서 같은 테스트 id 로 대조한다(`docs/development/code-style.md`). Windows 에서만 실패하는 테스트도 main 트리와 id 로 대조한 뒤 판정한다.

### 언제 돌리나

- 1단계 전: 위 표에서 변경이 닿는 단계를 돌려 결과를 리뷰어에게 넘긴다. 백엔드 API · 스키마 · 오류 코드를 바꿨으면 `npm run api:generate` 로 `openapi.json` · SDK 를 다시 만들고 프론트 typecheck 도 돌린다(루트 `AGENTS.md` 「계약과 검증」).
- 1단계 · 최종 리뷰가 끝날 때마다: 리뷰어가 돌려준 「돌려 볼 테스트」를 돌린다.
- 3단계 수정 뒤, 그리고 head 가 바뀌어 최종 리뷰를 다시 열 때: 바뀐 부분이 닿은 단계를 1단계 전과 같은 범위(백엔드 계약을 바꿨으면 SDK 재생성 · 프론트 typecheck 포함)로 다시 돌리고, 이 결과를 다음 리뷰에 넘긴다. 앞서 돌린 「돌려 볼 테스트」도 그 뒤 수정이 닿았으면 다시 돌린다. 확인 리뷰어가 돌려준 「돌려 볼 테스트」는 확인 결과를 받은 뒤 돌린다. base 를 다시 받았으면 수정이 없어도 이 PR 이 닿는 단계를 같은 범위로 다시 돌린다.
- 어느 시점에 돌린 검사든 실패는 🔴 후보로 2단계에 넣는다(기존 실패로 확인된 것은 빼고 「테스트 계획」에 적는다).
- PR 「테스트 계획」에는 최종 head 기준 결과만 쓴다 — 최종 head 까지 바뀌지 않은 앱이라 다시 돌리지 않은 결과는 돌린 head 를 함께 적는다. 돌리지 못한 것(Windows 전용 단계 · `real-equity` 실데이터 · 서버 그림자 · 원격 CI)은 미검증으로 적는다.

## 독립 리뷰어를 띄울 수 없을 때

- 병렬 실행만 안 되는 환경: 같은 수의 리뷰어를 차례로 띄우되 앞 리뷰 결과를 넘기지 않는다.
- 서브에이전트 도구가 없거나 사용자 · 환경이 분담을 막은 세션: 같은 컨텍스트에서 단계를 그대로 직접 돈다(리뷰 정책 · review-code Step 1).
  - 1단계는 관점마다 한 패스씩 본다.
  - 2단계는 후보마다 「틀렸음을 보여라」를 직접 한 번 해 본다. 반박 근거 목록, 🟡 로 내리는 조건, 판단 불가 조건은 그대로다.
  - 3단계는 같다.
  - 4단계는 최종 diff 를 관점마다 다시 한 패스씩 본다. 통과 조건도 같다.
  - 기록 앞에 「직접 검토(독립 리뷰어 없음)」를 붙인다. 독립 리뷰어 수를 꾸며 적지 않는다.

## 기록

한 줄로 남긴다. PR 은 본문 「테스트 계획」, spec 리뷰는 spec 의 「리뷰 요약」 절이다. 기록 끝에는 마지막 최종 리뷰나 3단계 확인을 받은 head 와 그때의 base 브랜치 끝(`origin/<base>`)을 **40자 SHA** 로 적는다 — PR 을 나중에 정리할 때(editing-pr) 그 head 와 지금 head 를 비교해 바뀐 diff 를 정한다(rebase 뒤면 3단계의 range-diff 에 이 base 를 쓴다). 짧은 SHA 는 `git fetch origin <SHA>` 가 원격 ref 이름으로 읽어 받지 못한다. spec 기록은 head 자리에 마지막 리뷰 사본 이름을 적는다 — 다른 세션이 이어서 리뷰할 때 그 사본과 지금 spec 을 비교해 head 변경을 판정한다(기록 줄을 적는 것은 head 변경으로 치지 않는다). 남은 지적(🟡 · 🔵 미반영)은 기록 아래 목록으로 둔다.

```text
리뷰 라운드: 1단계 리뷰어 3(Opus, SoT · 책임 분리 · 경계 · 잠재 버그) · 🔴 후보 6 → 확정 2 · 🟡 로 내림 1 · 반박 2 · 판단 불가 1 · 수정 확인 2회 · 최종 리뷰 1회(리뷰어 2, 확정 🔴 1 해소) · 남은 지적 3 · 리뷰 head 1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b · base 9f8e7d6c5b4a39281706f5e4d3c2b1a0f9e8d7c6
```

## 하지 않는 것

- 고칠 때마다 새 리뷰어에게 최종 diff 전체를 처음부터 다시 맡기는 반복(설계 · 계약 변경이 아니면) — 손대지 않은 곳의 새 지적이 매번 나와 끝나지 않는다. 수정 회귀 · 부분 해소는 3단계에서 수정 diff 로 잡고, 손대지 않은 곳의 새 지적은 판정 대장에 적어 🔴 면 검증해서 고친다.
- 리뷰어 출력의 🔴 를 검증 없이 그대로 고치기 — 찾으라고 하면 리뷰어는 늘 무언가를 찾는다.
- 리뷰어마다 전체 스위트를 다시 돌리기 — 동시에 도는 다른 워크트리 검사까지 몇 배 느려지고, e2e 는 다른 checkout 의 백엔드를 물 수 있다.
- 판정과 근거를 대화에만 두기 — 컴팩션 뒤 같은 지적을 다시 검증하거나 끝낸 단계를 다시 돈다.
