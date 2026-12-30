# 유저 스토리 추적 표

스토리 → e2e 테스트 → 상태 → 담당 PR·e2e 담당 PR을 한눈에 보는 색인이다. 스토리의 문구·상태·담당 PR은
[stories/](./stories/)가, 어느 테스트가 어느 스토리를 지키는지는 e2e의 `@US-*` 태그가 소유한다.

아래 두 표는 그 둘에서 만든다. **손으로 고치지 않는다.** 스토리나 태그를 바꾼 뒤 저장소 루트에서
다시 쓴다.

```text
uv run python -m quant_study_dev.user_story_trace --write
```

CI `browser-e2e` job의 스토리 확인 단계가 이 표와 스토리 파일·e2e 태그가 글자 하나까지 같은지 검사한다.
담당 PR ID는 계획마다 접두사가 다르다. `P1-03` 같은 `P*`는 [strategy-language-2-0 WORKFLOW](../../planning/strategy-language-2-0/WORKFLOW.md),
`V1-01` 같은 `V*`는 [validation-lab WORKFLOW](../../planning/validation-lab/WORKFLOW.md)의 PR ID다. 계획 문서에 없는
PR은 GitHub 번호(`#123`)로 적는다.

<!-- USER-STORY-TRACE:START -->
### 상태 요약

| 페르소나 | `구현됨-e2e` | `구현됨-e2e없음` | `예정` | `미계획` | 합계 |
|---|---:|---:|---:|---:|---:|
| 김철수 | 21 | 2 | 0 | 1 | 24 |
| 정동민 | 20 | 0 | 0 | 0 | 20 |
| 한상목 | 19 | 1 | 0 | 1 | 21 |
| 합계 | 60 | 3 | 0 | 2 | 65 |

### 스토리별 추적

