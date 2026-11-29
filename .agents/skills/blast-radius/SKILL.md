---
name: blast-radius
description: "Find what a change could break somewhere else before it ships, beyond the diff, and prove the one fact it's safe because of by running real code instead of writing it up. Use for 'blast radius of X', 'what could this break', or reviewing a small diff you don't trust."
disable-model-invocation: true
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/blast-radius (MIT — 고지는 THIRD-PARTY-NOTICES). 본문은 원문 그대로이고, 이 저장소에 없는 arena · how 스킬 참조를 지우고, Solid 예시를 이 저장소의 React 로, 여러 모델에 묻기를 이 저장소의 Opus 리뷰어 관례로 바꿨으며, 끝에 이 저장소에서 grep 이 멈추는 곳을 한글로 더했다
---

# Blast radius

Find what a change breaks somewhere else, before it ships. Use for "blast radius of X", "what could this break", or reviewing a small diff you don't trust yet.

Companion to `why`. `why` tells you why the code is shaped that way. Blast radius tells you what it breaks somewhere else.

Listing the callers is not the job. The agent can grep those in a second. The job is the breakage grep won't show you.

## Don't trust your own writeup

A blast-radius writeup that sounds right is worthless. It reads as convincing whether or not it's true. So don't hand back the writeup. Find the one or two facts the whole thing depends on and prove them by running code.

### How sure are you

For each fact the change's safety depends on, get it as far down this list as is cheap, and say where it stopped.

1. You said so. Worthless on its own.
2. You pointed at the line. A real `file:line`, or the library's own source.
3. You showed the bad case can't happen. You walked the failure step by step and it doesn't reach.
4. You ran it. A script or test that calls the real code and fails loud if you're wrong.
5. You reproduced it in the running app.

Step 4 is usually one small script that imports the same library the app ships and calls the exact function you're worried about.

## Steps

1. Read the change. The diff, the symbols it adds, changes, and deletes, and what it now does differently, including the part the diff doesn't spell out. Pull the PR and its commits.
2. Find the one fact it's safe because of. Most changes that look risky are safe because of a single fact, like "this call only drops already-dead cache entries and does nothing else". Find that fact. If it holds, most risky cases are cleared at once. Spend your time here, not on a long list of maybes.
3. Look where grep stops. Read the source of the library you call, and check its pinned version and any local patch. Work out when things run: microtasks, unmount and teardown, React effect cleanup and commit timing. Follow what a symbol search misses: the JSON an API returns, a DB column, a wire format, another language reading the same bytes, a feature flag, code three hops downstream.
4. Be honest about each risk. Give it a real chance of happening and a real cost if it does. Keep the risks you confirmed. List the ones you checked and cleared separately. Cite a real `file:line`, a search that finds nothing is still an answer, and never make up a caller or an API.
5. Prove the one fact. Write a script or test that runs the real code, run it, and paste what happened.
6. For a big or wide change, ask more than one independent reviewer the same question and merge the answers. Different reviewers catch different real bugs. In this repo that means parallel independent subagents (Opus in Claude) that don't see each other's answers.

## What to hand back

- **What it does.** What changed, including the part that isn't obvious.
- **The one fact it's safe because of.** State it, say which step you got it to, and show the proof. If you couldn't prove it, write unproven.
- **Risks.** Each names how it breaks, the `file:line`, how likely and how bad, and how to check. Paste the proof for the ones that matter.
- **Cleared.** What you checked and why it's fine.
- **Before you merge.** The cheapest test or repro that catches the real bug, including the script you wrote.

Write it through unslop, cite real code, and strip anything private before it goes anywhere public.

**Reply:** the writeup above, with the one safety fact either proven or marked unproven.

## 이 저장소에서 grep 이 멈추는 곳

심볼 검색으로는 안 보이는 경계다. 3단계에서 먼저 본다. 바뀐 표면의 사용처를 저장소 전체에서 찾는 절차는 pre-pr-review 의 P2 영향 범위가 정본이다 — 여기는 grep 이 놓치는 곳만 적는다.

- **생성물** — `backend/openapi.json` 과 생성 SDK(`frontend/src/shared/api/generated/`)는 백엔드 이름을 다른 언어 · 다른 이름(operationId)으로 옮긴다. 백엔드 계약을 바꾸면 `frontend/` 에서 `npm run api:generate` 로 다시 만든 diff 를 본다.
- **문자열 계약** — 오류 코드(`backtest.error.<code>` 처럼 코드를 키로 하는 문구), `description_key`, `@US-*` 스토리 태그, 환경 변수(`STRATEGY_WORKBENCH_*`), 원장 필드 id(`price.adj_close`)는 import 로 이어지지 않는다.
- **원장 파일 계약** — backend 는 `database/src` 를 import 하지 않고 `<table>/MANIFEST.json` 의 `current_build` · 표 열을 읽는다(`adapters/outbound/equity_duckdb/_source.py`). 원장 표 · 열 · 판본 규약을 바꾸면 backend 의 원장 읽기 어댑터와 `database/docs/EQUITY_FIELD_MAP.md` 를 따로 본다.
- **다른 언어 · 다른 프로세스** — Rust 확장 `backtest_core`(PyO3), run worker 프로세스의 IPC 줄 프로토콜과 코드 지문(`adapters/outbound/run_worker_process`), `ledger_sync` 하위 프로세스, 서버의 셸 체인(`database/scripts/`)은 같은 바이트를 다른 쪽이 읽는다. Windows 와 Linux 에서 프로세스 · 파이프 · 인코딩 동작이 다르다.
- **저장된 과거 판** — SQLite 표의 기존 행, 은퇴 판 전략 문서 revision(`backend/tests/frozen_revision_rows.py`), 원장의 지난 판본은 새 코드가 읽어야 한다. 문서 판 업그레이드는 `UPGRADE_STEPS` 가 소유한다.
- **캐시 키** — 추적 · 실행 결과 캐시 키(`spec_hash` · `environment_hash` · 해소된 파라미터 · 데이터 snapshot)에서 입력 하나가 빠지면 다른 평가가 같은 결과로 보인다(`docs/development/strategy-workbench-sot.md`).
- **조용한 실패** — 결측을 0 · 직전 값으로 채움, look-ahead(공개일 · lag 무시), 판본 선택 묶음 키 누락으로 행이 사라짐은 테스트가 초록인 채로 결과만 바꾼다. 4단계 증명은 실제 값 비교(지난 날짜 재판정 · 임시 폴더 그림자 실행 · 가짜 stage 트리)로 한다.
