# 깊게 만들기

얕은 모듈 묶음을 의존성을 보고 안전하게 깊게 만드는 법. 어휘(**모듈** · **인터페이스** · **seam** · **adapter**)를 쓴다.

## 의존성 분류

깊게 만들 후보를 볼 때 그 의존성을 분류한다. 분류가 깊게 만든 모듈을 seam 너머에서 어떻게 테스트할지 정한다. 대역 수준(real · fake · mock)을 고르는 기준은 `docs/development/testing.md` 「테스트 대역: real > fake > mock」(frontend 는 `frontend/docs/development/testing.md`)이다.

### 1. 프로세스 안

순수 계산 · 메모리 상태, I/O 없음. 언제나 깊게 만들 수 있다 — 모듈을 합치고 새 인터페이스로 바로 테스트한다. adapter 가 필요 없다.

### 2. 로컬 대역이 있음

테스트에서 돌릴 로컬 대역이 있는 의존성 — SQLite 저장소 대신 인메모리 SQLite, 원장 파일 대신 `tmp_path` 의 소형 parquet fixture, database 의 stage 트리 대신 `database/tests/conftest.py` 의 `make_stage_tree` 처럼. 대역이 있으면 깊게 만들 수 있다. 깊게 만든 모듈은 테스트에서 그 대역과 함께 돈다. seam 은 안쪽에 있고, 모듈의 바깥 인터페이스에는 port 를 두지 않는다.

### 3. 원격이지만 우리 것 (ports & adapters)

프로세스 너머에 있지만 우리가 만든 것 — 백테스트 run 계산을 worker 프로세스에서 돌리는 `adapters/outbound/run_worker_process`(IPC 프로토콜) 처럼. seam 에 **port**(인터페이스)를 둔다 — 여기서는 `application/backtest_run` 의 `RunExecutionPort` 다. 로직은 깊은 모듈(`RunComputation`)이 갖고, 전송은 **adapter** 로 주입한다. 같은 port 를 같은 프로세스 스레드로 채우는 `adapters/outbound/run_thread` 가 둘째 adapter 이고, 어느 쪽을 쓸지는 `bootstrap` 이 정한다.

제안 모양: 「seam 에 port 를 두고 worker 프로세스 adapter 와 같은 프로세스 adapter 를 만들어, 다른 프로세스에 걸쳐 돌아도 로직은 깊은 모듈 하나에 둔다.」

### 4. 진짜 외부

우리가 통제하지 않는 것 — 키움 모의투자 API, AI 공급자 SDK(`anthropic` · `openai`), 텔레그램 Bot API, 서버에만 있는 원장. 깊게 만든 모듈은 외부 의존을 주입받는 port 로 받고, 테스트는 대역 adapter 를 준다(`kiwoom_mock` 대신 `fake_broker`, `llm_anthropic` · `llm_openai` 대신 `llm_scripted`, `equity_duckdb` 대신 `equity_mock`). 그 대역이 fake 인지 mock 인지는 `docs/development/testing.md` 의 우선순위를 따르고, fake 가 port 계약을 지키는지는 `backend/tests/contract/` 공통 스위트로 확인한다.

## seam 원칙

- **adapter 가 하나면 가정한 seam, 둘이면 진짜 seam.** adapter 둘(보통 운전용 + 테스트용)이 정당하지 않으면 port 를 만들지 않는다. adapter 하나뿐인 seam 은 간접 호출일 뿐이다.
- **안쪽 seam 과 바깥 seam.** 깊은 모듈은 바깥 인터페이스의 seam 말고도 자기 구현과 자기 테스트만 쓰는 안쪽 seam 을 가질 수 있다. 테스트가 쓴다는 이유로 안쪽 seam 을 인터페이스에 드러내지 않는다.

## 테스트는 겹치지 말고 바꾼다

- 깊게 만든 모듈의 인터페이스에서 테스트를 새로 쓴다. **인터페이스가 테스트 표면이다.**
- 테스트는 내부 상태가 아니라 인터페이스로 보이는 결과를 단언한다.
- 테스트는 내부를 리팩터링해도 살아남아야 한다 — 구현이 아니라 동작을 적기 때문이다. 구현이 바뀔 때 테스트도 바뀌어야 한다면 그 테스트는 인터페이스를 지나쳐 안을 보고 있다.
- 새 인터페이스에서 같은 행동을 보는 테스트를 댈 수 있으면 얕은 모듈에 붙어 있던 옛 테스트는 지운다. 기준은 `docs/development/testing.md` 「언제 지우나」다 — 기능 변경과 섞지 않고 별도 커밋으로 지우고, PR 에 대신 잡는 테스트를 적는다. 실패 중인 테스트, 외부 계약(오류 코드 · 저장 문서 판독 · 원장 셀 종류 · SSE 이벤트 순서)을 고정하는 테스트, `backend/tests/architecture/` 의 정적 가드는 지우지 않는다.
