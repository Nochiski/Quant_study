# Backend — 에이전트 규칙

## 적용과 상태

이 파일은 `backend/**`의 앱 정책이다. `CLAUDE.md`는 이 파일을 import하며 별도 규칙 본문을 갖지 않는다. 여러 앱 공통 규칙(code-style · python · error-messages · testing · strategy-workbench-sot · holdout-window)은 루트 `AGENTS.md`의 「여러 앱 공통 개발 규칙」 표가 읽기 진입점이다.

`src/strategy_workbench`는 Strategy Workbench API(헥사고날), `src/backtest_engine`·`rust/backtest_core`는 실행 커널이다. CI 는 루트 `.github/workflows/ci.yml`의 `backend` job(Windows run worker 테스트는 `browser-e2e` job)이다.

## 상세 개발 규칙

| 문서 | 적용 내용 |
|---|---|
| [package-boundary](docs/development/package-boundary.md) | 헥사고날 의존 방향, 노드와 facade · `DEPENDS_ON`, equity adapter 경계, 아키텍처 게이트 |

## Python과 아키텍처

- 패키지 매니저는 uv다. `pyproject.toml`·`uv.lock`을 유지하며 설치는 `uv sync`·`uv add`, Python·도구 실행은 `uv run`을 사용한다. pip·가상환경 직접 활성화로 우회하지 않는다.
- 의존 방향은 `adapters/{inbound,outbound} → application → domain`, composition root 는 `bootstrap` 하나다. 다른 노드는 `<node>.facade.<responsibility>`로만 import 하고 `DEPENDS_ON`에 선언한다 — `backend/tests/architecture/`의 게이트가 막는다(package-boundary).
- 실행 커널(`backtest_engine` · `rust/backtest_core`)을 import 하는 노드는 `adapters/outbound/backtest_engine`·`adapters/outbound/engine_portfolio` 둘뿐이다.
- 설정한 adapter 가 없거나 실패하면 mock 으로 조용히 fallback 하지 않는다. 실제 DB 에 맞춰 domain · application 을 DB 스키마대로 바꾸지 않는다 — adapter 가 port 에 맞춘다.
- 사용자에게 보이는 진단 · 경고 문장은 backend 가 한글로 완성하고 영문 안정 키 `code`를 함께 싣는다(error-messages). 진단 코드는 네임스페이스마다 레지스트리 하나에만 둔다.

## 검증 명령과 기준

**`backend/`에서** 실행한다. 로컬 환경은 CI 와 같은 extra 로 맞춘다 — extra 가 빠지면 pyright 가 없는 모듈을 오류로 보고한다.

```bash
uv sync --locked --extra parquet --extra equity --extra llm
uv run maturin develop --manifest-path rust/backtest_core/Cargo.toml --release   # Rust 소스를 바꾼 뒤에도 다시
uv run pytest -q
uv run ruff check src tests examples scripts tools
uv run pyright
cargo fmt --manifest-path rust/backtest_core/Cargo.toml -- --check
cargo clippy --manifest-path rust/backtest_core/Cargo.toml --all-targets -- -D warnings
cargo test --manifest-path rust/backtest_core/Cargo.toml --no-default-features
```

- `uv sync` 는 정확 동기화라 extra 유무와 관계없이 maturin 이 깐 Rust 확장(`backtest_core`)을 지운다. `uv sync` 뒤에는 늘 `maturin develop` 을 다시 돈다 — 확장이 없으면 백테스트 run 이 `RuntimeError` 로 실패한다.
- 저장소 루트에서 도는 단계도 같은 PR 의 게이트다: `uv run --project backend pytest database/tests -q`, `uv run --project backend python database/scripts/check_field_map.py`, 루트 `tools/` 검사(`uv lock --check`, `uv run --locked python -m unittest discover -s tools/tests -p 'test_*.py'`, `uv run --project backend ruff check tools`, `uv run --project backend pyright tools`), `uv run --locked python -m quant_study_dev.conflict_markers`.
- extra 없는 설치에서도 어시스턴트 계약 스위트가 수집 · 통과해야 한다(CI 「Assistant contract tests without extras」 — `uv sync --locked` 뒤 maturin 을 다시 깔고 그 step 의 파일 목록만 pytest, 끝나면 위 코드 블록의 `uv sync … --extra …` 와 `maturin develop` 두 줄을 다시 돈다). 공급자 SDK 는 optional extra `llm`이다.
- run worker · 프로세스 · 인코딩 경로를 바꾸면 CI `browser-e2e` job 의 「Windows run worker tests」 파일 목록을 Windows 에서 돌린다. Linux 에서만 돌렸으면 Windows 는 미검증으로 적는다.
- API 계약(요청 · 응답 · 오류 코드)을 바꾸면 `frontend/`에서 `npm run api:generate`로 `openapi.json`과 SDK 를 다시 만들어 같은 PR 에 넣고 프론트 typecheck 와 관련 e2e 를 확인한다.
- `[tool.pyright]` · `[tool.ruff]` 설정 변경은 사용자 확인이 필요하다(code-style).
- 테스트가 개발자 로컬 런타임 상태(`backend/.local/`)를 열지 않게 하는 격리 fixture · 감사 훅을 우회하지 않는다(testing 「런타임 상태 경로 격리」).
