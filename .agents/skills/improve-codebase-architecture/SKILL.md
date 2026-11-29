---
name: improve-codebase-architecture
description: 코드베이스에서 얕은 모듈을 깊게 만들 후보를 찾아 before/after 도식이 든 HTML 보고서로 보여 주고, 사용자가 고른 후보를 grill-me 로 끝까지 따진다. 「구조 개선 후보 찾아 줘」 · 「아키텍처 개선」 · 「어디를 리팩터링하면 좋을까」 · 「improve-codebase-architecture」 요청에 쓴다. 이미 정한 리팩터링을 구현하는 데는 쓰지 않는다.
metadata:
  source: mattpocock/skills@4ae2317ddb22 skills/engineering/improve-codebase-architecture (MIT — 고지는 THIRD-PARTY-NOTICES). 한국어로 옮기고 ADR 대신 spec 「핵심 설계 결정」 · PR 본문 「설계 결정」 · `database/docs/DECISIONS.md`, 작은 단위 PR 규칙, turbot 의 레이어 게이트(`DEPENDS_ON` · `backend/tests/architecture/` · FSD lint)와 예시를 붙였다
---

# improve-codebase-architecture — 구조 개선 후보 찾기

구조의 마찰을 드러내고 **깊게 만들 기회** — 얕은 모듈을 깊은 모듈로 바꾸는 리팩터링 — 를 제안한다. 목표는 테스트하기 쉬움과 에이전트가 찾아가기 쉬움이다.

이 작업은 프로젝트의 도메인 모델과 공용 설계 어휘에 기댄다.

- 먼저 codebase-design 을 읽는다 — 어휘(**모듈** · **인터페이스** · **깊이** · **seam** · **adapter** · **leverage** · **지역성**)와 원칙(삭제 시험, 「인터페이스가 테스트 표면」, 「adapter 하나면 가정한 seam, 둘이면 진짜 seam」). 모든 제안에서 이 말을 그대로 쓰고 「컴포넌트 · 서비스 · API · 경계」로 바꿔 부르지 않는다.
- 루트 `GLOSSARY.md` 의 도메인 용어가 좋은 seam 에 이름을 준다. 진행 중 spec 의 「핵심 설계 결정」, 머지된 작업의 PR 본문 「설계 결정」(why 스킬로 찾는다), `database/docs/DECISIONS.md` 의 확정 항목, 레이어 규칙 문서가 허용한 간선은 이미 정한 것이라 다시 따지지 않는다. 지난 spec · 기획(`docs/superpowers/**` · `docs/planning/**`)은 그때의 기록이라 지금 정본으로 인용하지 않는다.

## 1. 살펴보기

**보기 전에 범위부터: YAGNI.** 모듈을 깊게 만들면 그 모듈의 앞으로의 변경이 쉬워진다. 그래서 최근에 많이 바뀐 곳에 무게를 더 준다. 어디를 볼지 먼저 정한다.

- 사용자가 방향(모듈 · 하위 시스템 · 아픈 곳)을 줬으면 그것을 받고 아래 추론은 건너뛴다.
- 아니면 커밋 이력(`git log --oneline`)을 넉넉히 거슬러 올라가 자주 바뀌는 파일 · 영역을 찾고, 그 경로부터 본다. 변경이 흩어져 뚜렷한 곳이 없으면 범위를 넓힌다.

먼저 용어집, 그 영역의 `AGENTS.md` · `README.md`(`backend/README.md` · `frontend/src/<layer>/README.md` · `database/README.md` 등), 레이어 규칙(`backend/docs/development/package-boundary.md` · `frontend/docs/development/fsd.md`), 진행 중 spec 의 「핵심 설계 결정」 · 관련 PR 본문 「설계 결정」을 읽는다.

그다음 새 컨텍스트의 서브에이전트에게 코드베이스를 걸어 보게 한다. 정해진 규칙대로 훑지 말고 자연스럽게 살피면서 마찰을 느끼는 곳을 적는다.

- 개념 하나를 이해하려고 작은 모듈 여럿을 오가야 하는 곳은?
- 모듈이 **얕은** 곳 — 인터페이스가 구현만큼 복잡한 곳은?
- 테스트하려고 순수 함수를 떼어 냈는데 진짜 버그는 그 함수를 부르는 방식에 숨은 곳(**지역성** 없음)은?
- 단단히 묶인 모듈이 seam 너머로 새는 곳은?
- 테스트가 없거나, 지금 인터페이스로는 테스트하기 어려운 곳은?
- backend 노드의 `facade/` 파일이 그대로 넘기기만 하는 곳(package-boundary 가 막는 pass-through), 책임에 비해 `DEPENDS_ON` 이 넓은 곳, frontend slice `index.ts` 가 내부를 거의 다 드러내는 곳은?

얕다고 의심되면 **삭제 시험**을 한다: 지우면 복잡함이 한 곳에 모이나, 그냥 옮겨 가나? 「모인다」가 찾는 신호다.

