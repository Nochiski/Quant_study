---
name: principles
description: 엔지니어링 원칙 24개의 목차 — 원칙 이름으로 작업 방향을 지시받을 때(「더하기 전에 빼기로 가」), 설계 · 리팩터 · 디버깅 · 검증처럼 여러 단계 작업을 시작할 때 「적용할 때」가 겹치는 원칙을 골라 읽는다.
metadata:
  source: cursor/plugins@35a90942a7f0 pstack/skills/principle-* (MIT — 고지는 THIRD-PARTY-NOTICES). 원칙 스킬 24개를 references/ 한 폴더로 묶고 원칙 이름을 한국어로 옮겼다. 원칙 본문은 원문 그대로이고, 목차 · 쓰는 법은 pstack 의 poteto-mode 「Principles」 절과 가이드 「Steer with principle names」에서 가져왔다. 이 저장소에 맞게 바꾼 것은 게이트 예시와, 타입 · 숫자 원칙 끝의 이 저장소 정본 안내 한 줄씩이다
---

# 원칙

원칙 이름은 지시어다. 이름 하나가 그 원칙의 규칙 전체를 가리키므로, 「더하기 전에 빼기로 가」 한 마디가 지시 한 문단보다 정확하게 방향을 바꾼다.

- 사용자가 원칙 이름을 부르면 그 원칙 파일을 끝까지 읽고 적용한다.
- 여러 단계 작업을 시작할 때 아래 「적용할 때」를 훑고, 겹치는 원칙 파일을 끝까지 읽는다.
- 답에는 적용한 원칙 이름과 그 원칙이 바꾼 결정을 함께 적는다. 바꾼 결정이 없는 인용은 적용하지 않은 것이다. 이번 세션에 읽지 않은 원칙은 인용하지 않는다.
- 원칙이 `AGENTS.md`의 게이트 · 안전 규칙과 부딪히면 `AGENTS.md`를 따른다. 예: 「사람을 기다리며 멈추지 않기」도 구현 전 범위 확인 · push 승인, `[tool.pyright]` · `[tool.ruff]` 설정 변경의 사용자 확인(`docs/development/code-style.md`), CI 전체 green 머지 조건을 건너뛰지 않는다.

## 얼마나 만들고 언제 다시 설계하나

| 원칙 | 원문 이름 | 적용할 때 |
|---|---|---|
| [게으름 규약](references/laziness-protocol.md) | Laziness Protocol | 리팩터할 때, diff 크기를 따질 때, 추상화 · 레이어 · 신호 전달을 더하고 싶을 때. 지우는 쪽, 문제를 푸는 가장 작은 변경 쪽으로 기운다 |
| [데이터 모양부터 정하기](references/foundational-thinking.md) | Foundational Thinking | 로직을 쓰기 전: 핵심 타입 · 자료 구조를 고를 때, 뼈대와 기능 작업의 순서를 정할 때, 동시에 도는 쪽들이 무엇을 공유하는지 물을 때 |
| [처음부터 다시 설계하기](references/redesign-from-first-principles.md) | Redesign From First Principles | 새 요구를 기존 설계에 넣을 때 |
| [전제부터 의심하기](references/attack-the-premise.md) | Attack the Premise | 같은 전제를 깐 수정이 둘 이상 같은 검사에서 실패했을 때. 다음 수정 전에 그 전제를 적고 직접 시험한다 |
| [더하기 전에 빼기](references/subtract-before-you-add.md) | Subtract Before You Add | 추가 · 리팩터 · 재작성의 순서를 정할 때. 죽은 코드 · 중복 검증 · 빈 참조를 먼저 지우고 단순해진 바탕 위에 짓는다 |
| [읽는 부담 줄이기](references/minimize-reader-load.md) | Minimize Reader Load | 따라가기 어려운 코드를 리뷰하거나 다듬을 때. 질문과 답 사이의 레이어 수와 머릿속에 들고 있어야 할 숨은 상태를 센다 |
| [최종 모양으로 바로 가기](references/outcome-oriented-execution.md) | Outcome-Oriented Execution | 단계 경계가 정해진 재작성 · 이전 중. 버릴 호환 코드로 중간 상태를 지키지 않고 목표 구조로 모은다 |
| [사용자 경험 먼저](references/experience-first.md) | Experience First | 제품 · UX · 기능 범위를 저울질할 때. 구현 편의보다 사용자 쪽, 거친 기능 여럿보다 다듬은 기능 몇 개 |
| [설계 후보 여럿 만들어 보기](references/exhaust-the-design-space.md) | Exhaust the Design Space | 코드베이스에 선례가 없는 UI 상호작용 · 구조 결정. 경쟁 프로토타입 2~3개를 나란히 비교한 뒤 정한다 |
| [도구를 만들어 하기](references/build-the-lever.md) | Build the Lever | 사소하지 않은 모든 작업(수정 · 이전 · 분석 · 점검). 손으로 하지 말고 그 일을 하거나 증명하는 도구(codemod · 스크립트 · 생성기 · 위임용 스킬)를 만든다 |

