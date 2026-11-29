---
name: editing-pr
description: 기존 PR을 확정된 spec 인터뷰 결과·최종 diff·검증 결과에 맞춰 pr 스킬의 본문 형식으로 정리하고 대상이면 구조 classDiagram(프론트·백엔드·엔진·원장 경계, overview + 스코프별 상세)과 관련 ERD를 본문에 표시한다. 별도 PR 인터뷰 없이 PR 메시지 수정·PR 정리·PR 다시 써줘 요청에 사용한다.
metadata:
  source: portal301/michelo_backend_prototype 의 Editing-PR 커맨드 + .agents/skills/source-command-editing-pr(michelo.studio 경유). 이 저장소에 맞게 절 이름을 pr 의 본문 형식(테스트 계획 · 유저 스토리 하네스 칸)에 맞추고, 다이어그램 스코프를 엔진 · 원장으로, 저장소 밖 분기 예시를 스택 PR 로 바꿨다
---

# 기존 PR 본문 정리

새 PR을 쓰는 pr과 **같은 내용 · 같은 형식 · 같은 완료 조건**으로 기존 PR을 다시 쓴다. 제목 · 본문 형식의 정본은 pr 의 [PR 본문 형식](../pr/references/analysis-body.md) 하나다 — 이 스킬에 형식을 다시 적지 않는다. 이 스킬이 더하는 것은 기존 PR을 대상으로 할 때의 확인 절차뿐이다.

## 절차

1. **대상과 base** — `gh pr view <번호> --json number,title,body,baseRefName,headRefName,headRefOid,isDraft`로 대상 PR과 실제 base를 확인한다. 대상이 모호하면 PR 번호를 확인한다. 스택 PR이면 base PR과 그 상태(머지 여부)도 본다.
2. **최종 diff 기준으로 읽는다** — `git fetch origin <base> <head>` 뒤 `git diff origin/<base>...origin/<head>`(three-dot)의 변경 파일 · 내용, 관련 spec · 인터뷰 결과(`database/` 면 결정 장부 · 플랜), 실제 검증 결과를 읽는다. 커밋 목록은 범위 확인용이며 본문을 커밋 순서로 구성하지 않는다. 이동 · rename은 원본 경로도 확인한다. 기존 본문은 참고만 한다 — 최종 diff에 없는 설명(중간에 되돌린 변경 · 리뷰 반영 일지)은 지운다. 테스트 계획의 리뷰 라운드 기록 한 줄은 일지가 아니므로 남긴다.
3. **PR 직전 리뷰 요약을 최종 head에 맞춘다** — 본문 테스트 계획의 pre-pr-review 요약과 리뷰 라운드 기록이 지금 head 기준인지 확인한다. 요약 · 기록이 없거나 기록에 리뷰 head가 없으면 pre-pr-review를 리뷰 라운드 1단계부터 돈다. 기록의 리뷰 head가 지금 `headRefOid`와 다르면 처음부터 다시 돌지 않고, `git diff <리뷰 head>..<headRefOid>`(base를 다시 받았으면 리뷰 라운드 3단계의 merge · rebase 변형 — rebase면 기록의 base를 옛 base로, 명령의 `<수정 head>`를 `headRefOid`로 쓴다)를 바뀐 diff로 삼아 리뷰 라운드 4단계 「다시 여는 경우」를 따른다 — 그 diff가 설계 · 계약을 바꾸면 최종 리뷰를 다시 열고, 아니면 3단계만 받는다. base를 다시 받았는지는 `git merge-base --is-ancestor <리뷰 head> <headRefOid>`로 가린다 — 조상이 아니면 rebase · force push, 조상이고 그 사이 first-parent 이력에 merge 커밋이 있으면 merge다. merge 변형을 쓸 수 있는지(받아 온 쪽이 모두 PR base인지)도 그 3단계 조건으로 가린다 — 아니면 two-dot `git diff <리뷰 head>..<headRefOid>`를 바뀐 diff로 쓴다. rebase · force push 뒤라 리뷰 head 객체가 이 clone에 없고 `git fetch origin <리뷰 head 40자 SHA>`로도 받지 못하면(짧은 SHA는 원격 ref 이름으로 읽혀 받지 못한다) 바뀐 diff를 정할 수 없으니 1단계부터 돈다. 확정 🔴 가 나오면 본문 정리보다 먼저 알린다(코드 수정은 별도 요청 범위다).
4. **pr과 같은 형식으로 쓴다** — PR 본문 형식의 제목 규칙(`<type>(<scope>): <한글 요약> (<이슈 · 결정 · 리뷰 항목>)`), 절(배경 · 기존 문제점 · 변경 내용 · 제약사항 · 설계 결정 · 구조 다이어그램 · 관련 ERD · 테스트 계획 · 관련 컨텍스트), 설계 결정 생략 기준, 테스트 계획 네 체크 항목(유저 스토리 하네스 칸 포함), 링크 형식(저장소 파일은 전체 URL)을 따른다. 옛 양식의 「Test plan」 같은 절 이름은 형식의 이름으로 바꾼다. **별도 PR 문답을 반복하지 않는다.** 확인하지 못한 제약 · 설계 의도는 spec 인터뷰에서 필요한 부분만 보완해 기록한다.
5. **구조 다이어그램** — 본문 형식 「구조 다이어그램 — 판정과 작성 기준」으로 판정한다(pr 4와 같은 기준). 대상이면 최종 diff 의 실제 import · 호출 · `DEPENDS_ON` 에서 overview · 점검 표 · 바뀐 스코프별 상세를 그린다 — 기존 본문에 없으면 추가하고, 스코프가 namespace 로 갈리지 않았거나 경계 화살표에 계약 라벨이 없으면 다시 그린다.
6. **ERD** — 본문 형식 「관련 ERD — 판정과 작성 기준」으로 먼저 대상인지 판정한다(pr 5 · 6과 같은 기준). 대상이면 작성 기준을 지킨 Mermaid `erDiagram` 코드블록 · 변경 요약을 직접 넣고 정본 위치를 링크한다 — 기존 본문에 없으면 추가하고, 기준에 못 미치면(PK/FK 없음 · 경로 라벨 · 변경 표시 없음 · 고립 엔티티) 다시 그린다. 대상이 아닌데 들어 있는 ERD는 「해당 없음 — 사유」로 바꾼다. 정본 없이 관계를 만들어내거나 링크만 넣어 완료하지 않는다.
7. **반영** — 수정 요청에 원격 PR 편집이 포함되어 있으면 본문을 임시 UTF-8 파일에 실제 개행으로 저장해 `gh pr edit <번호> --body-file "<body-file>"`로 반영하고, 제목이 규칙과 다르거나 범위와 맞지 않으면 `--title`도 고친다. 반영 뒤 `gh pr view`로 렌더된 결과(구조 다이어그램 · ERD 블록 · 링크 · 체크 항목)를 확인한다. 초안만 요청받았으면 대화에서 전달한다. PR 내용 정리는 코드 변경 · push · merge 승인이 아니다.

spec 인터뷰에서 받은 답의 의미 · 뉘앙스를 보존한다. 코드에서 확인한 사실과 작성자의 설계 의도를 구분한다. PR이 없으면 없는 대상을 수정했다고 보고하지 않는다.

## 완료 조건

pr의 완료 조건을 그대로 쓴다. 기존 PR 이라 더 보는 것은 하나다 — 리뷰 요약 · 라운드 기록 · 검사 결과가 **지금 `headRefOid` 기준**이다(위 3).
