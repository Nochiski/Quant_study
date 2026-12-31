# pages

라우트 단위 화면 조립. widgets/features/entities의 public API만 조합하고 자기 로직을 두지 않는다.
전략 authoring route는 YAML/JSON source 하나만 소유한다.

| slice | route |
| --- | --- |
| `research-strategies` | 전략 목록, 전략 세션(버전별 바꾼 것 · 메모 · 판정 · 실행, 결론 · 시도 원장), `/research/strategies/$strategyId/outside` 앱 밖 연구(가져온 CSV 의 줄 · 곡선과 앱 밖 탐색 횟수) |
| `research-strategy-compare` | `/research/strategies/$strategyId/compare` 버전 나란히 비교(열이 버전인 한 표와 실행 묶음별 누적 수익률). 비교할 버전은 주소(`versions`)가 갖는다 |
| `research-strategy-check` | `/research/strategies/$strategyId/check` 대표 종목으로 확인. 버전 둘과 종목은 주소(`base` · `target` · `security`)가 갖는다 |
| `research-strategy-new` | 새 전략 초안 |
| `research-strategy-revision` | 저장된 리비전 편집 |
| `research-backtests` · `research-backtest` | 실행 이력과 실행 하나. 완료된 실행은 결과 AI 사이드바(`assist-strategy`, `copy="result"`)를 붙인다 |
| `research-stock-chart` | `/research/chart` 개별종목차트. 종목·주기·표시 기간은 주소(`stockChartSearch`)가 갖는다 |
| `operations-placeholder` · `route-states` | 아직 기능이 없는 메뉴, 로딩·오류 화면 |
| `settings` | `/settings` — 지금은 "AI 어시스턴트 공급자" 섹션 하나 |

전략 route 두 곳이 채팅과 편집기를 잇는 유일한 지점이다: 사이드바가 넘긴 제안을 `edit-strategy`의
적용 훅으로 옮기고, 턴을 시작할 때마다 지금 편집기 텍스트·진단·실행 설정을 실어 보낸다.
