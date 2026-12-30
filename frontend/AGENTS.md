# Frontend — 에이전트 규칙

## 적용과 상태

이 파일은 `frontend/**`의 앱 정책이다. `CLAUDE.md`는 이 파일을 import하며 별도 규칙 본문을 갖지 않는다. CI 는 루트 `.github/workflows/ci.yml`의 `frontend` job(typecheck · lint · test · build · 생성물 diff)과 `browser-e2e` job(Windows Playwright)이다.

UI · 화면 · UX · 접근성 리뷰 요청에는 ui-ux-pro-max 를 우선 사용한다. 기존 디자인 기준(`design-system/strategy-workbench/MASTER.md`) · `shared/ui` 공용 부품 · 아래 앱 규칙을 기준으로 검토하며, 일반 추천만으로 화면을 새 스타일로 바꾸지 않는다.

## 상세 개발 규칙

| 문서 | 적용 내용 |
|---|---|
| [fsd](docs/development/fsd.md) | FSD 단방향 레이어, slice 격리 · public API, slice 이름 |
| [api-state](docs/development/api-state.md) | 생성 SDK 게이트웨이, 오류 코드 번역, 서버 · draft · UI 상태 소유 |
| [react-effects](docs/development/react-effects.md) | React 밖 콜백이 읽는 상태는 commit 시점에 동기화(`useCommittedRef`) |
| [ui-quality](docs/development/ui-quality.md) | primitive · 토큰 · 접근성 · i18n · raw metric |
| 루트 [code-style](../docs/development/code-style.md) 「주석」 절 | 새로 쓰는 주석 · 기존 주석 정리 · 억제 · 적용 범위(Python 과 같은 기준) |
| [testing](docs/development/testing.md) | 사용자 동작 · wire 경계 테스트, 프론트 경로의 쓰나 · 지우나, 공유 fixture owner, 사용자 동작의 수용 기준 e2e |

프론트도 루트 `AGENTS.md`의 strategy-workbench-sot(팩터 · 지표 공식 · 전략 validation 을 복제하지 않음)를 따른다.

## npm 과 FSD

- npm 과 `package-lock.json`을 유지한다. 재현 가능한 설치는 `npm ci`를 사용한다. 기술 스택 · 버전은 `package.json`을 기준으로 확인한다.
- FSD 의존 방향은 `app → pages → widgets → features → entities → shared`다. `npm run lint`의 `boundaries/dependencies` 규칙이 막는다. slice public API(`index.ts`) 우회는 린트가 막지 않으므로 리뷰로 지킨다.
- 모든 REST · SSE 호출은 `shared/api`의 생성 OpenAPI SDK 게이트웨이를 거친다. 생성 SDK(`src/shared/api/generated/`)와 `../backend/openapi.json`은 커밋되는 생성물이라 `npm run api:generate`로만 바꾼다. 두 생성물을 모두 바꾼 PR 은 main 을 merge 한 뒤 다시 생성해 CI 를 돌리고 머지한다 — 글자 병합이 stale 생성물을 남긴다.

## 검증 명령과 e2e

**`frontend/`에서** 실행한다.

```bash
# 백엔드 환경은 backend/AGENTS.md 「검증 명령과 기준」의 sync + maturin 두 줄로 맞춘다(api:generate · e2e 가 쓴다).
# `uv sync` 만 다시 하면 Rust 확장이 지워져 e2e 의 백테스트가 실패한다.
npm ci
npm run api:generate && git diff --exit-code -- ../backend/openapi.json src/shared/api/generated
npm run typecheck
npm run lint
npm run test
npm run build
npm run test:e2e          # Playwright 전체 게이트(백엔드 준비 필요, e2e/README.md)
```

- Node 는 CI 와 같은 22.18.0 을 쓴다(`.github/workflows/ci.yml`). Node 25 에서는 전역 `localStorage` 가 jsdom 것을 가려 vitest 일부가 `localStorage.getItem is not a function` 으로 실패한다 — 환경 실패이지 회귀가 아니다.
- UI · API · i18n 변경 시 관련 Playwright spec 의 test id · 문구 · API path 영향을 검색하고 함께 고친다. 스크린샷 기준을 갱신할 때는 `npm run test:e2e:update`(`--update-snapshots=changed`)로 바뀐 것만 갱신한다.
- 일부 e2e 만 돌릴 때 Windows 에서 `npm run test:e2e -- --grep "A|B"`는 `|`가 바뀌어 조용히 한쪽만 돈다. `node e2e/run-playwright.mjs --grep "A|B"`를 직접 부른다.
- 여러 checkout 에서 동시에 e2e 를 돌리면 다른 checkout 의 backend 를 물고 통과할 수 있다. `e2e/run-playwright.mjs`의 잠금 · 포트 규칙을 우회하지 않는다.
- opt-in project(`real-equity`, 실데이터 duckdb)는 릴리스 게이트에서 돌지 않는다. 그 테스트만으로 사용자 동작을 지킨다고 보지 않는다.