| 스토리 | 페르소나 | 제목 | 상태 | 담당 PR | e2e 담당 | e2e (파일 :: 테스트) |
|---|---|---|---|---|---|---|
| US-CS-01 | 김철수 | 그래프 편집기에서 노드를 더하고 다시 이어 팩터 계산을 바꾼다 | `구현됨-e2e` | — | — | `frontend/e2e/workbench.workflow.spec.ts` :: adds a node in the Graph editor, rewires an input, refreshes the plan and saves |
| US-CS-02 | 김철수 | 두 원천 필드를 가공한 파생 팩터를 정의하고 기존 팩터와 결합한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.derived-factor.spec.ts` :: US-CS-02 두 원천 필드를 나눈 파생 팩터를 모멘텀과 결합해 계획·추적을 확인하고 백테스트한다 |
| US-CS-03 | 김철수 | 중간값 추적과 실행 계획으로 계산과 공개 시점을 검증한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.debugger-scroll.spec.ts` :: US-CS-03 연결 실패 상태도 추적 입력 끝과 복귀 행동을 창 안에서 읽는다<br>`frontend/e2e/stories/cs.debugger-scroll.spec.ts` :: US-CS-03 작은 분할 기록과 무관하게 세 화면에서 추적하고 편집으로 복귀한다<br>`frontend/e2e/stories/cs.derived-factor.spec.ts` :: US-CS-02 두 원천 필드를 나눈 파생 팩터를 모멘텀과 결합해 계획·추적을 확인하고 백테스트한다<br>`frontend/e2e/stories/cs.masked-trace.spec.ts` :: US-CS-03 원장이 가린 신용잔고 칸을 건넌 노드 값과 그 원시 셀을 원장이 가림으로 본다<br>`frontend/e2e/stories/cs.parameter-trace.spec.ts` :: US-CS-03 실험의 선택값을 현재 문서의 미리보기와 추적에 적용하고 기본값으로 돌아간다<br>`frontend/e2e/stories/cs.parameter-trace.spec.ts` :: US-CS-03 좁고 낮은 다크 화면에서 선택값 출처와 평가 결과를 읽고 기본값으로 돌아간다<br>`frontend/e2e/stories/strategy-tie-breaker.spec.ts` :: 주 점수가 같을 때 선언한 보조 팩터와 방향으로 선정한다<br>`frontend/e2e/workbench.workflow.spec.ts` :: creates, recovers, validates, versions, traces and backtests<br>`frontend/e2e/workbench.workflow.spec.ts` :: 레시피에서 추가·수정·이동·삭제를 되돌리고 좁은 화면과 뒤로가기를 유지한다 |
| US-CS-04 | 김철수 | AI에게 팩터 자료 조사와 파라미터 조정안을 맡긴다 | `구현됨-e2e` | — | — | `frontend/e2e/assistant.workflow.spec.ts` :: 검색 상한에 닿은 턴은 검색 칩 대신 안내 문구를 보이고 새로고침해도 같다<br>`frontend/e2e/assistant.workflow.spec.ts` :: 검색 출처를 링크로 보이고 검증에 실패한 턴은 실패 문구로 끝난다<br>`frontend/e2e/assistant.workflow.spec.ts` :: 팩터 그래프를 바꾸는 제안도 적용 후 백테스트가 팩터 계획 조회를 기다려 실행한다 |
| US-CS-05 | 김철수 | 단위가 다른 팩터를 결합 전에 정규화한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.signal-semantics.spec.ts` :: US-CS-05 1.1 업그레이드는 none과 원시 기여도를 보존한다<br>`frontend/e2e/stories/cs.signal-semantics.spec.ts` :: US-CS-05 기본 순위와 세 정규화의 기여도·합계 및 단위 경고를 추적한다 |
| US-CS-06 | 김철수 | 거래대금 상위 20% 같은 횡단면 필터와 변동성 역가중을 쓴다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.signal-semantics.spec.ts` :: US-CS-06 100종목 상위 20%의 20개 통과·80개 순위 탈락을 구분한다<br>`frontend/e2e/stories/cs.signal-semantics.spec.ts` :: US-CS-06 변동성은 역가중에만 쓰이고 알파가 없으면 compile을 막는다 |
| US-CS-07 | 김철수 | 노드 캔버스에서 끌어서 잇고 되돌린다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/node-canvas.spec.ts` :: 노드 캔버스 배선·키보드·취소·배치·YAML undo가 같은 원문을 지킨다<br>`frontend/e2e/stories/node-canvas.spec.ts` :: 캔버스의 같은 진단을 다시 선택하면 해당 노드와 인스펙터를 드러낸다 |
| US-CS-08 | 김철수 | 파생 팩터를 저장해 두고 다른 전략에서 다시 쓴다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.factor-library.spec.ts` :: US-CS-08 파생 팩터를 내 팩터로 저장해 다른 전략에서 꺼내 쓰고, 새 버전은 알림을 보고 바꾼다 |
| US-CS-09 | 김철수 | 워크포워드 실험으로 표본 밖 성과를 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.robustness-check.spec.ts` :: US-DM-11 US-CS-09 한 번 돌린 결과에서 튼튼한지 확인하기로 시도 수를 먼저 보고 실험을 걸면, 끝난 뒤 표본 밖 곡선·유지율과 추천 후보(또는 추천하지 않는 이유)가 카드에 채워진다 |
| US-CS-10 | 김철수 | 파라미터 지도에서 고원을 확인하고 후보를 고른다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.candidate-map.spec.ts` :: US-CS-10 좁고 낮은 다크 화면에서 키보드로 후보를 기록하고 결과 근거를 읽는다<br>`frontend/e2e/stories/cs.candidate-map.spec.ts` :: US-CS-10 지도에서 설정을 비교하고 이유와 후보를 기록한 뒤 결과 검증 카드로 이동한다 |
| US-CS-11 | 김철수 | 비용을 현실적으로 잡고 운용 금액별 용량을 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.validation-reports.spec.ts` :: US-CS-11 용량 확인은 시도 수를 늘리지 않고 금액별 비용과 한계 사유를 보인다 |
| US-CS-12 | 김철수 | 팩터 회귀로 진짜 알파가 남는지 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.validation-reports.spec.ts` :: US-CS-12 실제 mock의 관측 부족과 별도 합성 회귀 숫자·근거를 구별해 읽는다 |
| US-CS-13 | 김철수 | 기준을 먼저 적고 홀드아웃을 한 번만 연다 | `미계획` | — | — | — |
| US-CS-14 | 김철수 | 빈 칸을 정한 값으로 채워 결측 규칙을 팩터 안에 적는다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.fill-node.spec.ts` :: US-CS-14 빈 칸은 채운 값으로, 원장이 가린 칸은 채우지 않은 채로 추적에서 본다 |
| US-CS-15 | 김철수 | 홈 시장 숫자가 어떤 정의로 계산됐는지 확인한다 | `구현됨-e2e없음` | — | — | — |
| US-CS-16 | 김철수 | 판정 구간을 끌어 국면을 보고 채널을 첫 점부터 만든다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.stock-chart-auto.spec.ts` :: US-CS-16 판정 구간을 끌거나 Shift+끌기로 새로 그어 국면 판정을 보고, 박스권이면 수평 구간을 권받고, 하락 판정에서 첫 점을 골라 추천 채널을 추가한다<br>`frontend/e2e/stories/cs.stock-chart-auto.spec.ts` :: US-CS-16 패널이 미리보기로 그린 채널은 차트에 추가를 누르지 않고 가로선 도구를 골라도 남고, 가로선과 함께 새로고침 뒤에도 남는다 |
| US-CS-17 | 김철수 | 자동 수평 구간·되돌림을 만들고 근거를 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.stock-chart-auto.spec.ts` :: US-CS-17 수평 구간과 되돌림을 만들어 구간별로 켜고 끄고, 근거 패널에서 기준점·생긴 날·레벨을 보고 내 선으로 복사한다 |
| US-CS-18 | 김철수 | 내 선과 자동 후보가 겹치는 가격대를 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.stock-chart-auto.spec.ts` :: US-CS-18 내가 그은 수평선과 자동 되돌림이 겹치는 가격대를 중첩 근거로 보고, 내 선을 빼면 그 중첩이 사라진다 |
| US-CS-19 | 김철수 | 원장의 지분·자사주·주식 수·배당과 고가·저가를 팩터 재료로 쓴다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.ledger-fields.spec.ts` :: US-CS-19 최대주주 지분율 필드로 팩터를 만들면 검증을 통과하고 추적 원시 데이터에 종목마다 값이 보인다 |
| US-CS-20 | 김철수 | 공매도 금지 기간에 롱숏 전략의 숏이 왜 비었는지 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.short-sale-ban.spec.ts` :: US-CS-20 공매도 금지 첫날부터 숏 후보에 공매도 금지 사유가 보이고 백테스트 결과가 비운 횟수를 알린다 |
| US-CS-21 | 김철수 | 필드를 묶음과 검색으로 찾아 고른다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.field-picker.spec.ts` :: US-CS-21 레시피와 노드 설정에서 필드를 검색해 묶음별 목록에서 키보드로 고른다 |
| US-CS-22 | 김철수 | 최근 값에 무게를 둔 이동평균을 팩터에 쓴다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.ema-operator.spec.ts` :: US-CS-22 지수이동평균을 팔레트에서 읽고 집계 기간의 네 배 이력으로 계산한 값을 계획과 추적에서 본다 |
| US-CS-23 | 김철수 | 청산 규칙을 진입 조건과 따로 적어 손절·익절·보유 기간으로 판다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/cs.exit-rules.spec.ts` :: US-CS-23 청산 규칙을 적으면 검증·카드·문제 목록에 보이고, 추적에서 청산 사유와 보유 종목을 본다 |
| US-CS-24 | 김철수 | 조건을 지날 때마다 종목이 얼마나 남는지 보고 팩터 식을 문장으로 읽는다 | `구현됨-e2e없음` | — | — | — |
| US-DM-01 | 정동민 | AI 공급자를 한 번 연결해 둔다 | `구현됨-e2e` | — | — | `frontend/e2e/assistant.workflow.spec.ts` :: 설정에서 공급자를 등록하면 활성이 되고 키는 꼬리 4자리만 남는다 |
| US-DM-02 | 정동민 | 모르는 말을 전략 화면에서 바로 묻는다 | `구현됨-e2e` | — | — | `frontend/e2e/assistant.workflow.spec.ts` :: 사이드바 질문에 답이 스트리밍되고 새로고침해도 이력과 진행 중 턴이 이어진다 |
| US-DM-03 | 정동민 | 말로 한 아이디어를 AI가 전략으로 바꿔 주고 바로 백테스트한다 | `구현됨-e2e` | — | — | `frontend/e2e/assistant.workflow.spec.ts` :: 제안 카드를 미리 보고 적용하고 실행 취소·다시 실행한 뒤 적용 후 백테스트가 실행 화면까지 간다<br>`frontend/e2e/stories/dm.ai-new-strategy.spec.ts` :: US-DM-03 AI 창과 계약 서랍을 어느 입구로 펼쳐도 머리 줄이 펼친 자리에서 눌린다<br>`frontend/e2e/stories/dm.ai-new-strategy.spec.ts` :: US-DM-03 빈 새 전략에서 AI에게 아이디어를 말해 받은 전략을 적용하고 백테스트한다<br>`frontend/e2e/stories/dm.sidebar-scrollbar.spec.ts` :: US-DM-03 스크롤바가 폭을 차지하는 창에서도 AI 창이 흔들리지 않는다 |
| US-DM-04 | 정동민 | 백테스트 결과에서 핵심 숫자와 자산 곡선을 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.backtest-result.spec.ts` :: US-DM-04 저장한 전략을 백테스트하면 결과 한눈에·두 축 카드·자산 곡선이 보인다<br>`frontend/e2e/stories/sm.version-check.spec.ts` :: US-DM-04 US-DM-10 US-SM-03 결과 화면이 이 실행의 맥락과 종목 쏠림을 보이고, 규칙 고치기로 간 편집기가 실행 설정을 이어받아 메모와 함께 저장하고 백테스트한다 |
| US-DM-05 | 정동민 | 기간·유니버스·수수료·슬리피지를 전략 밖 실행 설정에서 정한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.layout-polish.spec.ts` :: US-DM-05 밝은·어두운 데스크톱과 좁은 화면에서 실행 설정을 읽고 키보드로 여닫는다<br>`frontend/e2e/stories/dm.run-environment.spec.ts` :: US-DM-05 날짜 칸에 숫자를 이어 치거나 대시를 넣어 쳐도 그 날짜가 들어가고, 덜 친 날짜는 칸이 알려 준다<br>`frontend/e2e/stories/dm.run-environment.spec.ts` :: US-DM-05 실행 설정에서 기간만 바꿔 다시 돌려도 전략은 그대로이고 실행 기록에 바꾼 기간이 남는다 |
| US-DM-06 | 정동민 | 화면의 말과 오류 문장을 쉬운 한글로 읽는다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.readable-korean.spec.ts` :: US-DM-06 결과 파일을 읽을 수 없는 완료 실행은 결과 화면이 다시 실행하라고 말하고 결과를 다시 묻지 않는다<br>`frontend/e2e/stories/dm.readable-korean.spec.ts` :: US-DM-06 그래프 편집 화면은 노드 종류·연산자·필드를 한글 이름과 설명으로 보이고 삭제 거부를 노드 이름으로 말한다<br>`frontend/e2e/stories/dm.readable-korean.spec.ts` :: US-DM-06 실패한 옛 실행은 백테스트 이력과 결과 화면에서 같은 한글 문장으로 보이고 재실행 거절은 고칠 곳을 말한다<br>`frontend/e2e/stories/dm.readable-korean.spec.ts` :: US-DM-06 필드 이름을 틀리거나 1.0 문법을 쓰면 문제 목록이 한글로 고칠 방법을 말한다<br>`frontend/e2e/stories/dm.readable-korean.spec.ts` :: US-DM-06 한 번도 사지 않은 실행과 데이터가 모르는 벤치마크는 실패 문장이 고칠 곳을 말한다 |
| US-DM-07 | 정동민 | 빈 문서에서 그래프 화면만으로 전략을 만들어 백테스트한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/graph-ideas.spec.ts` :: 그래프만으로 12-1 모멘텀을 만들어 정본 hash로 백테스트한다<br>`frontend/e2e/stories/graph-ideas.spec.ts` :: 그래프만으로 거래대금 상위 20%와 모멘텀을 만들어 백테스트한다<br>`frontend/e2e/stories/graph-ideas.spec.ts` :: 그래프만으로 변동성 역가중을 만들고 참조 이름을 한 번에 되돌린다<br>`frontend/e2e/stories/graph-ideas.spec.ts` :: 그래프만으로 이평 돌파와 선언형 보조 모멘텀을 만들어 백테스트한다<br>`frontend/e2e/stories/graph-ideas.spec.ts` :: 그래프만으로 저PBR·고ROE와 자본총계 필터를 만들어 백테스트한다 |
| US-DM-08 | 정동민 | 백테스트 결과를 AI에게 쉬운 말로 풀어 달라고 한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.result-explain.spec.ts` :: US-DM-08 완료된 백테스트 결과에서 AI에게 좋은 결과인지 물으면 지표 뜻과 벤치마크 비교를 쉬운 말로 답한다 |
| US-DM-09 | 정동민 | AI 제안을 적용한 뒤 버튼 한 번으로 되돌린다 | `구현됨-e2e` | — | — | `frontend/e2e/assistant.workflow.spec.ts` :: 제안 카드를 미리 보고 적용하고 실행 취소·다시 실행한 뒤 적용 후 백테스트가 실행 화면까지 간다 |
| US-DM-10 | 정동민 | 결과가 운으로 설명되는지 쉬운 말로 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.run-validation.spec.ts` :: US-DM-10 1440px에서 원래 통계·키보드 근거·조회 오류를 구별한다<br>`frontend/e2e/stories/dm.run-validation.spec.ts` :: US-DM-10 360px에서 원래 통계·키보드 근거·조회 오류를 구별한다<br>`frontend/e2e/stories/sm.version-check.spec.ts` :: US-DM-04 US-DM-10 US-SM-03 결과 화면이 이 실행의 맥락과 종목 쏠림을 보이고, 규칙 고치기로 간 편집기가 실행 설정을 이어받아 메모와 함께 저장하고 백테스트한다 |
| US-DM-11 | 정동민 | 버튼 하나로 지금 설정이 튼튼한지 확인한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.robustness-check.spec.ts` :: US-DM-11 US-CS-09 한 번 돌린 결과에서 튼튼한지 확인하기로 시도 수를 먼저 보고 실험을 걸면, 끝난 뒤 표본 밖 곡선·유지율과 추천 후보(또는 추천하지 않는 이유)가 카드에 채워진다 |
| US-DM-12 | 정동민 | AI 결과 설명에서 검증 근거와 한계를 함께 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.result-validation-ai.spec.ts` :: US-DM-12 AI에게 결과를 믿어도 되는지 물으면 검증 카드의 PSR·DSR 원래 수치와 조회 시점을 함께 답한다<br>`frontend/e2e/stories/dm.result-validation-ai.spec.ts` :: US-DM-12 후보로 고른 뒤 계열 시도가 늘어난 결과에서 AI는 지금 원장 기준과 고를 당시 기준을 나눠 답한다 |
| US-DM-13 | 정동민 | 새 전략을 단계별 안내를 따라 만든다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.strategy-guide.spec.ts` :: US-DM-13 새 전략을 단계별로 고르면 같은 전략 문서가 만들어지고 편집기에서 이어 쓴다<br>`frontend/e2e/stories/dm.strategy-guide.spec.ts` :: US-DM-13 안내 첫 단계부터 AI 도우미에게 만들 전략을 말하고 제안을 적용하면 단계 값이 채워진다 |
| US-DM-14 | 정동민 | 화면 테마를 설정에서 고른다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.settings-theme.spec.ts` :: US-DM-14 설정에서 어둡게를 고르면 바로 바뀌고 새로고침 뒤에도 유지된다 |
| US-DM-15 | 정동민 | 앱을 열면 이어서 할 일과 돌고 있는 일을 먼저 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.research-home.spec.ts` :: US-DM-15 연구 홈은 최근 결과와 작업 기록을 보이고 계좌 칸에는 숫자 없이 미연결만 말한다 |
| US-DM-16 | 정동민 | 백테스트 결과에서 무엇을 샀고 무엇을 들고 있었는지 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.backtest-holdings.spec.ts` :: US-DM-16 결과 화면에서 매매한 날을 골라 그날 들고 있던 종목을 보고, 종목별 체결 기록을 연다 |
| US-DM-17 | 정동민 | 홈에서 마지막 장이 어땠는지 쉬운 말로 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.home-market.spec.ts` :: US-DM-17 연습용 데이터로 켜진 홈은 시장 숫자 없이 실제 데이터 연결 안내만 보이고 연구 카드가 그 아래에 있다 |
| US-DM-18 | 정동민 | 버튼 하나로 최신 시장 데이터를 받는다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.home-market.spec.ts` :: US-DM-18 받을 실제 데이터가 없는 연습용 데이터에서는 DB 새로고침 버튼이 보이지 않는다 |
| US-DM-19 | 정동민 | 종목 차트에 직접 선을 긋고 다음에 열어도 남아 있다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.stock-chart.spec.ts` :: US-DM-19 마우스로 되돌림(끌어서)·채널을 긋고 차트에서 Delete로 지웠다 되살리며, 카드에서 메모·잠금·레벨·연장을 고치고 손잡이를 끌어 옮기고 다른 주기에서는 손잡이가 없다<br>`frontend/e2e/stories/dm.stock-chart.spec.ts` :: US-DM-19 코스피 차트에 마우스로 수평선을 긋고 다시 열어도 남아 있으며, 지운 선을 되돌리고 좌표로 되돌림을 더한다 |
| US-DM-20 | 정동민 | 종목 차트를 트레이딩뷰처럼 확대·이동해 보고 싶은 구간을 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.stock-chart-zoom.spec.ts` :: US-DM-20 오른쪽 축 배지는 현재가와 고른 선(없으면 포인터를 올린 선)의 레벨만 보인다<br>`frontend/e2e/stories/dm.stock-chart-zoom.spec.ts` :: US-DM-20 휠·끌기·키보드로 코스피 일봉을 확대·이동하면 날짜 칸이 따라오고 더블클릭·Home·주기 변경·빈 기간 안내가 고른 기간으로 되돌린다 |
| US-SM-01 | 한상목 | YAML을 붙여 넣고 오타를 필드 경로로 찾아 고친다 | `구현됨-e2e` | — | — | `frontend/e2e/workbench.workflow.spec.ts` :: creates, recovers, validates, versions, traces and backtests |
| US-SM-02 | 한상목 | 필드의 단위·범위·기본값을 계약 패널에서 확인한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.field-contract.spec.ts` :: US-SM-02 전략 구조에서 필드를 고르면 계약 패널이 단위·범위·표시 값을 알려 준다 |
| US-SM-03 | 한상목 | 저장할 때마다 새 버전이 쌓이고 버전끼리의 차이와 충돌을 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.version-check.spec.ts` :: US-DM-04 US-DM-10 US-SM-03 결과 화면이 이 실행의 맥락과 종목 쏠림을 보이고, 규칙 고치기로 간 편집기가 실행 설정을 이어받아 메모와 함께 저장하고 백테스트한다<br>`frontend/e2e/workbench.workflow.spec.ts` :: creates, recovers, validates, versions, traces and backtests |
| US-SM-04 | 한상목 | 키보드만으로 경로를 찾고 검증·저장·백테스트한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.keyboard.spec.ts` :: US-SM-04 키보드만으로 문서 경로를 찾고 검증·저장·백테스트까지 간다 |
| US-SM-05 | 한상목 | 실행 기록으로 같은 백테스트를 그대로 다시 돌린다 | `구현됨-e2e` | — | — | `frontend/e2e/workbench.workflow.spec.ts` :: cancels a nonterminal run and replays the server-owned request byte-for-byte<br>`frontend/e2e/workbench.workflow.spec.ts` :: creates, recovers, validates, versions, traces and backtests |
| US-SM-06 | 한상목 | 같은 전략을 다른 실행 설정으로 돌려도 전략 해시는 같다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.run-environment.spec.ts` :: US-DM-05 실행 설정에서 기간만 바꿔 다시 돌려도 전략은 그대로이고 실행 기록에 바꾼 기간이 남는다 |
| US-SM-07 | 한상목 | 예전 형식으로 저장한 전략을 새 형식으로 올린다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.upgrade-new-strategy.spec.ts` :: US-SM-07 새 전략 화면에 옛 schema YAML을 붙여 넣으면 배너로 올리고 실행 설정을 채워 저장·백테스트한다<br>`frontend/e2e/stories/sm.upgrade-new-strategy.spec.ts` :: US-SM-07 업그레이드할 수 없는 옛 문서에는 배너 대신 문제 목록이 고칠 곳을 말한다<br>`frontend/e2e/workbench.workflow.spec.ts` :: migrates a source-less legacy revision without changing meaning<br>`frontend/e2e/workbench.workflow.spec.ts` :: upgrades frozen 1.1 and 1.0 revisions to the current schema, fills their run settings, saves them and backtests them |
| US-SM-08 | 한상목 | Form·Graph로 고쳐도 YAML 원문은 그 줄만 바뀐다 | `구현됨-e2e` | — | — | `frontend/e2e/workbench.workflow.spec.ts` :: adds a node in the Graph editor, rewires an input, refreshes the plan and saves<br>`frontend/e2e/workbench.workflow.spec.ts` :: edits through the Form with the same hash as a YAML edit and adds a catalog factor that reaches the plan |
| US-SM-09 | 한상목 | 모르는 금융 개념을 편집 흐름 안에서 설명받는다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.finance-terms.spec.ts` :: US-SM-09 편집 중에 AI와 계약 패널로 금융 개념의 뜻을 확인한다 |
| US-SM-10 | 한상목 | 실행 설정 항목 옆에서 용어 뜻을 바로 본다 | `미계획` | — | — | — |
| US-SM-11 | 한상목 | 백테스트를 다시 눌러도 같은 계산이 겹쳐 돌지 않는다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.experiments.spec.ts` :: US-SM-11 실험이 도는 실행을 같은 요청으로 다시 시작하면 같은 실행으로 가고, 내 취소는 내 몫만 빼 실험을 취소해야 멈춘다 |
| US-SM-12 | 한상목 | 시도 수가 자동으로 쌓이고 지울 수 없다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.ide-research.spec.ts` :: US-SM-12 좁고 낮은 편집기에서 레시피와 미저장 안내를 읽고 실험을 준비한다<br>`frontend/e2e/stories/sm.ide-research.spec.ts` :: US-SM-12 편집기의 계열과 선택값을 확인하고 현재 환경으로 실험을 준비한다<br>`frontend/e2e/stories/sm.trial-ledger.spec.ts` :: US-SM-12 시도 원장은 설정을 바꾼 실행만 새 시도로 세고 재확인을 묶어 보이며 합치기만 있다 |
| US-SM-13 | 한상목 | 과거 어느 구간이든 백테스트할 수 있다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.run-window.spec.ts` :: US-SM-13 2020년 이전 시작일도 막히지 않고 실행되며, 실행 전에 시도 수 영향을 알려 준다 |
| US-SM-14 | 한상목 | 실험 설정을 표로 보고 같은 실험을 다시 만든다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.experiments.spec.ts` :: US-SM-14 US-SM-15 실험을 표로 보고 같은 설정으로 다시 만들며, 대기열의 두 실험을 조작하고 완료 알림으로 후보를 연다 |
| US-SM-15 | 한상목 | 여러 실험을 대기열에 넣고 창을 닫아도 계속 돈다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.experiments.spec.ts` :: US-SM-14 US-SM-15 실험을 표로 보고 같은 설정으로 다시 만들며, 대기열의 두 실험을 조작하고 완료 알림으로 후보를 연다 |
| US-SM-16 | 한상목 | 실행 전에 이 실행이 시도 수를 늘리는지 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.run-window.spec.ts` :: US-SM-13 2020년 이전 시작일도 막히지 않고 실행되며, 실행 전에 시도 수 영향을 알려 준다 |
| US-SM-17 | 한상목 | 전략 하나의 버전·백테스트·실험을 세션 화면에서 한 흐름으로 본다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/dm.robustness-check.spec.ts` :: US-DM-11 US-CS-09 한 번 돌린 결과에서 튼튼한지 확인하기로 시도 수를 먼저 보고 실험을 걸면, 끝난 뒤 표본 밖 곡선·유지율과 추천 후보(또는 추천하지 않는 이유)가 카드에 채워진다<br>`frontend/e2e/stories/sm.strategy-session.spec.ts` :: US-SM-17 세션 화면은 버전마다 그 버전으로 돌린 백테스트를 묶고 의도·시도 원장·버전 지문을 함께 보인다 |
| US-SM-18 | 한상목 | 내 PC에서 내 키움 모의 계좌를 연결하고 확인한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.kiwoom-mock-connection.spec.ts` :: US-SM-18 설정에서 키움 모의 키를 저장하면 계좌 끝 4자리만 보이고 연결 확인이 계좌 대조 결과를 말한다 |
| US-SM-19 | 한상목 | 데이터를 새로 받아도 진행 중인 실행과 실험의 데이터가 섞이지 않는다 | `구현됨-e2e없음` | — | — | — |
| US-SM-20 | 한상목 | 버전을 골라 조건과 성과를 나란히 비교한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.version-check.spec.ts` :: US-SM-20 US-SM-21 버전 둘을 골라 나란히 비교하고 대표 종목으로 사고파는 날을 확인한다 |
| US-SM-21 | 한상목 | 조건을 바꾼 두 버전이 한 종목을 언제 사고파는지 차트로 확인한다 | `구현됨-e2e` | — | — | `frontend/e2e/stories/sm.version-check.spec.ts` :: US-SM-20 US-SM-21 버전 둘을 골라 나란히 비교하고 대표 종목으로 사고파는 날을 확인한다 |
<!-- USER-STORY-TRACE:END -->
