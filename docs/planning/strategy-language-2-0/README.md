# schema 1.2 · 그래프 표현 기획 패키지

기존 YAML 문법을 유지한 채 실행 설정을 UI로 편입하고(schema 1.2), 표현을 YAML과 그래프 둘로 고정해
그래프 표현 세 수준(파이프라인·레시피·고급 노드 캔버스)을 stacked PR로 구현하는 initiative의 기획
자료를 한곳에 보관한다.

## 문서 구성

- [설계 spec](../../superpowers/specs/2026-09-20-strategy-language-2-0-and-pipeline-canvas-design.md):
  결정(D1~D11), non-goal, 완료 정의, 대안. 이 initiative의 계약 SoT
- [WORKFLOW.md](./WORKFLOW.md): Phase별 PR scope packet(intent, acceptance, 계약 변경, 파일, non-goal)과
  Phase 종료 gate
- [PLAN.md](./PLAN.md): PR 상태, 리뷰·검증 결과를 계속 갱신하는 단일 진행 추적 파일
- [tools/update-plan-progress.ps1](./tools/update-plan-progress.ps1): PLAN.md frontmatter와 집계 표
  자동 갱신
- 원인 분석과 화면 시안: 디자인보드 <https://claude.ai/code/artifact/4f3d7f4d-95e2-4ad4-a29e-37c2ad49186d>

## 기준

- 실행 절차(scope packet → self-check → diff freeze → reviewer 1명 → 재검토 → APPROVE → merge)는
  [YAML Strategy Workbench WORKFLOW 12~14절](../strategy-workbench-yaml-ui/WORKFLOW.md)을 그대로
  따른다. 이 패키지는 절차를 복제하지 않는다.
- reviewer 서브에이전트는 Opus로만 배정한다.
- 각 PR은 직전 PR 브랜치를 base로 하는 stacked GitHub PR로 올린다. 스택 바닥은 `main`이다.
- WORKFLOW의 scope packet은 acceptance까지 적는다. Step 단위 TDD 절차(실패 테스트 → 구현 → 게이트)는
  구현자가 PR 착수 시 `현재 작업 Packet`에 적고 `superpowers:test-driven-development`를 따른다.
- `PLAN.md`가 진행 상태의 단일 기준이다. 상위 제품 milestone은 기존
  [Strategy Workbench 로드맵](../../superpowers/specs/2026-09-03-strategy-workbench-roadmap.md)이
  소유한다.
- WORKFLOW의 PR 범위를 바꾸면 먼저 변경 이유를 `PLAN.md` 변경 기록에 남긴다.
- 완성된 전략 템플릿·프리셋은 주 진입 경로에 넣지 않는다(제품 소유자 결정 2026-09-20). 예시 전략은
  튜토리얼 문서에만 둔다. 다만 팩터 카탈로그는 새 전략 단계별 안내(US-DM-13)의 재료로 주 진입 경로에
  쓴다(제품 소유자 결정 2026-10-19). 안내는 팩터 하나씩 담게 할 뿐 완성된 전략을 고르게 하지 않는다.

## 진행 상태 갱신 규칙

1. 작업 시작 전에 대상 PR을 `IN_PROGRESS`로 바꾸고 `현재 작업 Packet`을 갱신한다.
2. 구현자 검증이 끝나면 `SELF_CHECK`로 바꾸고 검증 명령과 결과를 기록한다.
3. diff를 고정한 뒤 새 리뷰 서브에이전트 한 명을 배정하고 `IN_REVIEW`로 바꾼다.
4. 수정이 생기면 같은 리뷰어가 재검토한다.
5. `APPROVED` 후 로컬 gate와 CI 전체 job이 green이면 merge하고 체크박스와 상태를 `MERGED`로 바꾼다.
   CI 전체 green 조건은 P3-03부터 예외 없이 적용한다(P2-03~P3-02 묶음의 `browser-e2e` red 허용은 끝났다,
   PLAN 현재 결정 2026-09-28 규칙 3).
6. PR row와 변경 기록을 수정한 뒤 `tools/update-plan-progress.ps1`을 실행한다.
7. Phase가 끝날 때마다 별도 서브에이전트로 SoT(`docs/development/strategy-workbench-sot.md`)와
   책임 분리(`backend/docs/development/package-boundary.md`, `frontend/docs/development/fsd.md`)를 점검하고 결과를 Phase exit에
   기록한다.
8. Phase 5 종료 시 완료 정의(spec 5절)의 아이디어 5개 e2e를 Phase exit에 기록한다.
