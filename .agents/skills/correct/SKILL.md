---
name: correct
description: "Find the mistakes agents keep repeating in this repo and make each one impossible. Try architecture first, then types, then a lint whose error names the fix, then a test, and write docs last. Prove each check fails on a real past mistake. Repeat this each time the operator corrects you. Use for /correct."
disable-model-invocation: true
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/correct (MIT — 고지는 THIRD-PARTY-NOTICES). 본문은 원문 그대로이고, 끝에 이 저장소의 강제 장치 · 예외 표기 · 규칙 위치를 한글로 더했다 (「이 저장소에서」 절: 실수를 찾을 곳 · 이미 있는 강제 장치 · 기존 위반(ratchet 대신 전체 범위 게이트) · 예외 표기(expiry · approval 대신 이 저장소 표기) · 규칙 표의 자리)
---

# Correct

The operator keeps correcting agents in this repo for the same mistakes. Change the repo so the next agent can't make them.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. Design the repo so a change that looks right from one file is right for the whole repo.

## Find the mistake classes

First, read recent commits, reverts, review comments, agent instruction files, and comments that explain workarounds. Group the mistakes into classes. A class counts once it has happened twice.

## Fix each class at the highest level that works

1. **Eliminate it with architecture.** Give each piece of state one owner and each task one supported way. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete old ways and dead code an agent would copy.
2. **Enforce it with types so the bad state can't be written.** If bad code still compiles, add a lint or CI check whose error names the file, type, or function to use instead. If the pattern is already common, fail only when a change adds more.
3. **Test the behavior.** Fix or delete any test that still passes when the behavior it checks breaks, or that fails when only the internals change.
4. **Write docs or agent rules last, only for judgment calls.** Nothing fails when an agent skips them.

## Fix and prove

Then fix the most frequent classes now, one commit each. Prove each new check fails on a real past mistake. Run the same command locally and in CI. Exceptions go on the offending line with a reason, an expiry date, and a human's approval.

## Keep the rule table

Last, keep a table in the agent instruction file that pairs each rule with what enforces it. When the operator corrects you, fix the mistake and add the rule. If the rule was already there and nothing enforces it, that's a repeat, so fix it at the highest level in the same change. Drop a rule once its mistake can't happen.

**Reply:** each class with its evidence, the level you picked, and why a higher level didn't work.

## 이 저장소에서

- **실수를 찾을 곳** — `git log`(커밋 제목의 `#이슈 · 리뷰 항목` 괄호), 닫힌 PR 의 리뷰 댓글과 본문 「기존 문제점」, 트랙 끝 리뷰에서 나온 이슈 묶음(`영역: …` 제목), 결정 장부 `database/docs/DECISIONS.md`, 앱 · 모듈 `AGENTS.md` 의 레슨.
- **이미 있는 강제 장치** — 새 검사를 만들기 전에 이쪽에 더할 수 있는지 먼저 본다:
  - 백엔드 아키텍처 게이트 `backend/tests/architecture/`(`test_dependency_direction.py` 의존 방향 · facade · `DEPENDS_ON`, `test_forbidden_imports.py` 금지 import, `test_run_environment_ownership.py`, `test_turn_budget_constants.py`)
  - 프론트 `frontend/eslint.config.js` 의 `boundaries/dependencies`(FSD 레이어 · slice)와 e2e 블록(건너뛴 테스트), `frontend/playwright.config.ts`(수집되지 않는 spec · `forbidOnly`)
  - 루트 검사기 `tools/quant_study_dev`(`conflict_markers` 병합 충돌 표식 등) — 단위 테스트는 `tools/tests/`
  - 원장 `database/scripts/check_field_map.py`(필드 대응이 팩터 레지스트리를 덮는지), `database/tests`
  - 생성물 diff(CI `frontend` job 의 `git diff --exit-code -- ../backend/openapi.json src/shared/api/generated`)
  - 계약 대조 테스트 `backend/tests/contract/`(두 equity 어댑터의 필드 계약 등)
  새 검사는 CI(`.github/workflows/ci.yml`)의 해당 job 에 넣어야 로컬과 CI 가 같은 명령을 돈다 — CI 밖 검사는 조용히 깨진 채 남는다.
- **기존 위반** — 위 본문의 「fail only when a change adds more」(diff 기준으로 증가분만 막는 ratchet) 대신, 이 저장소의 게이트는 전체 범위를 검사한다(루트 `AGENTS.md` 「계약과 검증」, `docs/development/code-style.md` 의 「diff 기준 게이트는 없다」). 이미 흔한 패턴은 같은 PR 에서 고치거나, `docs/development/code-style.md` 「억제」 「새 억제」가 허용하는 범위에서 줄마다 사유를 단 억제로 시작한다 — 그 절의 허용 범주 밖인 정확성 · 안전 룰 위반은 같은 PR 에서 고치고, 아키텍처 게이트 룰 위반은 고치거나 그 절이 정한 기준선 목록(기존 위반만 · 줄어들기만)에 담는다.
- **예외 표기** — 위 본문의 「reason, an expiry date, and a human's approval」 대신 이 표기를 따른다. 줄 단위 억제는 사유를 단다(꼴은 `docs/development/code-style.md` 「주석」 절의 「억제」). `[tool.pyright]` · `[tool.ruff]` 설정 변경은 사람 확인이 필요하다. 새 위반을 아키텍처 게이트의 허용 목록에 넣지 않는다(같은 절 「억제」, `backend/docs/development/package-boundary.md`).
- **규칙 표의 자리** — 공통 규칙은 루트 `AGENTS.md`, 앱 규칙은 앱 `AGENTS.md`, 모듈에서 실제로 나온 실수는 그 모듈의 `AGENTS.md` 레슨(`docs/contributing/module-docs.md`)이다. 같은 규칙을 여러 곳에 복제하지 않고 정본 하나를 가리킨다.
