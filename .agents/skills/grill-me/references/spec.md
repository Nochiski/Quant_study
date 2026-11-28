# spec 절차 — 묻고 spec 쓰기

grill-me 로 새 기능 · 공용 API · 저장 · 원장 스키마 변경을 물을 때 무엇을 묻고 spec 을 어떻게 쓰는지다. turbot 에서 spec 을 쓸 때 여기서 시작한다. 정책(spec 위치 · 「대상」 줄 · 인터뷰에서 확인할 것 · 저장과 변경)의 정본은 `docs/AGENTS.md` 「상세 스펙과 로컬 플랜」이고, 이 절차는 그 정책을 묻고 쓰는 순서다. 묻는 방식(라운드 · 선택 UI · 추천 답 · 사실은 직접 찾기 · 끝나는 조건)은 grill-me 본문을, 작성 형식은 [spec 템플릿](spec-template.md)을 따른다. 아래에서 가리키는 규칙 문서의 내용은 여기 옮겨 적지 않는다 — 그 문서가 정본이다.

이 절차의 원본은 portal301/michelo_backend_prototype 의 spec-plan 규칙 「유저 스토리 · e2e 먼저」 · 「Spec 작성 스타일」과 SPEC_TEMPLATE 이고, michelo.studio 를 거쳐 turbot 에 맞게 고쳤다.

## 0. 대상 영역 정하기

spec 템플릿 제목 아래 「대상」 줄에 적는다. 가장 좁은 영역을 고른다.

- **프론트 화면**: 왼쪽 내비의 탭 id 와 그 라우트의 page slice 다. 탭 id 는 `frontend/src/widgets/app-shell/ui/app-shell.tsx` 의 `RESEARCH` 항목 `key`(지금 `home` · `stockChart` · `strategies` · `backtests` · `experiments` · `factors`)이고, 설정은 `/settings` 다. 운영 묶음(`OPERATIONS`)은 아직 화면이 없는 placeholder 다. 라우트와 page 의 대응은 `frontend/src/app/router/routes.tsx` 에서 확인한다(예: `strategies` → `/research/strategies` → `frontend/src/pages/research-strategies`). 목록이 바뀌었을 수 있으니 매번 그 파일을 읽는다.
- **화면 없는 backend 계약**: `backend/src/strategy_workbench/<layer>/<responsibility>` 노드(예: `application/backtest_run`) 또는 실행 커널 `backend/src/backtest_engine` · `backend/rust/backtest_core` 다. 노드 · 방향 규칙은 `backend/docs/development/package-boundary.md` 다.
- **database 계약**: `database/` 의 해당 단계(원장 → stage → equity → factor_inputs → model → deliver)다. database 는 자기 결정 장부 `database/docs/DECISIONS.md` 와 자기 플랜 `database/docs/plans/` 를 커밋하는 관례를 그대로 쓴다 — 기본값 · 임계를 바꾸거나 인용하기 전에 그 장부에서 상태(확정 · 미확정 · 대체 · 폐기)를 확인하고, 미확정이면 grill-me 라운드로 묻는다.

먼저 읽는다: 관련 스토리(`docs/product/user-stories/stories/*.md` 의 `기능 영역` 줄로 찾는다), 그 페르소나(`docs/product/user-stories/personas.md`), 대상 영역 코드와 그 영역의 규칙 문서(`docs/development/` · `<앱>/docs/development/`). 지금 동작은 코드 · 테스트 · 규칙 문서에서 확인한다 — 지난 spec · 기획(`docs/superpowers/**` · `docs/planning/**`)은 그때의 기록이라 현재 정본으로 읽거나 인용하지 않는다. 진행 중인 initiative 의 PLAN · WORKFLOW 만 예외다. 이미 있는 스토리 · 데이터 관계는 질문하지 않고 확인만 한다.

## 1. 유저 스토리 — 인터뷰로 유추한다