## 상태 · 검증 · 호환을 어디에 두나

| 원칙 | 원문 이름 | 적용할 때 |
|---|---|---|
| [규칙을 자료 구조로 담기](references/model-the-domain.md) | Model the Domain | 상태가 있는 로직을 쓸 때, 분기가 많거나 같은 모양 가정이 여러 파일에 반복될 때 |
| [경계에서만 검증하기](references/boundary-discipline.md) | Boundary Discipline | 검증 · 오류 처리 · 프레임워크 어댑터를 연결할 때. 시스템 경계(CLI · 설정 · 네트워크 · 외부 API)에 검사를 모으고 안쪽 타입은 믿는다 |
| [타입으로 막기](references/type-system-discipline.md) | Type System Discipline | 타입을 설계하거나 함수 시그니처를 리뷰할 때, 정적 타입 언어로 코드를 쓸 때 |
| [멱등하게 만들기](references/make-operations-idempotent.md) | Make Operations Idempotent | 크래시 · 재시작 · 재시도 속에서 도는 명령 · 생명주기 단계 · 처리 루프를 설계할 때 |
| [호출처 옮기고 옛 API 지우기](references/migrate-callers-then-delete-legacy-apis.md) | Migrate Callers Then Delete Legacy APIs | 옛 호출처가 남은 채로 새 내부 API 를 들일 때. 호환 레이어를 남기지 않고 같은 묶음에서 옮기고 지운다 |
| [잠그기 전에 나누기](references/separate-before-serializing-shared-state.md) | Separate Before Serializing Shared State | 동시에 도는 쪽들이 같은 파일 · 브랜치 · 키 · 상태 객체에 쓸 수 있을 때. 공유부터 없앤다 |

## 무엇을 증명으로 치나

| 원칙 | 원문 이름 | 적용할 때 |
|---|---|---|
| [실물로 확인하기](references/prove-it-works.md) | Prove It Works | 작업을 끝내고 완료라고 말하기 전. 대리 지표 · 자기 보고 · 「컴파일된다」가 아니라 실제 결과물로 확인한다 |
| [근본 원인 고치기](references/fix-root-causes.md) | Fix Root Causes | 디버깅할 때. 증상을 시스템이 처음 잘못한 곳까지 따라가 거기서 고친다 |
| [검증 가능한 단위로 나누기](references/sequence-verifiable-units.md) | Sequence work into verifiable units | 여러 단계 작업(일괄 수정 · 이전 · 비슷한 수정의 반복)과 커밋 · PR 을 쌓는 순서를 정할 때 |
| [구현 말고 동작 테스트하기](references/test-behavior-not-implementation.md) | Test Behavior, Not Implementation | 테스트를 쓰거나 고치거나 남길지 정할 때 |
| [숫자 설명하기](references/explain-the-number.md) | Explain the Number | 측정하기 전, 그리고 측정한 숫자(속도 향상 · 회귀 · 처리량 · 지연 · eval 결과)를 믿거나 보고하거나 그 숫자로 움직이기 전 |

## 위임을 어떻게 하나

| 원칙 | 원문 이름 | 적용할 때 |
|---|---|---|
| [컨텍스트 창 지키기](references/guard-the-context-window.md) | Guard the Context Window | 큰 출력 · 긴 파일 · 반복 읽기 · 병렬 계획으로 컨텍스트가 찰 때. 대량 읽기는 subagent 에 넘기고 메인에는 요약만 둔다 |
| [사람을 기다리며 멈추지 않기](references/never-block-on-the-human.md) | Never Block on the Human | 되돌릴 수 있는 작업에서 「X 해도 될까요?」를 묻고 싶을 때 |

## 메타

| 원칙 | 원문 이름 | 적용할 때 |
|---|---|---|
| [교훈은 구조로 남기기](references/encode-lessons-in-structure.md) | Encode Lessons in Structure | 같은 지시를 두 번째 쓰고 있을 때, 같은 지적이 반복될 때. 글을 더하지 말고 lint · 메타데이터 플래그 · 런타임 검사 · 스크립트로 만든다. 저장소 전체에 적용하려면 correct 스킬을 쓴다 |
