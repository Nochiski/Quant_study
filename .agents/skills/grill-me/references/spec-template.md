# [기능 이름] Spec

대상: <!-- 프론트 탭 id + page slice(예: `strategies` · `frontend/src/pages/research-strategies`) / backend 노드(예: `application/backtest_run`) / database 단계(예: `database/src/equity`) — spec 절차 0절 -->

<!-- 채울 정보가 없는 절은 지운다. -->

## 리뷰 요약

<!-- 이 절만 읽고 승인 · 반려 · 질문을 정할 수 있어야 한다. 상한 25줄 -->

### 핵심 설계 결정

<!-- 3~5개, 각 1~2줄(선택 + 이유). 실제로 대안이 있던 것만 -->

1.

### 리뷰어 판단 요청

<!-- 작성자가 확신 없는 결정 · trade-off, spec 리뷰에서 「판단 불가」로 남은 항목. 없으면 「없음」 -->

-

### 리뷰 기록

<!-- spec 리뷰를 했으면 리뷰 라운드 기록 한 줄. 안 했으면 이 절을 지운다 -->

## Context

<!-- 왜 만드는지 1~2문장. 관련 이슈 · PR(#번호) -->

## 유저 스토리 · e2e 기준선

<!-- 설계보다 먼저 쓴다. 스토리는 인터뷰로 유추하고 사용자 확인을 받는다. 형식 · ID · 상태 값은 docs/product/user-stories/README.md, e2e 연결 의무는 docs/contributing/user-story-harness.md. 사용자 동작이 바뀌지 않으면 표 대신 「해당 없음 — 이유」 -->

| US | 정동민으로서 …하고 싶다. 그래야 …할 수 있다. | 새 스토리 · 기존 수정 | 덮는 e2e (경로 :: 테스트 제목) | 기준선 (main) |
|---|---|---|---|---|
| US-<DM·SM·CS>-<nn> | | | `frontend/e2e/stories/<약자>.<주제>.spec.ts` :: … | 통과 / 기존 실패(원인) / 환경 문제 / 새로 만듦 |

**기존 실패**: <!-- 구현 시작 전에 고침 / 이슈 #N 으로 분리 -->

## 사용자 동작별 데이터 흐름

<!-- 동작마다: 화면 동작 → 호출 API → 서버 처리 → 쓰이고 바뀌는 곳 → 화면이 다시 읽는 것. sequenceDiagram 또는 표 -->

| 사용자 동작 | 호출 | 서버 처리 | 쓰이고 바뀌는 곳 | 화면이 다시 읽는 것 |
|---|---|---|---|---|
| | | | | |

## SoT · 책임 분리

<!-- 데이터마다 정본 · 쓰는 쪽 · 읽는 쪽 · 파생/캐시 갱신 규칙 · 레이어 경계. 새 사본 · 우회 경로를 만들지 않는다 -->

| 데이터 | 정본 (위치) | 쓰는 쪽 (모듈) | 읽는 쪽 | 파생 · 캐시와 갱신 규칙 |
|---|---|---|---|---|
| | | | | |

<!-- 저장 · 원장 관계가 바뀌면 mermaid erDiagram 을 여기 두고, 머지 뒤에는 PR 본문으로 옮긴다 -->

## Requirements

### 핵심 계약 (Must Have)

<!-- ≤5개 — 위반 시 데이터 손실 · 잘못된 성과 수치 · 주문 사고 · 계약 파괴로 이어지는 것만 -->

- [ ]

<details>
<summary>상세 규칙 (N개)</summary>

<!-- 나머지 Must Have. 「적절한」 · 「필요 시」 같은 모호어 금지 -->

- [ ]

</details>

### Must NOT

- [ ]

### 퀀트 위험

<!-- spec 절차 4절의 표에서 해당하는 것만 남기고, 각 줄을 Acceptance Criteria 항목과 잇는다. 기준은 각 정본 문서를 따른다. 하나도 해당하지 않으면 「해당 없음 — 이유」 한 줄 -->

- [ ] look-ahead · 날짜 · 당시 유니버스 · 결측(`docs/development/testing.md`, `backend/docs/development/package-boundary.md` 「Equity adapter」): 신호가 읽는 마지막 시각 —
- [ ] 홀드아웃 · 사전등록(`docs/development/holdout-window.md`): 결과 기록 방식 · 사전등록 여부 —
- [ ] 실행 설정 위치(`docs/product/user-stories/README.md` 제품 방향, `RunEnvironment`): 전략 문서에 실행 설정을 넣지 않는다 —
- [ ] 시도 수 · 실패 trial 보존 · 캐시 키(`docs/development/strategy-workbench-sot.md`) —
- [ ] database 결정(`database/docs/DECISIONS.md`): 인용하는 결정 ID · 상태 —

## Flow

<!-- 상태 전이 · 시퀀스 · 수명이 있으면 mermaid 1개 이상 + 캡션 2줄 -->

```mermaid
```

## Interface Contract

<!-- endpoint × 요청 × 응답 × 오류 코드는 표. 코드블록은 DTO · 시그니처만. 바꾸면 backend/openapi.json · 생성 SDK 재생성(frontend `npm run api:generate`)을 계획에 넣는다 -->

| 메서드 · 경로 | 요청 | 응답 | 오류 |
|---|---|---|---|
| `GET /api/v1/…` | | | |

### Side Effects

<!-- 저장 변경(SQLite · 결과 파일), 원장 읽기 · 쓰기, 외부 호출(AI 공급자 · 키움 모의 · 텔레그램), 파일 생성 등. 없으면 「없음」 -->

## Integration seams

<!-- ① 의존하는 다른 기능의 capability(다른 유스케이스의 outgoing port · facade, 다른 slice 의 index.ts) ② 그 capability 존재 여부(없으면 어느 spec 에 추가하나) ③ end-to-end 사용자 시나리오 1개 -->

## Acceptance Criteria

<!-- 「X 입력 시 Y 응답, Z 조건에서 W 오류」. 테스트할 수 있게, e2e · backend 테스트와 연결. 화면 기준은 스토리의 Given · When · Then 을 그대로 쓴다 -->

- [ ]

## Out of Scope

<!-- 이번에 하지 않는 것 -->

-
