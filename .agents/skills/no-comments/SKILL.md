---
name: no-comments
description: "Spawn Comment Sicko, fix accepted findings, and offer encodings for claimed constraints."
disable-model-invocation: true
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/no-comments + pstack/agents/comment-sicko (MIT — 고지는 THIRD-PARTY-NOTICES). 이 저장소에 맞게 바꾼 것: Cursor 전용 subagent 타입 대신 references 의 comment-sicko 를 brief 로 넘긴다. 본문 맨 앞에 「이 저장소의 우선 규칙」(code-style 「주석」 절이 모든 Step 보다 우선, 삭제 단계는 새로 들인 주석에만)을 두고, Step 2 에 새 주석의 「새로 쓰는 주석」 keep 과 ruff · pyright · `# type: ignore` · Rust `#[allow]` · shellcheck 억제 감사를, Step 2 에 「억제 사유의 꼴」이 허용하는 새 억제의 예외를, Step 3 에 한글 사유 부여와 쓸모없어진 억제 삭제 · 기존 금지 꼴의 세 갈래 처리를, Step 5 에 기존 제약 주석은 사람 승인 · 이전 뒤에만 지우기를 더했다. comment-sicko 에는 「이 저장소의 관례」 절을 더해 그 절이 brief 의 keep-list · 범위 · 원문 단락 전부(only leash · our-code surprises · IMPORTANT · 긴 변명 · suppression)보다 우선하게 했다. 이 저장소에 없는 스킬(poteto-mode · architect) 참조를 지우거나 codebase-design 으로 바꾸고, why · 원칙 참조를 이 저장소 이름으로 바꿨다
---

# No comments

Spawn Comment Sicko. Act on accepted findings.

Defer to Comment Sicko's fresh perspective.

**이 저장소의 우선 규칙** — `docs/development/code-style.md` 「주석」 절이 이 스킬의 모든 단계보다 우선한다. 아래 Step 의 delete · kill · remove · 「ambiguous 면 지운다」는 범위가 새로 들인 주석과 그 코드에만 적용한다. 기존 주석(정의는 그 절)은 그 절 「기존 주석 정리」대로만 다룬다 — 지우는 목록 밖은 지우지 않고, 잘못 지워졌으면 되살린다.

## Scope

Use the caller's files or diff. Otherwise use the current diff against the base branch, default `main`, including the working tree.

## Steps

1. Spawn a fresh subagent with [references/comment-sicko.md](references/comment-sicko.md) as its brief. Pass the scope. The brief's 「이 저장소의 관례」 section names the docs that own this repo's comment, suppression, and TODO rules (`docs/development/code-style.md` and the others it lists). Do not restate their rules.
2. Inspect its report and diff. Reject application-code edits, scope escapes, exception-protected deletions, misstated `MUST KILL` reasons, and flags that treat kept intentional code as guilty. Reshape flags on our-code surprises stay actionable. Do not restore those comments when the scope added them, unless code-style 「새로 쓰는 주석」 lists them; an existing one follows the repo override above. A keep survives only with proof it is about something we cannot change, or because code-style 「새로 쓰는 주석」 lists it (for a comment the scope adds). Audit missed scoped lint, TypeScript, ruff (`# noqa`), pyright (`# pyright: ignore[...]`, and the forbidden `# type: ignore`), Rust `#[allow]`, and shellcheck suppressions. Correctness or safety suppressions the scope added stay actionable `MUST KILL`s unless code-style 「억제 사유의 꼴」 allows them (existing ones are reported, code-style 「기존 주석 정리」). Restore deletions only with exact exceptions and scoped proof. Before accepting thin `IMPORTANT` or `do not remove` kills or keeps, trace their symbol or run why on it. If a kill is ambiguous, do not restore. If a keep is refuted or still ambiguous, delete it. Revert and rerun one rejected report with the failure named. Reject a second, report it open, and fail `/no-comments`.
3. Fix trivial accepted flags directly by deleting a dead path, dropping a parameter, or using the real API. Give each surviving suppression the scope added that is reported 「reason 없음」 a reason in Korean (an existing one only when its reason is confirmed from code or history, code-style 「기존 주석 정리」) in the form code-style 「주석」 「억제 사유의 꼴」 names, delete an existing suppression code-style 「기존 주석 정리」 calls 쓸모없어진, and handle an existing forbidden form (`# type: ignore`, rule-less `# pyright: ignore`) exactly as that section says (delete when the error is gone, rewrite when the reason is confirmed, otherwise report); a forbidden form the scope added is a `MUST KILL` for Step 4, as root `AGENTS.md` 「협업 언어」 requires for any comment you write. If any fix needs a shape, sketch it once with codebase-design for the accepted set and surrounding code. Stop at the sketch. The sketch shapes. Step 4 implements.
4. Implement the smallest root-cause fix in scope. Remove every named workaround the scope added. If the root cause is out of scope, land the smallest in-scope fix and report the rest open. The 근본 원인 고치기 and 처음부터 다시 설계하기 principles guide intent only. Neither authorizes widening the fence nor fixing instances outside it. Never bolt on symptom guards.
5. Constraint comments say `do not remove`, `do not change wording`, or `talk to X before changing`. Leave keeps about things we cannot change. Offer the cheapest in-scope type, runtime, test, or CI lint. Wait for interactive approval. Unattended and eval require caller pre-approval; an existing constraint comment needs a person's approval. If approved, encode then delete (an existing one only after the encoding lands, code-style 「기존 주석 정리」). Otherwise delete a constraint comment the scope added, but keep an existing one, report the constraint open, and sketch out-of-scope work.
6. Report the deletion count, restored comments, reruns, codebase-design sketch, fixes, encoding offers, encodings, unenforced constraints, and other open work.
