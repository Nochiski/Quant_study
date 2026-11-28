---
name: no-comments
description: "Spawn Comment Sicko, fix accepted findings, and offer encodings for claimed constraints."
disable-model-invocation: true
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/no-comments + pstack/agents/comment-sicko (MIT — 고지는 THIRD-PARTY-NOTICES). 이 저장소에 맞게 바꾼 것: Cursor 전용 subagent 타입 대신 references 의 comment-sicko 를 brief 로 넘긴다. comment-sicko 에 「이 저장소의 관례」 절을 더해 keep-list 를 code-style 「주석」 절이 덮어쓰게 했다 — 범위가 새로 들인 주석은 「새로 쓰는 주석」, 기존 주석은 닫힌 「기존 주석 정리」 목록만 지우고 원문의 「only leash」를 기존 주석에 쓰지 않는다. Step 2 에 기존 주석 복원과 ruff · pyright 억제 감사를, Step 3 에 한글 사유 부여를, Step 5 에 기존 제약 주석 보존을 더했다. 이 저장소에 없는 스킬(poteto-mode · architect) 참조를 지우거나 codebase-design 으로 바꾸고, why · 원칙 참조를 이 저장소 이름으로 바꿨다
---

# No comments

Spawn Comment Sicko. Act on accepted findings.

Defer to Comment Sicko's fresh perspective.

**이 저장소의 우선 규칙** — `docs/development/code-style.md` 「주석」 절이 이 스킬의 모든 단계보다 우선한다. 아래 Step 의 delete · kill · remove · 「ambiguous 면 지운다」는 범위가 새로 들인 주석과 그 코드에만 적용한다. 기존 주석(정의는 그 절)은 「기존 주석 정리」 목록에 든 것만 지우고, 그 밖 — 제약 주석, 정확성 · 안전을 지키는 기존 억제 포함 — 은 남겨 보고만 한다. 잘못 지워진 기존 주석은 되살린다.

## Scope

Use the caller's files or diff. Otherwise use the current diff against the base branch, default `main`, including the working tree.

## Steps

1. Spawn a fresh subagent with [references/comment-sicko.md](references/comment-sicko.md) as its brief. Pass the scope. The brief's 「이 저장소의 관례」 section names the docs that own this repo's comment, suppression, and TODO rules (`docs/development/code-style.md` and the others it lists). Do not restate their rules.
2. Inspect its report and diff. Reject application-code edits, scope escapes, exception-protected deletions, misstated `MUST KILL` reasons, and flags that treat kept intentional code as guilty. Reshape flags on our-code surprises stay actionable. Do not restore those comments when the scope added them, unless code-style 「새로 쓰는 주석」 lists them; an existing one follows the repo override above. A keep survives only with proof it is about something we cannot change. In this repo `docs/development/code-style.md` 「주석」 overrides that: a comment the scope adds is judged by its 「새로 쓰는 주석」 (keep if listed there), and for existing comments only the forms its 「기존 주석 정리」 lists may be deleted, so restore any other existing comment that was deleted. Audit missed scoped lint, TypeScript, ruff (`# noqa`), pyright (`# pyright: ignore[...]`, and the forbidden `# type: ignore`), Rust `#[allow]`, and shellcheck suppressions. Correctness or safety suppressions stay actionable `MUST KILL`s. Restore deletions only with exact exceptions and scoped proof. Before accepting thin `IMPORTANT` or `do not remove` kills or keeps, trace their symbol or run why on it. If a kill is ambiguous, do not restore. If a keep is refuted or still ambiguous, delete it. Revert and rerun one rejected report with the failure named. Reject a second, report it open, and fail `/no-comments`.
3. Fix trivial accepted flags directly by deleting a dead path, dropping a parameter, or using the real API. Give each surviving suppression reported 「reason 없음」 a reason in Korean in the form code-style 「주석」 「억제 사유의 꼴」 names, and rewrite a forbidden form in scope (`# type: ignore`, rule-less `# pyright: ignore`) as that section says instead of deleting it, as root `AGENTS.md` 「협업 언어」 requires for any comment you write. If any fix needs a shape, sketch it once with codebase-design for the accepted set and surrounding code. Stop at the sketch. The sketch shapes. Step 4 implements.
4. Implement the smallest root-cause fix in scope. Remove every named workaround. If the root cause is out of scope, land the smallest in-scope fix and report the rest open. The 근본 원인 고치기 and 처음부터 다시 설계하기 principles guide intent only. Neither authorizes widening the fence nor fixing instances outside it. Never bolt on symptom guards.
5. Constraint comments say `do not remove`, `do not change wording`, or `talk to X before changing`. Leave keeps about things we cannot change. Offer the cheapest in-scope type, runtime, test, or CI lint. Wait for interactive approval. Unattended and eval require caller pre-approval. If approved, encode then delete (an existing one only after the encoding lands, code-style 「기존 주석 정리」). Otherwise delete a constraint comment the scope added, but keep an existing one, report the constraint open, and sketch out-of-scope work.
6. Report the deletion count, restored comments, reruns, codebase-design sketch, fixes, encoding offers, encodings, unenforced constraints, and other open work.