## 2. 후보를 HTML 보고서로 보이기

저장소에 아무것도 남지 않게, 혼자 열리는 HTML 파일 하나를 OS 임시 폴더에 쓴다. 임시 폴더는 `$TMPDIR`, 없으면 `/tmp`(Windows 는 `%TEMP%`)이고, 실행마다 새 파일이 되게 `<임시 폴더>/architecture-review-<timestamp>.html` 로 쓴다. 사용자에게 열어 주고(Linux `xdg-open <경로>`, macOS `open <경로>`, Windows `start <경로>`) 절대 경로를 알린다.

보고서는 레이아웃 · 스타일에 **CDN 의 Tailwind**, 도식에 **CDN 의 Mermaid** 를 쓴다. 관계가 그래프 모양이면(호출 그래프 · 의존성 · 시퀀스) Mermaid, 더 편집된 그림(질량 도식 · 단면 · 접기)이면 손으로 만든 CSS/SVG 를 쓰고 둘을 섞는다. 후보마다 **before/after 도식**을 둔다. 그림으로 보인다.

후보마다 카드 하나:

- **파일**: 관련 파일 · 모듈
- **문제**: 지금 구조가 왜 마찰을 만드나
- **해법**: 무엇이 바뀌는지 쉬운 말로
- **이득**: 지역성 · leverage 로, 그리고 테스트가 어떻게 나아지는지
- **Before / After 도식**: 나란히, 직접 그려서, 얕음과 깊게 만든 모습을 보인다
- **추천 강도**: `강함` · `살펴볼 만함` · `추측` 중 하나, 배지로

마지막에 **가장 먼저 할 것** 절을 둔다: 어느 후보를 먼저 하고 왜인지.

**도메인은 용어집 용어로, 구조는 codebase-design 어휘로 쓴다.** 용어집이 「현재 빌드」를 정의하면 「현재 빌드 해소 모듈」이라고 쓰지 「BuildResolver」 · 「빌드 서비스」라고 쓰지 않는다.

**이미 정한 설계 결정과 부딪히면**: 마찰이 그 결정을 다시 열 만큼 실제일 때만 드러낸다. 카드에 분명히 표시한다(경고 상자: 「PR #NNN 「설계 결정」 2(실행 계산은 `RunComputation` 하나) 와 부딪히지만 다시 볼 만하다 — 이유 …」). 정한 결정이 막는 이론상의 리팩터링을 다 늘어놓지 않는다.

HTML 뼈대 · 도식 패턴 · 스타일은 [html-report.md](references/html-report.md)다.

아직 인터페이스를 제안하지 않는다. 파일을 쓴 뒤 사용자에게 묻는다: 「어느 후보를 살펴볼까요?」

## 3. 따져 묻기

사용자가 후보를 고르면 grill-me 로 결정 트리를 함께 걷는다 — 제약, 의존성, 깊게 만든 모듈의 모양, seam 뒤에 둘 것, 살아남을 테스트.

결정이 정해지는 대로 그 자리에서 반영하고, domain-modeling 으로 도메인 모델을 최신으로 둔다.

- **깊게 만든 모듈의 이름이 용어집에 없는 개념인가?** 용어를 용어집에 더한다.
- **대화 중에 흐린 말을 좁혔나?** 그 자리에서 용어집을 고친다.
- **사용자가 무게 있는 이유로 후보를 버렸나?** 「다음 구조 리뷰가 이 후보를 다시 내지 않게 기록해 둘까요?」라고 묻는다. 나중에 살피는 사람이 같은 후보를 다시 내지 않으려면 그 이유가 꼭 필요할 때만 묻는다 — 「지금은 할 가치가 없다」 같은 일시적인 이유나 뻔한 이유는 넘긴다. 기록 위치는 domain-modeling 「결정 기록」이다.
- **깊게 만든 모듈의 인터페이스 대안을 보고 싶나?** codebase-design 의 design-it-twice 병렬 서브에이전트 방식을 쓴다.

## 4. 구현으로 넘길 때

- 리팩터링은 기능 변경과 섞지 않고 따로 PR 로 낸다(루트 `AGENTS.md`). 큰 파일 나누기 · 이동도 그 자체로 PR 하나다.
- 노드 사이 의존을 바꾸는 후보는 `facade/__init__.py` 의 `DEPENDS_ON` 과 `backend/docs/development/package-boundary.md` 의 허용 간선 설명을 같은 PR 에서 고친다. `backend/tests/architecture/` 게이트나 FSD lint(`frontend/eslint.config.js` 의 `layerRules`)에 예외를 더해 넘기지 않는다 — owner 나 방향을 다시 설계한다.
- 공용 API · 스키마가 바뀌면 구현 전에 spec 을 쓴다(grill-me 의 spec 절차). 내부 구조만 바뀌면 spec 없이 PR 「설계 결정」에 고른 모양과 이유를 적는다.
- 테스트를 옮기고 지우는 기준은 codebase-design 의 deepening 「테스트는 겹치지 말고 바꾼다」다.