사용자에게 「유저 스토리를 써 달라」고 하지 않는다. grill-me 라운드로 묻되, 아래 질문은 대개 앞 답에 기댄다 — 앞 답이 있어야 팔 수 있는 질문은 다음 라운드로 미루고, 앞 답에서 다음 질문을 판다. 코드 · 이슈에서 읽은 현재 흐름은 질문 재료로만 쓰고 답을 대신하지 않는다. 그 흐름으로 낸 추천 답은 짐작이라고 밝히고, 사용자가 받거나 고친 답만 스토리에 쓴다.

물을 것(앞 답에 기대는 순서):

1. **누가 쓰는가** — 페르소나 셋(정동민 `DM` · 한상목 `SM` · 김철수 `CS`) 중 누구인가, 그 사람의 지식 수준과 주로 쓰는 표현(AI 어시스턴트 · 그래프 · YAML · API)은 무엇인가. 셋에 맞지 않으면 새 페르소나를 `personas.md` 에 먼저 들일지 묻는다.
2. **지금 무엇이 불편하거나 막히는가** — 지금은 어떻게 하고 있고 어디서 멈추는가(페르소나의 「좌절 지점」과 대조한다).
3. **그때 무엇을 하려는가** — 목적, 끝났을 때 손에 쥐는 결과.
4. **어떻게 되면 성공인가** — 화면에서 확인할 수 있는 결과, 수치 · 시간 · 화면 상태.
5. **예외 · 실패 · 취소 때 무엇을 봐야 하는가** — 막힘 · 진단 문장 · 되돌리기 · 다른 화면 안내. 사용자에게 보이는 문장의 언어와 내용은 `docs/development/error-messages.md` 를 따른다.
6. **데이터를 어떻게 다루는가** — 무엇을 만들고 · 고치고 · 지우는지(전략 revision · 백테스트 run · 실험 시도 · 차트 선 등), 누가 같은 데이터를 쓰는지, 지우면 무엇이 같이 사라져야 하는지.

답이 모이면 스토리를 `docs/product/user-stories/README.md` 「스토리 형식」대로 만들어 보여 주고 확인 · 수정받는다.

> 정동민으로서 …하고 싶다. 그래야 …할 수 있다.

- 스토리 ID · 상태 값 · 수용 기준 쓰는 법(Given · When · Then, 화면에서 보이는 결과로)은 그 README 가 정본이다. ID 는 `US-<페르소나>-<두 자리>` 이고 그 페르소나 파일(`stories/<약자 소문자>.md`)에만 두며, 번호를 다시 쓰지 않는다. 이미 있는 스토리를 움직이면 새 스토리를 만들지 않고 그 스토리의 수용 기준을 고친다.
- 스토리와 설계가 README 첫머리의 제품 방향(2026-09-20 — 전략 언어에는 전략만, 실행 설정은 화면의 실행 설정, 템플릿 주도 흐름 금지 등)과 어긋나면 묻기 전에 그 어긋남을 드러낸다.
- 화면이 없는 backend · database 변경도 그 결과를 보는 사용자 흐름(백테스트 결과 · 실험 · 홈 시장 화면 · 모의 운용 보고)이 있으면 그 흐름으로 적는다. 사용자 동작이 바뀌지 않으면 스토리를 움직이지 않는다 — 하네스 규칙의 「해당 없음」이다.
- 확인받지 않은 스토리는 spec 안에서만 「초안 — 사용자 확인 필요」로 두고 스토리 파일에 쓰지 않는다.

## 2. e2e 목록 · 기준선 · 기존 실패

설계보다 먼저 끝낸다. 스토리와 e2e 를 잇는 의무(태그 · 위치 · 상태 올리기 · traceability 재생성)는 `docs/contributing/user-story-harness.md`, 태그 형식은 `docs/product/user-stories/README.md` 「스토리와 e2e 잇기」, 검사 명령은 같은 README 「검사 도구」가 정본이다.

