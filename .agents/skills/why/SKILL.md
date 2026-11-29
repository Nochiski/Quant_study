---
name: why
description: "Use for 'why does X work this way', 'why we picked Y', design rationale, regressions, postmortems, or data-backed thresholds. Returns a cited read on decisions and tradeoffs. For what a change could break elsewhere, use blast-radius."
disable-model-invocation: true
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/why (MIT — 고지는 THIRD-PARTY-NOTICES). 첫 문단은 원문 그대로이고, 이 저장소의 기록 위치(PR · 이슈 · git 이력 · 결정 장부 · 기획 패키지)를 찾는 순서로 더했다
---

# Why

Answer from the record, not the code: read the commits and PR discussions that introduced the target and each later change, and other sources if the trail is thin. Cite what the authors wrote, mark your own inferences as inferences, and say what the record does not answer.

## 이 저장소의 기록

아래 순서로 찾는다. 앞에서 답이 나오면 뒤는 그 답을 확인하는 데만 쓴다.

1. **git 이력.** `git log -S '<심볼>'` · `git log -L :<함수>:<파일>` · `git blame` 으로 대상을 들이고 바꾼 커밋을 찾는다. 커밋 제목의 `(#이슈)` · `(#PR 리뷰 P…)` 가 다음 단계의 입구다.
2. **PR 과 이슈.** 저장소는 `Nochiski/Quant_study`다. `gh pr view <번호> --comments` 로 본문의 「설계 결정」(선택 · 대안 · 선택 이유)과 리뷰 댓글을, `gh issue view <번호> --comments` 로 결함 보고와 논의를 읽는다. 커밋에 번호가 없으면 `gh pr list --state merged --search '<심볼>'` 로 찾는다.
3. **결정 장부와 기획 패키지.** 데이터 파이프라인(`database/`)의 결정은 `database/docs/DECISIONS.md`의 `N-…` 행이 정본이고, 행마다 계기 · 고친 것 · 하지 않은 것 · 코드 · 재현 테스트를 적는다. 그 계획서는 `database/docs/plans/`다. 앱 쪽 initiative 의 범위와 결정은 `docs/planning/<initiative>/`의 `PLAN.md` · `WORKFLOW.md`, 지난 spec · plan 은 `docs/superpowers/specs/` · `docs/superpowers/plans/`에 있다.
4. **코드가 말하는 소유.** owner 모듈 docstring 이 그 사실의 owner 와 이유를 적는 경우가 있다(`docs/development/strategy-workbench-sot.md`). 재현 테스트 이름이 어떤 사고를 막는지 말하기도 한다.

로컬 `.local/specs/` · `.local/plans/` 는 git 에 없는 작업 중 문서다. 있으면 읽되 출처로 인용할 때 「커밋되지 않은 작업 문서」라고 밝힌다.
