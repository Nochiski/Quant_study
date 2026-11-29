# 결함·회귀 보고 형식

> 결함 보고 4요소의 정본이다. 이슈(issue), PR 본문 「기존 문제점」(pr), 리뷰의 🔴 finding(review-code · pre-pr-review), `database/` 관문의 결함 기록, docstring 이 모두 이 형식을 쓴다 — 다른 문서에 양식을 다시 적지 않고 여기를 가리킨다. 코드 안 예외 · 로그 메시지의 진단 디테일은 `docs/development/error-messages.md` 가 정한다.

원본: `portal301/michelo_backend_prototype` 의 pr-review 규칙. 이 저장소의 옛 `.claude/rules/pr-review.md` 「결함 / 이슈 보고 형식」 절을 옮기고 선택 항목 「현상」 줄과 작성 주의를 더했다.

결함이나 회귀 위험을 issue / findings.md / PR body / docstring 에 기술할 때는 다음 4요소를 모두 명시한다. 단순 "X 가 잘못됨" 류 한 줄 묘사 금지.

1. **상황 (Setup)**: 어떤 사전 상태 / 조건에서 발생하는가. fixture, 호출 시퀀스, 데이터 기간·유니버스 등
2. **인풋 (Input)**: 정확히 어떤 호출 / 파라미터가 들어가는가 (함수 인자, 설정 값, 입력 데이터 특성)
3. **에러 위치 (Where)**: 어느 파일·라인의 어떤 로직에서 발생 / 잘못 동작하는가 (`path/to/file.py:LL-LL` 인용)
4. **위험성 (Why dangerous)**: 이 동작이 왜 spec/기대와 다른가. 어떤 시나리오에서 실제 손실로 이어지는가. 비결정 / silent corrupt / look-ahead bias / 데이터 손실 등 카테고리 명시

## 예시 (issue/findings 양식)

```markdown
### DEFECT-NNN: <한 줄 요약>

- **현상 (화면 결함이면)**: 어느 화면(화면 › 패널 · 대화상자)에서 어떤 동작(버튼 · 메뉴 문구 그대로)을 하면 무엇이 보이는지, 단계 번호로. 화면이 없는 결함은 이 줄을 빼고 상황에 실행 주체(서버 체인 · CLI)를 쓴다.
- **상황**: <fixture 또는 사전 상태>
- **인풋**:
  1. <step 1 — 호출 + 파라미터>
  2. <step 2 — ...>
- **에러 위치**: `path/to/file.py:LL-LL` — <어떤 함수의 어떤 로직>
- **위험성**: <왜 기대와 다른가, 어떤 시나리오에서 실제 사고>
- **재현 test (있으면)**: `tests/.../test_*.py::test_name`
```

위 4요소가 다 채워지지 않으면 fix priority 판단 자체가 불가능하다. 한 줄 짜리 "X 가 deprecated", "Y 가 stale" 같은 표현은 cleanup 영역으로 분리하고, 진짜 결함은 위 양식으로 기록한다.

## 쓸 때 지킬 것

- 근거가 부족하면 미확인 항목을 구분하고 추가 확인 없이 실제 결함이라고 단정하지 않는다. 재현 test 가 없으면 「코드 추적으로 확인, 실행 재현 안 함」처럼 확인 수준을 적는다.
- 현상의 동작이 API 를 부르면 인풋에 그 호출(HTTP 경로 · 본문 · 순서)과 그 호출을 만드는 프론트 코드 위치를 함께 적는다. API 경로만으로 현상을 대신하지 않는다.
- 리뷰에서는 현재 diff가 만든 결함과 기존 부채를 분리한다. 단순 stale·deprecated·스타일 의견은 결함으로 부풀리지 않는다(위 cleanup 분리).
- 실데이터 · 서버 · 모의 계좌에 닿는 결함은 운영 데이터를 건드리지 않고 확인 가능한 증거를 우선한다 — 가짜 stage 트리 · `equity_mock` fixture · 지난 날짜 재판정 · 임시 폴더(`--out "$(mktemp -d)"`) 그림자 실행. 검증은 실제 / 가짜 / 미검증으로 나눠 적는다(`database/AGENTS.md` 「관문」).