1. **e2e 목록**: 스토리마다 덮는 브라우저 e2e 를 경로 · 테스트 제목으로 적는다. 이미 같은 흐름을 도는 e2e(`frontend/e2e/*.spec.ts` · `frontend/e2e/stories/`)가 있으면 태그만 더할 것을 적고, 없으면 새로 만들 `frontend/e2e/stories/<약자 소문자>.<주제>.spec.ts` 를 적는다 — 그 e2e 가 스토리의 수용 기준이다. opt-in project(`real-equity`)의 테스트는 수용 기준 e2e 로 세지 않는다.
2. **기준선**: 그 e2e 를 지금 main(또는 스택 base)으로 러너(`npm run test:e2e`, README 의 `--grep @US-…` 방식)로 돌리고 결과(통과 · 기존 실패와 원인 · 환경 문제)를 spec 에 남긴다. backend 전체 테스트와 동시에 돌리지 않는다. 화면 없는 계약이면 e2e 대신 그 계약을 지키는 backend · database 테스트(`docs/development/testing.md` 의 트리거 · 위치)를 적고 같은 방식으로 기준선을 남긴다.
3. **기존 실패 처리**: 구현 시작 전에 고치거나, 고치지 않을 것은 이슈로 올리고 spec 에 「기존 실패」로 분리한다.

이후 계약(HTTP 응답 · 오류 코드 · fixture)을 바꾸는 PR 은 영향받는 e2e 를 같은 PR 에서 고치고 머지 전에 다시 돌린다. 기대값을 깎거나 skip · fixme 로 넘기지 않는다.

## 3. 데이터 — 동작별 흐름과 SoT · 책임 분리

spec 은 다음 세 가지를 반드시 담는다.

1. **사용자가 이 영역을 어떻게 쓰는지** — 1단계의 스토리와 정상 · 실패 · 취소 흐름.
2. **사용자 동작에 따라 데이터가 어떻게 옮겨지는지** — 동작마다 「화면 동작 → 호출 API(`/api/v1/…`) → backend 처리(`adapters/inbound/http_api` → application → domain) → 어디에 무엇이 쓰이고 바뀌는지(`*_sqlite` 저장소 · `artifact_local` · equity 원장) → 화면이 무엇을 다시 읽는지」. Mermaid `sequenceDiagram` 또는 표. 저장 · 원장의 관계가 바뀌면 Mermaid `erDiagram` 을 spec 에 두고, 머지 뒤에는 PR 본문으로 옮긴다(turbot 에는 따로 둔 ERD 문서가 없다).
3. **그 데이터의 SoT 와 책임 분리** — 데이터마다 owner 모듈 · 쓰는 쪽 · 읽는 쪽 · 파생/캐시와 갱신 규칙(무효화 · 재계산 · 캐시 키) · 레이어 경계. 규칙의 정본은 `docs/development/strategy-workbench-sot.md`(owner 는 코드로 드러낸다, 캐시 키 구성, frontend 에 공식 · validation 복제 금지), backend 방향은 `backend/docs/development/package-boundary.md`, frontend 서버 상태와 API 는 `frontend/docs/development/api-state.md` 다.

인터뷰 6번 답과 기존 코드(라우트 · application 유스케이스 · outgoing port · 저장소 어댑터 · 프론트 entity query)를 대조해 owner 를 먼저 찾는다. 새 사본 · 파생 상태 · 우회 경로를 만들지 않고, owner 를 정하지 못하면 그 한계를 「리뷰어 판단 요청」에 올린다.

## 4. 퀀트 위험

연구 · 백테스트 · 운용 결과가 틀리게 보이는 위험을 spec 템플릿 「퀀트 위험」과 수용 기준에 적는다. 해당하는 것만 고르고, 기준의 내용은 정본 문서에서 읽는다.

| 위험 | 정본 | spec 에 적을 것 |
|---|---|---|
| look-ahead · 날짜 off-by-one · 생존 편향(당시 유니버스) · 결측을 0 으로 채우기 | `docs/development/testing.md` 「어떻게 쓰나」(퀀트 대표 버그), `backend/docs/development/package-boundary.md` 「Equity adapter」(PIT 공개일 · 랙 계약) | 신호가 어느 시각 값까지 읽는지, 공개일 · 랙을 어디서 지키는지, 그것을 깨뜨리는 입력의 수용 기준 |
| 홀드아웃 · 사전등록 | `docs/development/holdout-window.md` | 결과를 탐색으로 기록하는지, 앱에 날짜 관문을 다시 넣지 않는지, 실험이 홀드아웃을 쓰면 사전등록할 구간 · 판정 기준 · 여는 횟수 |
| 실행 설정이 전략 언어 밖에 있는가 · 비용 누락 | `docs/product/user-stories/README.md` 제품 방향, `backend/tests/architecture/test_run_environment_ownership.py` | 유니버스 · 기간 · 수수료 · 세금 · 슬리피지 같은 값을 전략 문서가 아니라 실행 설정(`RunEnvironment`)이 소유하는지, 성과 수치가 비용을 뺀 값인지 |
| 시도 수 · 실패 trial 보존 | `docs/development/strategy-workbench-sot.md` 「금지」 | 실패 · pruned 시도를 결과에서 지우지 않는지, 캐시 · 지문 키에 무엇이 들어가는지 |
| database 기본값 · 임계 | `database/docs/DECISIONS.md` | 인용하는 결정 ID 와 그 상태, 미확정이면 사용자 답 |

## 5. 설계 · 계약 · 접점

- 설계 결정은 결정 트리로 놓고 grill-me 라운드로 묻는다. 용어가 갈리면 domain-modeling 으로 루트 `GLOSSARY.md` 에 정한다.
- **Integration seams** 를 반드시 적는다: ① 이 기능이 쓰는 다른 기능의 capability(다른 유스케이스의 outgoing port · facade, 다른 FSD slice 의 `index.ts`), ② 그 capability 가 이미 있는지(없으면 어느 spec 에 더하는지 — 같은 PR 이나 선행 spec), ③ 다른 영역을 거치는 end-to-end 사용자 시나리오 1개. 다른 기능의 공용 API 를 그 기능의 spec 없이 바꾸지 않는다. 새 application → application 화살표가 필요하면 `package-boundary.md` 의 허용 조건을 먼저 확인한다.
- 상태 전이 · 시퀀스 · 수명은 Mermaid 1개 이상 + 캡션 2줄. endpoint × 요청 × 응답 × 오류 코드는 표. 코드블록은 DTO · 시그니처만. HTTP 계약을 바꾸면 `backend/openapi.json` 과 생성 SDK 를 `frontend` 에서 `npm run api:generate` 로 다시 만드는 것까지 계획에 넣는다.
- 수용 기준은 「X 입력 시 Y 응답, Z 조건에서 W 오류」처럼 테스트할 수 있게 쓰고 e2e · backend 테스트와 연결한다. 범위 밖(Out of Scope)은 구현하지 않는다.

## 6. 작성 스타일 (리뷰어가 승인하는 문서)

- **리뷰 요약이 맨 위**다(상한 25줄): 핵심 설계 결정(실제로 대안이 있던 것만, 각 1~2줄 — 선택 + 이유), 리뷰어 판단 요청(없으면 「없음」), spec 리뷰를 했으면 리뷰 기록 한 줄(8절). 이 절만 읽고 승인 · 반려 · 질문을 정할 수 있어야 한다.
- **Must Have 이층화**: 핵심 계약 ≤5개(위반 시 데이터 손실 · 잘못된 성과 수치 · 주문 사고 · 계약 파괴), 나머지는 `<details><summary>상세 규칙 (N개)</summary>` 로 접는다.
- 리뷰 요약의 문장을 본문에서 되풀이하지 않는다. 채울 정보가 없는 템플릿 절은 지운다.
- 모호어 금지 — 「적절한」 · 「필요 시」 대신 수치 · 동작을 쓴다.
- 번역투 금지 — 영어 개념어를 직역하지 않는다(하류/상류 · 찢어진 쓰기 · 물질화 · 래치 · 배선 · 여정 등 대신 원어나 구체 대상). 이중 피동 · 명사화(「~되어진다」 · 「검증을 수행한다」) 금지. 저장 전에 이 목록으로 본문을 한 번 점검한다.

## 7. 저장 · 갱신

정본은 `docs/AGENTS.md` 「저장과 변경」이다. 이 절차에서 할 일만 적는다.

- 새 spec 은 저장소 루트 `.local/specs/YYYY-MM-DD-<change>.md` 에 쓴다(`.gitignore` 가 `/.local/` 을 뺀다). 구현 전에 확정하고, 진행 중에 결정이 바뀌면 그 spec 을 고친다. `docs/planning/**` · `docs/superpowers/**` 에 새 spec 을 더하지 않는다.
- 그 동작을 넣는 PR 에서 spec 에만 있는 것을 옮긴다: 계약은 테스트 · 게이트(`backend/tests/architecture/` · `backend/tests/contract/` 등)로, 확정한 스토리 · 수용 기준 · e2e 연결은 `docs/product/user-stories/stories/<약자>.md` 와 태그로(traceability 표는 `uv run python -m quant_study_dev.user_story_trace --write` 로 다시 쓴다), 데이터 흐름 · ERD · 설계 결정은 PR 본문으로, database 결정은 `database/docs/DECISIONS.md` 로. 문서 · 주석 · PR 본문은 로컬 spec 을 링크하지 않는다.
- 실행 플랜은 선택이며 `.local/plans/` 에 둔다. PR 은 이 spec · 최종 diff · 실제 검증 결과로 pr 스킬이 쓴다.

## 8. spec 리뷰

spec 을 구현 전에 리뷰할 때는 pre-pr-review 의 리뷰 라운드로 돈다. spec 은 git 에 없으니 리뷰 head 대신 **리뷰 사본**을 쓴다 — 리뷰를 맡길 때마다 spec 을 `.local/specs/review/YYYY-MM-DD-<change>.r<N>.md`(N 은 1부터)로 복사하고, 리뷰어 · 검증자 · 확인 리뷰어는 그 사본을 읽는다(코드 사실은 리뷰할 때의 base 40자 SHA 로 읽는다). 수정 확인 단계의 수정 diff 는 `git diff --no-index <첫 수정 전 사본> <새 사본>` 이다. 비교 범위는 spec 파일이다. 라운드 기록은 spec 의 「리뷰 요약」에 한 줄로, 판단 불가 항목은 「리뷰어 판단 요청」에 남긴다. 첫 단계에서 먼저 깊게 볼 관점은 셋이고, 셋을 병렬로 맡긴다.

| 리뷰어 | 먼저 볼 관점 | 묻는 것 |
|---|---|---|
| A | 설계 · 사실 대조 | spec 이 기대는 코드 · 원장 계약(`database/docs/`) · 외부 문서의 사실이 맞는가, 고른 설계가 기존 owner · `DECISIONS.md` 확정 결정과 충돌하지 않는가 |
| B | 수용 기준 · e2e · 퀀트 위험 | 수용 기준을 테스트할 수 있는가, 스토리마다 e2e · 기준선이 있는가, 4절의 해당 위험이 수용 기준에 있는가, 범위 제외가 분명한가 |
| C | 데이터 흐름 · SoT · 책임 분리 | 동작별 데이터 흐름과 owner · 쓰는 쪽 · 읽는 쪽이 3절대로 적혔는가, 새 사본 · 우회 경로 · 선언되지 않은 의존 화살표가 없는가 |

🔴 는 구현 전에 고치지 않으면 계약이 틀리거나 구현이 막히는 결함이다. 문체 · 용어 지적은 🟡 이하다. 판정 기준은 review-code Step 3 · 4 를 spec 에 맞춰 쓴다 — 「도달할 수 있는 경로」는 「spec 의 다른 절 · 범위 제외가 막지 않는다」로, 「실행 근거」는 「코드 · 문서에서 그 사실을 확인했다」로 읽는다.

## 완료 조건

- 대상 영역이 적혀 있고, 프론트 화면이면 탭 id · page slice 를 코드에서 확인했다.
- 스토리가 사용자 확인을 받았다(또는 초안 표시가 남아 있다). 사용자 동작이 바뀌지 않으면 「해당 없음」과 이유가 있다.
- 스토리마다 e2e 와 기준선이 있다(화면 없는 계약은 그 계약의 테스트와 기준선).
- spec 에 사용 방식 · 동작별 데이터 흐름 · SoT 와 책임 분리가 있다.
- 4절에서 해당하는 퀀트 위험이 수용 기준과 이어져 있다(해당 없음이면 그 판단을 한 줄 남긴다).
- Integration seams 3항목과 테스트 가능한 수용 기준이 있다.
