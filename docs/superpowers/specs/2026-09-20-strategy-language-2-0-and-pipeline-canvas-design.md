# 설계: schema 1.2(실행 설정 분리)와 그래프 표현

> 작성: 2026-09-20 (같은 날 개정: "기존 YAML은 남긴다. 표현은 YAML과 그래프 둘뿐이다. 기존 YAML
> 규칙 중 일부를 UI로 편입한다")
>
> 상태: Accepted (제품 소유자 결정 2026-09-20: "템플릿이 주가 되면 안 된다. 범용적이고 다양한 전략
> 구성이 목표다. 언어 밖으로 표현할 수 있는 것은 언어에서 뺀다. 기존 YAML은 남긴다")
>
> 선행 계약: [schema 1.1·GUI 편집 설계](./2026-09-17-strategy-schema-1-1-and-gui-editing-design.md)
> (D1 문법, D2 동결 이력, D3 업그레이더, D5 source 트랜잭션을 이 문서가 확장한다),
> [Strategy Authoring Contract ADR](./2026-09-04-strategy-authoring-contract-adr.md)
> (D8 대상 사용자를 이 문서가 개정한다)
>
> 원인 분석과 화면 시안: 디자인보드 <https://claude.ai/code/artifact/4f3d7f4d-95e2-4ad4-a29e-37c2ad49186d>
>
> PR 진행은 [docs/planning/strategy-language-2-0/PLAN.md](../../planning/strategy-language-2-0/PLAN.md)

## 1. 맥락

schema 1.1과 Form/Graph 편집(2026-09-17 initiative, 19 PR)이 끝난 뒤에도 "비전공자가 그래프만
만져서 전략을 만든다"는 목표는 닿지 않았다. 2026-09-20 감사(frontend·backend 코드 감사 2건,
퀀트 아이디어 5개를 1.1 YAML로 작성해 hydrate·validate 실행)로 확인한 원인은 문법이 아니라
개념 층위다.

| 관찰 | 근거 |
|---|---|
| 화면 어휘가 스키마 식별자 그대로다. 노드 kind 12, 연산자 23(= `(kind, operator)` 쌍: unary 2·binary 4·time_series 6·cross_sectional 4·group 2·comparison 5), 참조 필드 11이 드롭다운·라벨에 노출되고, 설명이 붙은 property는 121개 중 13개, 그래프 노드는 0개 | `_schema.py:245`가 title에 파이썬 클래스명, `strategy-form-panel.tsx:641`이 `<code>{field.key}</code>` |
| Graph 캔버스는 카드를 한 줄로 흘리는 CSS 그리드, 엣지는 글자 `→`, 연결은 `input_node_id` 드롭다운. 좌표·드래그·되돌리기 버튼·이동·복제 연산이 없다 | `factor-graph-panel.css:108-111`, `source-transactions.ts:29-45` |
| 합성 점수가 `Σ(방향×weight×원시값)/Σ|weight|`라 단위가 다른 팩터를 섞으면 큰 단위가 지배한다. 검증은 이슈 0건 | `portfolio/_compiler.py:526-570` |
| 저장 게이트가 실행 게이트보다 느슨하다. `field_id` 오타, boolean 출력, `saved_factor`가 저장까지 통과하고 백테스트에서 422 | `strategy/_validation.py:339-343`, `portfolio_design/_service.py:452, 660-685` |
| `group` 노드는 duckdb 어댑터가 모든 필드를 `NUMERIC_SERIES`로 고정 반환해 실데이터에서 절대 성공하지 못하는데 메뉴에 그대로 있다 | `equity_duckdb/_adapter.py:734-747` |
| 문제 목록과 "검증 통과" 배지는 YAML 탭 안에만 렌더된다. e2e도 그래프 편집 뒤 YAML 탭으로 돌아가 확인한다 | `strategy-ide.tsx:614-631`, `workbench.workflow.spec.ts:1098` |
| 실행 설정(`BacktestRunSpec`)에 엔진·초기 자본·벤치마크·연환산·OOS 창이 이미 있고 기간만 전략 문서 `data.start/end`에서 읽어 온다 | `run-settings.ts:3-6`, `backtest_run/_service.py:436-437` |
| 새 전략은 두 줄 YAML과 구조 오류 2개(`data`·`factors` 필수)로 시작한다 | `new-strategy-page.tsx:56`, `_models.py:193-205` |

1.1이 줄인 것은 타이핑 분량이고, Graph 쓰기가 바꾼 것은 편집 가능 여부다. 사용자가 이름을 짓고,
잇고, 출력을 지정하고, 실행 환경을 전략 문서에 적어야 하는 구조는 그대로다.

## 2. 결정

### D1. 대상 사용자와 완료 정의를 되돌린다 (ADR D8 개정)

ADR D8은 완료 정의를 "전략 정의는 문서로 작성하되 … 대상 사용자는 전문 트레이더다"로 낮췄다.
이 initiative는 로드맵의 원래 문장 **"코드를 몰라도 대부분의 cross-sectional 전략을 만들 수
있다"**를 완료 정의로 되돌린다.

완료 정의의 측정은 감사에 쓴 **퀀트 아이디어 5개**로 고정한다: 12-1 모멘텀, 저PBR+고ROE 결합,
20일 이평 돌파, 거래대금 상위 20% 필터, 변동성 역가중. 다섯 개 모두 그래프 표현만으로 만들어
백테스트까지 도달해야 한다.

템플릿·프리셋은 주 진입 경로가 아니다. 예시 전략은 튜토리얼 문서(매뉴얼)에만 둔다.

### D2. 표현은 두 가지다: YAML과 그래프

| 표현 | 무엇 | 편집 |
|---|---|---|
| YAML | 정본 source. 1.1 문법을 그대로 유지한다(D3의 차이만) | 코드 편집기 |
| 그래프 | 같은 문서의 시각 표현. 전략 전체(파이프라인) → 팩터 하나(레시피) → 노드(고급)의 세 확대 수준 | source 트랜잭션(1.1 spec D5). 별도 편집 모델 없음 |

- Form·JSON 탭은 은퇴한다. Form의 필드 컨트롤은 그래프의 카드 안으로 들어가고(구현은 같은
  `FormFieldsEditor` 재사용), JSON은 YAML 탭의 기존 `포맷` 명령으로 남는다. Diff는 표현이 아니라
  이력 기능이므로 `이력` 영역에 남는다.
- 그래프 표현의 세 수준은 모두 같은 parse tree를 읽는다. 파이프라인은 최상위 섹션, 레시피는
  팩터 하나의 `graph.nodes`가 **단일 입력 체인**일 때의 순서 목록 투영, 고급은 임의 DAG.
- 배관(`kind`·`node_id`·`input_node_id`·`output_node_id`)은 언어에 남지만 **그래프 표현에서는
  사용자에게 보이지 않는다.** 레시피 빌더가 노드를 추가할 때 kind는 연산자에서, node_id는 아래
  규칙으로, 입력은 직전 단계로, 출력은 마지막 단계로 채운다(1.1 `addNode` 규칙 확장).
  node_id 규칙(정본, 2026-09-27 P2-08): 바탕 이름을 그대로 쓰고 같은 그래프 안에서 겹치면 `_2`·`_3` …
  을 붙인다. 접미사 규칙은 `suggestNodeId`와 같다. 바탕 이름은 단계 노드가 연산자(`mean`·`gt`), 잎
  노드가 필드 id의 끝 조각(`price.adj_close` → `adj_close`)이다. 잎 바탕 이름은 지금 `addNode`(바탕 `field`)와
  달라 P5-01이 새로 구현한다. node_id·노드 순서·입력 슬롯이 모두 `spec_hash`에 들어가므로
  `ideas/*.yaml` fixture도 이 규칙으로 적는다. 부가 잎은 입력 슬롯의 스키마 순서대로 소비 단계 바로
  앞에 넣고 이동·삭제할 때도 그 단계와 함께 다룬다(P5-01). 입력 하나인 단계는 자동으로 직전 단계를
  읽는다. 다중 입력은 호출자가 직전 단계의 슬롯(`previousInput`)을 명시하고 나머지를 새 잎으로 채운다:
  나눗셈 아이디어는 `left_node_id`, 종가 > 이평 아이디어는 `right_node_id`다. 프론트가 연산자 이름으로
  계산 의미를 추론하지 않는다. 5개 fixture의 노드 순서·이름·입력·출력이 빌더와 같은지 테스트한다.
  첫 소스 단계의 삭제·이동으로 체인이 깨지는 연산은 거부한다(마지막 소스 하나의 삭제는 빈 그래프).
  고급 화면의 접힌 "식별자" 영역에서만 배관을 보인다.
- **다중 입력 연산자의 부가 입력은 항상 새 소스 잎 노드다**(정본). 레시피 빌더는 `binary`·
  `comparison`처럼 입력이 둘인 연산자를 추가할 때 부가 입력을 데이터 필드 picker로 물어 `field`·
  `constant`·`parameter` 잎 노드를 **새로 만든다**. 체인 머리를 다시 참조하는 형태(`left: close`,
  `right: mean`처럼 `close`를 두 곳에서 읽는 그래프)는 손으로 쓸 수 있지만 **비체인으로 판정해
  고급 수준으로 보낸다.** 같은 아이디어가 문서 두 벌로 갈리지 않게 하는 규칙이며, `ideas/*.yaml`
  fixture는 레시피 빌더 산출 형태를 따른다.
- 체인 판정 규칙(정본): 소스 노드 하나로 시작해 각 노드가 직전 노드만 참조하고 `output_node_id`가
  마지막 노드이면 체인이다. 다중 입력 노드는 **한 입력이 체인 꼬리이고 나머지 입력이 전부 체인
  밖 잎일 때만** 체인으로 본다. 잎은 입력이 없는 소스 노드(`field`·`constant`·`parameter`)이고
  체인 단계로 세지 않는다. `conditional`처럼 입력이 셋인 노드도 같은 규칙을 쓴다. 순서는 `graph.nodes`의
  문서 순서다: 머리는 첫 노드이고, 잎이 아닌 노드가 문서 순서대로 단계다(backend fixture 검사와 같은 해석,
  리드 결정 2026-09-30).
- 아이디어 3(20일 이평 돌파)의 정본 노드 형태는 노드 4개(그중 잎 2개: `adj_close`·`adj_close_2`)다:
  `adj_close`(field `price.adj_close`) →
  `mean`(time_series mean, window 20, input `adj_close`) → 잎 `adj_close_2`(field `price.adj_close`) →
  `gt`(comparison gt, `left_node_id: adj_close_2`, `right_node_id: mean`, 출력). 마지막 노드가
  다중 입력이고 한 입력(`mean`)이 체인 꼬리, 나머지(`adj_close_2`)가 잎이므로 체인이다. 종가와
  이평을 모두 수정주가로 재야 분할·병합 날 가짜 돌파가 없다(이슈 #214, fixture
  `ideas/ma20_breakout.yaml`).

### D3. 기존 YAML 규칙 중 실행 환경을 UI로 편입한다 (schema 1.2)

1.2 문서는 다음만 1.1과 다르다. 나머지 키 이름·값·중첩·그래프 문법은 1.1과 같다.

| # | 변경 | 1.1 | 1.2 |
|---|---|---|---|
| S1 | `data` 섹션 제거 | `data.market`·`frequency`·`start`·`end`·`universe_id` 필수 | 키 자체가 unknown key. 값은 실행 설정(D6 `RunEnvironment`) |
| S2 | `execution` 섹션 제거 | `timing`·`participation_rate`·`fee_bps`·`slippage_bps` | unknown key. 실행 설정으로 |
| S3 | `graph.missing_policy` 제거 | 팩터 그래프마다 4개 선택지 | unknown key. 실행 설정의 `missing` 기본값 하나 |
| S4 | `signal.normalization` 추가 | 없음(원시값 가중 합) | `none`·`rank`·`zscore`. 새 문서 기본값 `rank`. 업그레이드 문서는 `none` 명시(의미 보존) |
| S5 | `eligibility.rules[]`에 횡단면 규칙 추가 | `field_id`·`operator`·`value`만, `operator`가 공유 `ComparisonOperator` | 전용 `EligibilityOperator`(gt·gte·lt·lte·eq·top_percent·top_count)로 분리. `top_*`의 `value`는 비율·개수 |
| S6 | `risk.risk_factor_id` 추가 | `risk_field_id`(데이터 필드만) | 팩터 id로 역가중. `risk_field_id`와 동시 지정은 error. `weighting: risk`에서만 읽히고, 그때 참조 팩터는 합성 점수에서 제외 |
| S7 | `saved_factor`·`saved_subgraph` 노드 제거 | 스키마에 있으나 실행 거부 | 노드 union에서 제거(M8 라이브러리가 되살릴 때 재추가) |

- 최상위 필수 키는 `schema_version`·`title` **둘**이다. `factors`는 생략해도, 빈 배열이어도 구조
  오류가 아니다(모델이 `factors: tuple[FactorSignal, ...] = ()`라 `_hydrate.py`가
  `structure.missing_field`를 내지 않는다). 두 경우 모두 semantic `strategy.factor.required`를 내서,
  새 전략이 "구조 오류"가 아니라 "팩터를 추가하세요"로 시작한다. P4-04의 시작 문서
  `schema_version: "1.2"\ntitle: ""\n`가 구조 오류 0건으로 열리는 근거가 이것이다.
- canonical payload와 hash 알고리즘(ADR D3)은 그대로다. **hash가 이제 전략 논리만 덮는다.** 같은
  전략을 다른 기간·유니버스·수수료로 돌려도 revision이 늘지 않는다.
- `CURRENT_SCHEMA_VERSION = "1.2"`. 1.0·1.1 문서는 D7의 업그레이드 경로로만 들어온다.
- 1.2 최소 문서:

```yaml
schema_version: "1.2"
title: "퀄리티 모멘텀"
factors:
  - factor_id: momentum
    direction: high
    graph:
      nodes:
        - kind: field
          node_id: adj_close
          field_id: price.adj_close
        - kind: time_series
          node_id: mom_252
          operator: momentum
          input_node_id: adj_close
          window: 252
      output_node_id: mom_252
portfolio:
  selection_count: 20
risk:
  max_name_weight: 0.05
```

잎은 수정주가 `price.adj_close`다. 원주가 `price.close`를 과거 세션을 읽는 연산자(`momentum`·
`mean` 등)에 넣으면 P3-01부터 compile이 warning `strategy.field.unadjusted_price`를 낸다(연결된
어댑터의 필드 계약이 수정주가 짝을 표시할 때, BACKLOG-018).

**S5 횡단면 eligibility의 의미(정본).** 설계 당시(2026-09-20) `EligibilityRule.operator`는
`domain/strategy/_models.py`의 공유 `ComparisonOperator`였고, `domain/portfolio/_compiler.py`의
`_compare`는 마지막 줄이 catch-all `return value == threshold`였다. `top_percent`를 공유 enum에
얹으면 예외가 아니라 조용한 오필터가 된다. 아래 규칙은 P2-05에서 구현됐다(전용 `EligibilityOperator`,
exhaustive `_compare`, 2-pass).

- `EligibilityRule.operator`는 **전용 `EligibilityOperator`**(`gt`·`gte`·`lt`·`lte`·`eq`·
  `top_percent`·`top_count`)다. `ComparisonOperator`와 값이 겹쳐도 타입을 공유하지 않는다.
- `_compare`는 **exhaustive**로 바꾼다. 미지 연산자는 조용히 `==`로 떨어지지 않고 raise한다.
- **모집단**: 기준일 프레임에서 실행 설정 유니버스의 멤버 중 절대 규칙(`gt`~`eq`)을 전부 통과했고
  그 규칙의 `field_id` 값이 있는 종목. 결측 종목은 탈락시키고 **분모에서도 뺀다.**
- **동점**: 값 내림차순, 같으면 `security_id` 오름차순으로 정렬한 뒤 cut한다. 정렬이 전순서라
  컷이 결정적이다.
- **평가 지점**: 프레임 컴파일을 2-pass로 바꾼다. 1-pass가 절대 규칙으로 후보를 거르고, 2-pass가
  남은 후보의 횡단면 순위로 `top_*`를 적용한다. 절대 규칙과 횡단면 규칙은 AND다.

**S6 `risk.risk_factor_id`의 의미(정본).** 설계 당시(2026-09-20) `_compiler.py:526-570`은
`spec.factors` 전부를 합성에 넣었고, `:838-844`의 `risk` 분기는 원시 필드만 읽었다(줄 번호는 그 시점
기준). 아래 규칙은 P2-06에서 구현됐다.

- 제외는 **`portfolio.weighting == "risk"`이고 `risk_factor_id`가 설정된 경우에만** 적용한다. 그
  밖의 모드에서는 `risk_factor_id`를 읽지 않고 그 팩터는 일반 알파로 남는다. `risk_field_id`와 같은
  적용 조건 계약이며(`_constraints.py:193-197`의 `/risk/risk_field_id` 행과 같은 모양),
  `FIELD_APPLICABILITY`에 `/risk/risk_factor_id`의 조건 `/portfolio/weighting = risk` 행을 넣어 다른
  모드에서 설정하면 `strategy.field.inapplicable` warning이 나게 한다. 적용 조건이 있는 필드가 그
  조건 밖에서 알파 합성을 바꾸면 "모드별로 읽히는 필드" 계약과 어긋난다.
- 그 행은 **적용 조건 warning 전용이고 `owned_by_error`를 갖지 않는다.** `risk_field_id`와의 배타는
  별개 validator error `strategy.risk.risk_source_conflict`가 소유하며 `FIELD_APPLICABILITY`와 무관
  하다. 배타 error를 `owned_by_error`로 묶으면 validator가 그 error 하나만 내고
  (`_constraints.py:138-140`) 적용 조건 warning이 억제되어, `weighting: equal`에 `risk_factor_id`가
  남아 있어도 아무 경고가 없게 된다.
- 그 조건에서 참조된 팩터는 **합성 점수에서 제외한다**(그 팩터의 `weight`를 무시하고 분모
  `Σ|weight|`에서도 뺀다). 사용자가 "가중만 바꿨다"고 믿는 동안 종목 선정이 바뀌는 것을 막는다.
  제외했다는 사실은 정보 진단 `strategy.risk.risk_factor_excluded`(warning)로 알린다.
- **제외한 뒤 합성에 남는 알파 팩터가 0개면 compile error `strategy.signal.no_alpha_factor`**다
  (코드 레지스트리에 등록). 막지 않으면 `_compiler.py:562-570`에서 `denominator == 0`이라 모든
  후보의 `composite_score`가 `None`이 되고, 정렬 키(`:345`, `:400`, `:835`의 `or 0.0` 폴백)가
  `(-0.0, security_id)`로 전부 동점이 되어 **`security_id` 사전순 상위 N종목이 조용히 선정된다.**
  예외도 진단도 없이 백테스트가 정상 완료되는 silent wrong result다. 팩터가 하나뿐인 문서에
  그 팩터를 `risk_factor_id`로 지정하면 바로 이 경로에 들어간다.
- 역가중은 **`signal.normalization` 적용 이전의 원시 출력**을 쓴다. `rank`(1.2 기본값) 출력을
  역수로 쓰면 무의미한 가중이 되기 때문이다. 값은 `PortfolioObservation.factor_values`에 있다.
- 참조 팩터 값이 `<= 0`이면 기존 `MISSING_RISK` 탈락 분기를 그대로 쓴다(`_compiler.py:841-843`).

### D4. `signal.normalization`이 결합 전 정규화를 소유한다

- `composite = Σ(sign(direction) × weight × norm(x)) / Σ|weight|`. `norm`은 `rank`(횡단면 0~1 순위),
  `zscore`(횡단면 표준화), `none`(항등, 1.1 의미).
- `none`이고 팩터 출력 단위(`NodeContract.unit`)가 서로 다르면 `strategy.signal.unit_mismatch`
  warning. 팩터가 하나면 경고하지 않는다.
- `weighting: risk`에서 `risk.risk_factor_id`가 가리키는 팩터는 이 합성에서 빠진다(D3 S6). `Σ`와
  분모 `Σ|weight|` 양쪽에서 뺀다. 빼고 나서 남는 팩터가 0개면 `strategy.signal.no_alpha_factor`
  error다. 역가중이 읽는 값은 `norm`을 거치지 않은 원시 출력이다. 다른 `weighting`에서는 이 제외가
  일어나지 않는다.
- 그래프의 "알파 팩터" 단계 "점수 합치는 방법" 카드가 이 필드를 "순위로 맞춘 뒤 가중 합 / 표준화 뒤 가중 합 / 원시값
  가중 합(주의)"으로 보인다.

### D5. 저장 게이트와 실행 게이트를 하나로 합친다

- compile 서비스가 연결된 equity 어댑터의 필드 메타데이터를 `validate_strategy`에 넘긴다.
  `field_missing`(field_id 오타)이 저장 전에 난다. 어댑터가 없는 컨텍스트(CLI·테스트)는 지금과 같다.
- 팩터 출력 타입 검사를 compile로 앞당긴다. boolean 출력은 팩터 경계에서 0/1 `numeric_series`로
  승격한다(canonical 그래프 끝에 승격 노드, 사용자 문서 불변). scalar 출력은
  `strategy.factor.output_type` error. `_reject_non_numeric_factor_outputs`는 남기되 compile 통과
  문서에서 발화하면 결함이다(property 테스트).
- 실데이터 어댑터가 `GROUP_SERIES` 필드를 제공하기 전까지 `group` 노드는 연산자 카탈로그에서
  `availability: unsupported`이고 그래프 팔레트에 나오지 않는다. 문서에 쓰면 compile이
  `strategy.operator.unsupported` error(어댑터 capability 조회).
- 실행 차단 판정은 계속 backend compile diagnostics의 error severity 하나다.
- 구현 뒤 추가(P3-01, #232): 승격 노드의 node_id는 예약 접두사 `PROMOTION_NODE_PREFIX`
  (`domain/strategy/_promotion.py`)로 시작한다. 문서가 이 접두사로 시작하는 node_id를 쓰면 compile이
  `strategy.factor.reserved_node_id` error로 거절한다. 같은 게이트에 원주가 warning
  `strategy.field.unadjusted_price`(D3 최소 문서 아래 설명)가 들어갔다.

### D6. 실행 설정(`RunEnvironment`)

```python
@dataclass(frozen=True, kw_only=True)
class RunEnvironment:
    market: Market = Market.KRX
    frequency: DataFrequency = DataFrequency.DAILY
    start: date
    end: date
    universe_id: str
    timing: ExecutionTiming = ExecutionTiming.NEXT_OPEN
    participation_rate: float = 0.1
    fee_bps: float = 15.0
    slippage_bps: float = 10.0
    missing: MissingPolicy = MissingPolicy.DROP
```

- owner는 `domain/backtest/_models.py`다(전략이 아니라 실행의 사실). `BacktestRunSpec`, portfolio
  preview 요청, trace 요청이 `environment` 필드로 같은 타입을 받는다.
- run manifest는 `spec_hash`와 별개로 `environment_hash`를 기록한다. 실행 결과 캐시 lookup은 아직
  없다. 실행 설정은 `run_spec` 안에 통째로 실려 manifest의 `run_fingerprint`
  (`domain/backtest/_canonical.py`의 `backtest_run_fingerprint`)를 가른다. 지문 표기 버전은 캐시
  lookup을 도입하는 PR이 정한다(PLAN 변경 기록, Phase 2 감사 NB-4(b)).
- **`RunEnvironment.missing`은 `build_factor_execution_plan`의 인자로 들어가 `plan_hash`에 계속
  포함된다.** 1.1에서는 `FactorGraph.missing_policy`가 plan payload에 들어가 팩터 행렬 캐시 키를
  갈랐다(`domain/factor/_planning.py:122-131`, `:153-160`). 섹션만 지우고 환경 값을 plan 빌더에
  넘기지 않으면 `missing: drop` 실행과 `missing: zero` 실행이 같은 캐시 키를 공유해 두 번째 실행이
  첫 번째의 결측 처리 결과를 조용히 재사용한다. 결측 정책은 계속 plan의 일부다.
- frontend 실행 설정 패널이 필드를 소유한다. 기본값은 **실행 설정 스키마**
  `GET /api/v1/run-environments/schema`가 주는 JSON Schema의 default이며, 전략 authoring runtime
  schema(`strategy_document_schema()`, `domain/strategy` 소유)와는 다른 물건이다. 마지막 사용값은
  전략별 local UI state(`localStorage`). 서버는 run manifest에만 기록하고 전략 revision에는
  저장하지 않는다(hash에서 뺀 이유).
- 전환 규칙(설계 당시, P2-01~P2-02 동안만 유효): P2-01은 `environment`를 optional로 받고 없으면
  `spec.data`·`spec.execution`·`graph.missing_policy`에서 만들었다. 브리지는 `RunEnvironment`의 owner인
  **`domain/backtest`**가 소유했다(`environment_from_legacy_spec(spec) -> RunEnvironment`).
  `application/backtest_run`에 두면 `portfolio_design → backtest_run` 화살표가 생겨 기존
  `backtest_run → portfolio_design`과 순환이 되고 `backend/tests/architecture/test_dependency_direction.py`가
  실패한다. 경계 규칙은 application → application을 "다른 유스케이스의 outgoing port를 소비할 때만"
  허용하는데 브리지는 port가 아니라 로직이다. 이 브리지는 P2-03에서 삭제됐다(아래 구현 결과).

**구현 결과(P2-03·P2-09).** 위 전환 규칙의 브리지는 지금 없다.

- P2-03이 `data`·`execution`을 모델에서 지우면서 `environment_from_legacy_spec`를 삭제하고
  `_bridge.py`를 `_requirement.py`로 개명했다. 남은 규칙 하나를 그 파일의 `require_environment`가 소유한다:
  **실행 설정은 요청이 싣는다.** 요청 모델의 타입은 `RunEnvironment | None`으로 두고, 비어 있으면
  기본값을 지어내지 않고 `run_environment.required`(`MissingRunEnvironmentError`)로 거절한다. #351부터 세
  실행 경로(백테스트 실행·portfolio preview·추적) 모두 HTTP 422 코드는 `backtest.run.environment_required`다.
  타입을 필수로 바꾸지 않은 까닭은 pydantic의 영문 "Field
  required" 대신 프론트가 번역할 코드를 주기 위해서다(PLAN P2-03 결정 5·7).
- 은퇴 문서(1.0·1.1)의 옛 실행 설정은 업그레이드로만 들어온다. 업그레이더가 문서에서 떼어 낸 원문
  값(`RetiredExecutionSettings`)을 `domain/backtest/_retired.py`의
  `environment_from_retired_settings`가 `RunEnvironment`로 바꾼다. 필수 값(기간·유니버스)이 없거나
  하나라도 읽히지 않으면 실행 설정 전체를 비우고 그 자리를 결과 값(`RetiredEnvironment.problems`)으로
  돌려준다(PLAN P2-09 결정 5). 변환 규칙의 owner가 `domain/backtest`인 까닭은 설계 당시 브리지와
  같다(`domain.strategy → domain.backtest`는 순환).

### D7. 1.1 → 1.2 업그레이드와 동결 이력

설계 당시(2026-09-20) `domain/strategy/_upgrade.py`는 **단일 버전 변환기**였다. `UPGRADE_STEPS`가
평탄한 step 튜플이었고, `_step_schema_version`이 곧장 `CURRENT_SCHEMA_VERSION`을 찍었으며,
`is_legacy_document`가 `== "1.0"`을 단정하고, `apply_upgrade_steps`가 1.0이 아니면
`NotALegacyDocumentError`를 냈다. step만 이어 붙이면 1.0 문서가 1.1 step과 1.2 step을 한 번에 맞아
중간 상태 검증이 사라지고, 1.1 입력은 거부된다. 그래서 **버전 디스패치로 다시 썼다**(P2-09). 아래
목록은 설계 결정이고, 구현이 달라진 곳은 이 절 끝 "구현 결과"가 정본이다.

- `UPGRADE_STEPS`의 키는 from-version(`"1.0"`·`"1.1"`)이다. 값의 타입은 이 절 끝 구현 결과에 적었다.
- 문서의 `schema_version`에서 시작해 `CURRENT_SCHEMA_VERSION`까지 체인을 **순서대로** 적용하고, 각
  중간 단계마다 그 버전으로 `schema_version`을 찍고 검증한다. 공개 API 모양도 구현 결과에 적었다.
- 심볼 교체: `LEGACY_SCHEMA_VERSION`(단수) → `FROZEN_SCHEMA_VERSIONS`, `is_legacy_document` →
  `is_upgradeable_document`, `upgrade_document_1_0` → `upgrade_document`, `NotALegacyDocumentError` →
  `NotUpgradeableDocumentError`. `is_frozen_schema_version`은 이미 `!= CURRENT_SCHEMA_VERSION`이라
  **변경하지 않는다**.
- facade `domain/strategy/facade/document.py`의 공개 심볼과 호출자 세 곳
  (`adapters/outbound/document_codec/_upgrade_source.py`,
  `adapters/outbound/strategy_sqlite/_record_codec.py`,
  `application/strategy_authoring/_service.py`)을 같은 PR에서 갱신한다.
- dict 경로·source 경로(ruamel round-trip)는 같은 step 맵을 쓰고 drift fail-closed(1.1 spec D3 유지).
- 변환: `schema_version` → `"1.2"`; `data`·`execution`·`graph.missing_policy` 제거 후 **응답의
  `environment`로 반환**(팩터별 결측 정책이 서로 다르면 첫 팩터 값을 쓰고 warning. 판정 기준은
  구현 결과에 적었다);
  `signal.normalization: none` 명시; `saved_factor`·`saved_subgraph` 노드가 있으면 업그레이드 거부
  (`strategy_document.upgrade_unsupported_node`, 실행 경로가 원래 없었으므로 잃는 것이 없다).
- `POST /strategy-documents/upgrade` 응답에 `environment` 추가. frontend는 원문을 편집기 범위 교체
  한 번으로 적용하고 `environment`로 실행 설정 패널을 채운다.
- 1.1 revision은 1.0과 같은 동결 이력이다. `is_frozen_schema_version`은 이미 `!= CURRENT`라 변경
  없이 동결된다. saved-reference backtest는 422 `backtest.strategy.requires_upgrade`, 추적(trace)은
  422 `trace.strategy.requires_upgrade`다(구현 결과).
- golden 파일의 역할을 파일별로 고정한다. 설계 당시 `quality_momentum.v1_1.commented.yaml`은 **이미
  1.0 → 1.1 source 업그레이드의 기대 출력**이었고 세 테스트가 단언했다
  (`tests/application/test_strategy_authoring_upgrade.py`,
  `tests/contract/test_document_upgrade_source.py`,
  `tests/integration/test_strategy_document_upgrade_http_api.py`). 이름을 겹쳐 쓰지 않는다.
  - `quality_momentum.v1_1.commented.yaml` — 1.0 → 1.1 **중간 단계** 고정용(현행 유지).
  - `quality_momentum.v1_2.commented.yaml` — 1.0 문서의 **최종** 기대 출력(신규). 위 세 단언이 이
    파일로 옮겨간다.
  - `quality_momentum.v1_1.yaml` — 보존된 1.1 원본(현행 `quality_momentum.yaml` 복사, 1.1 → 1.2
    업그레이드 입력).
- golden 단언: 1.0 원본 → 1.2 원문(주석·순서 보존) → dict 경로와 tree 동일. 업그레이드된 문서의
  preview 결과가 1.1 결과와 같다(`normalization: none` 보존).

**구현 결과(P2-03·P2-09).** 정본은 `domain/strategy/_upgrade.py`와 PLAN P2-09 결정이다.

- `UPGRADE_STEPS: Mapping[str, tuple[tuple[str, UpgradeStep], ...]]`다. 값은 이름 붙은
  `(이름, step)` 쌍이고(순서 고정 테스트와 단계 실패 메시지가 이름을 읽는다), `schema_version`을 찍는
  step은 단계 밖으로 빠졌다. 디스패처(`apply_upgrade_steps`)가 단계마다 **그 단계의 목표 버전**(체인의
  다음 키)을 찍고, 같은 키의 `_STAGE_LEFTOVERS`로 그 단계가 없애야 하는 옛 모양이 남았는지 검증한다.
  남으면 `NotUpgradeableDocumentError`다. `FROZEN_SCHEMA_VERSIONS`와 `UPGRADE_CHAIN`은 이 맵의 키에서
  유도한다(PLAN P2-09 결정 1).
- 공개 API는 두 개다: 새 tree를 만드는 `upgrade_document(tree, *, until=None)`와 source 경로(ruamel
  CST)가 쓰는 제자리 판 `apply_upgrade_steps(document, *, until=None)`. 둘 다
  `UpgradeOutcome(tree, source_version, environment, warnings)`를 돌려준다. `source_version`은 체인을
  시작한 버전이다. 도메인의 `environment`는 `RunEnvironment`가 아니라 `RetiredExecutionSettings | None`
  (문서에서 떼어 낸 원문 값)이고, 1.1 → 1.2 단계를 지났을 때만 있다(`until`로 그 앞에서 멈추면 `None`).
  `until`은 중간 golden(`quality_momentum.v1_1.commented.yaml`)을 바이트로 고정하는 데 쓴다(결정 2).
- `RunEnvironment`로 바꾸는 일은 application이 `domain/backtest`의 `environment_from_retired_settings`를
  불러 한다(D6 구현 결과). 그래서 `POST /api/v1/strategy-documents/upgrade` 응답의 `environment`는
  **nullable** `RunEnvironment`다. 필수 값(기간·유니버스)이 없거나 읽히지 않는 값이 있어 옮기지
  못했으면 `null`이고, 못 옮긴 자리는 warning `strategy_document.upgrade_environment_unavailable`이
  pointer와 함께 짚는다. 기본값을 지어내지 않는다.
- **선언 버전 규칙**(Phase 2 감사 NB-1, 결정 3): 체인은 문서가 선언한 은퇴 버전에서만 시작하고 그보다
  앞선 단계는 타지 않는다. 판정의 owner는 `_chain_start` 하나이고 `is_upgradeable_document`도 같은
  판정을 읽는다. 버전 줄이 현재 판(1.2)인데 1.0 모양이 섞인 문서는 업그레이드가 아니라 제자리에서 고칠
  구조 오류(`structure.legacy_shape`)다. 선언된 은퇴 버전보다 앞선 모양이 섞였거나(1.1 선언 + 1.0 키),
  버전 줄이 없거나, 모르는 버전이면 거절한다. 은퇴 버전은 닫힌 집합이라 `"0.9"`·`"draft"` 같은 값도
  거절하고, 따옴표 없는 `1.0`(YAML float)은 문자열로 맞춘다.
- 결측 정책 충돌 판정은 **실효 값** 기준이다. 결측 정책을 생략한 팩터는 1.1 기본값 `drop`으로 센다
  (P2-09 리뷰 DEFECT-P1-1, 결정 6). warning 코드는 닫힌 `Literal` `UpgradeWarningCode` 세 개다:
  `strategy_document.upgrade_missing_policy_conflict`, `strategy_document.upgrade_weighting_rule_changed`
  (`weighting: factor_score` 문서의 비중 규칙 변화, 결정 7), `strategy_document.upgrade_environment_unavailable`.
- saved-reference 실행 거절 코드는 run 경로 422 `backtest.strategy.requires_upgrade`
  (`adapters/inbound/http_api/_backtest_contract.py`), 추적 경로 422 `trace.strategy.requires_upgrade`
  (`_trace_contract.py`)다. 설계 문장의 `strategy_revision_requires_upgrade`는 구현된 적이 없다.
- 저장 row에 `saved_*` 노드가 있으면 repository codec이 `StrategyRepositoryStorageError`로 멈추고,
  업그레이드 API는 422 `strategy_document.upgrade_unsupported_node`를 낸다(결정 11).

### D8. 연산자 카탈로그 (backend owner)

팩터에는 `FactorDefinition.description`이 있지만 연산자에는 없다. `domain/factor/_operators.py`에
`OperatorDefinition(operator, kind, arity, params, output_type_rule, unit_rule, availability,
description_key, formula_key, example)`을 두고 `GET /api/v1/strategy-documents/operators`와 runtime
schema(`x-description-key`, `x-operator`)로 내려준다. **레지스트리 키는 `(kind, operator)` 쌍이고
항목은 23개다.** `rank`가 `cross_sectional`과 `group` 양쪽에 있어 이름 단독 키는 충돌하며,
`ComparisonNode.operator`(`FactorComparisonOperator` 5개)도 팔레트·설명 대상이라 빼지 않는다. 문장은 frontend i18n(`operator.<name>.*`)이
렌더한다(적용 조건 문장과 같은 소유 규칙: 키는 backend, 문장은 소비자별).

레시피 팔레트, 고급 캔버스 팔레트, Contract Inspector가 같은 카탈로그를 읽는다. frontend에 연산자
목록·설명을 손으로 적지 않는다.

### D9. 그래프 표현의 세 수준은 전부 source 트랜잭션 위에 얹힌다 (1.1 spec D5 유지)

| 수준 | 투영 입력 | 편집 |
|---|---|---|
| 파이프라인(전략 전체) | runtime schema × parse tree × compile 진단 → 통상 퀀트 프레임워크의 단계 모델(`pipeline-projection.ts`): 1 유니버스(Universe) `eligibility`, 2 알파 팩터(Alpha) `factors`+`signal`, 3 포트폴리오 구성(Portfolio) `portfolio`, 4 리스크 제약(Risk) `risk`, 5 실행(Execution) = 실행 설정 띠(문서 밖). YAML 섹션과 1:1이되, 단계는 적용되는 곳이라 유동성 필터는 1 유니버스, 리스크 역가중 원천은 3 포트폴리오 구성에 보인다(P4-01 리드 결정 2026-09-30). 단계의 선언(`x-stage`)과 읽는 규칙은 정본 대장 "그래프 표현 투영" 행이 소유한다. 문서 전체를 한국어 한 문장으로 요약한 문장(`strategy-summary`)도 같은 투영이 만든다 | 카드 컨트롤은 Form 필드 컨트롤 재사용(`replaceScalar`·`insertKey`·`remove`). 팩터 추가는 빈 그래프 팩터 `insertItem` |
| 레시피(팩터 하나) | `graph.nodes`가 D2의 체인 판정 규칙을 만족하면 순서 목록(`recipe-projection.ts`). 다중 입력 노드는 부가 입력이 전부 체인 밖 잎일 때만 체인이고, 체인 머리 재참조는 비체인이다. 아니면 "고급에서 편집" 안내 | `recipe-transactions.ts`: 단계 추가 = `addNode`(kind·id·입력·출력 자동, 다중 입력 연산자는 부가 입력 잎을 새로 만든다) + 다음 노드 재배선, 삭제 = `remove` + 재배선, 이동 = `*_node_id` 재배선, 파라미터 = `replaceScalar`. 여러 연산은 `planSourceOperations`로 한 undo 단계 |
| 고급(임의 DAG) | `graph.nodes` + backend plan | 1.1 `graph-transactions.ts` 유지. 드래그 배선은 `*_node_id` `replaceScalar`. 좌표는 local UI state |
| 실행 설정 띠 | 실행 설정 스키마 `GET /api/v1/run-environments/schema`(전략 authoring runtime schema와 별개) | 문서 밖. `run-settings.ts` 필드 |
| 기준일 미리보기 | 기존 trace API(`debug-strategy`) | 읽기 전용 |

- 탭은 **그래프 · YAML** 둘이다. 새 전략과 revision 열기의 기본 탭은 그래프. 이력(revision·diff)은
  탭이 아니라 기존 revision 화면 영역.
- 문제 목록과 "검증 통과" 배지는 탭과 무관하게 렌더된다. 진단은 pointer로 해당 카드·단계에 붙는다.
- 되돌리기·다시 실행은 툴바 버튼과 전역 단축키다. 편집기가 hidden이어도 동작한다.
- 단계 구조는 통상 퀀트 전략 프로그램(유니버스 → 알파 → 포트폴리오 구성 → 리스크 → 실행)을 따른다.
  표준 용어를 단계 이름으로 쓰고(한글 + 영문 소제목), 그 아래 한 줄 쉬운 설명을 둔다. 새 어휘를
  만들지 않는다.
- 화면 문구 규칙: 단계 이름은 위 표준 용어이고,
  카드의 컨트롤은 한국어 문장 안에 들어가 읽힌다("거래대금이 [10]억 원 [이상인] 종목만"). 용어만 있는
  문구(순위·완충·역가중)는 쓰지 않고 결과로 설명한다("20위 밖으로 5위까지 밀려도 유지"). 캔버스
  맨 위에 문서 전체를 한 문장으로 요약해 보여 주고 카드가 바뀌면 문장이 바뀐다. 문장은 i18n 틀에
  값을 끼운 것이며 frontend가 필드 목록을 손으로 적지는 않는다(스키마 `x-stage`와 i18n 키).
- 그래프 탭(파이프라인·레시피 수준)에는 YAML 식별자가 나오지 않는다. 확인: 그 DOM 텍스트에
  `_id`·`_node`·`kind:` 패턴이 없다는 e2e 단언. 고급 수준은 접힌 영역에서만 노출.

### D10. 상태 소유권 (1.1 spec D8 갱신)

| 상태 | 소유자 |
|---|---|
| 전략 논리(spec, spec_hash) | backend compile, `StrategySpec` 1.2 |
| 실행 설정 | `RunEnvironment`(domain/backtest). 편집 중 값은 frontend 실행 설정 패널, 실행된 값은 run manifest |
| 1.0 → 1.1 → 1.2 변환 | `domain/strategy/_upgrade.py` `UPGRADE_STEPS` |
| 연산자 정의·설명 키·가용성 | `domain/factor/_operators.py` |
| 정규화 방식과 합성 공식 | `domain/portfolio/_compiler.py`가 `signal.normalization`을 읽는다 |
| 단일 입력 체인 판정·순서 투영 | `features/edit-strategy/model/recipe-projection.ts` |
| 4단계 투영 | `features/edit-strategy/model/pipeline-projection.ts` |
| 그래프 좌표·펼침·선택 | frontend local UI state |

### D11. 규칙·문서 갱신

| 위치 | 변경 |
|---|---|
| `docs/development/strategy-workbench-sot.md` (P0-01) | "전략 의미" 행에 "표현은 YAML과 그래프 둘" 명시, "실행 설정"·"연산자 정의"·"그래프 표현 투영" 행 신설(owner는 실제 파일, 미구현은 괄호 표기), 업그레이드 행 제목을 "1.0 → 1.1 → 1.2"로 예약, `paths:` frontmatter에 이 패키지 추가, 금지 절 캐시 키 문장에 `environment_hash`. 금지 절의 DSL 문장 유지 |
| `docs/development/strategy-workbench-sot.md` (후속 PR) | 실행 설정·연산자·투영 행의 "(아직 없음)" 표기 해제는 각 구현 PR(P2-01·P1-03·P4-01·P5-01). 금지 절은 두 문장이 각각 주체를 갖는다 — "1.0 → 1.1 업그레이드 규칙" 문장을 "1.0 → 1.1 → 1.2"로 고치는 것은 P2-09, "JSON/Form/Graph/Diff projection" 문장 갱신은 P4-04. 1.2 업그레이드 step 반영도 P2-09 |
| ADR 2026-09-04 | D8 대상 사용자·완료 정의 개정 링크 |
| 1.1 spec | 머리말에 이 문서로의 확장 링크 |
| 로드맵 | 완료 정의 원문 복귀, M8 "custom formula editor"는 여전히 non-goal |
| `docs/manual/strategy-workbench/README.md`, `README.md`, `frontend/README.md`, `backend/FACTORS.md` | 1.2 문법, 실행 설정, 그래프 화면, 예시 전략 5개(튜토리얼) |
| fixture | `quality_momentum.yaml` 1.2, `.v1_1.yaml`(1.1 원본, 업그레이드 입력), `.v1_1.commented.yaml`(1.0 → 1.1 중간 단계), `.v1_2.commented.yaml`(1.0 최종 golden), `ideas/*.yaml` 5개(완료 정의, 레시피 빌더 산출 형태) |

## 3. Non-goals

- 새 팩터 표기(`steps` 등), 표현식 문자열 DSL, 단위 literal, YAML anchor/alias. **기존 YAML 그래프
  문법은 그대로다.**
- `portfolio`·`risk`·`signal` 섹션 재구성(discriminated union). 1.1의 flat 유지 + 적용 조건 경고
- Form·JSON 탭의 유지(은퇴한다). Diff는 이력으로 남는다
- `saved_factor`·`saved_subgraph`·재사용 팩터 라이브러리(M8)
- 파라미터 탐색 UI(M6)
- KRX 외 시장, 일별 외 빈도(실행 설정 enum은 하나뿐이어도 남긴다)
- 다중 사용자 동시 편집, 자동 merge
- 1.0·1.1 revision의 in-place 재해시나 DB 마이그레이션
- Rust engine 변경
- 자연어 → 전략 생성(LLM)

## 4. Phase와 PR 스택 개요

Phase 1은 규칙 변경 없이 1.1 위에서 끝나며 1.2 뒤에도 그대로 남는다. Phase 2~3이 언어(실행 설정
분리), Phase 4~6이 그래프 표현이다. 상세 acceptance는 WORKFLOW.md, 상태는 PLAN.md가 소유한다.

| Phase | 목표 | PR |
|---|---|---|
| P0 | 기획 패키지·계약 문서 개정 | P0-01 |
| P1 | 화면 안에서 끝나는 마찰 제거(진단·되돌리기·한글 어휘·연산자 카탈로그·조용한 실패) | P1-01 ~ P1-05 |
| P2 | backend schema 1.2(실행 설정 분리, 추가 필드, 단일 게이트, 업그레이더) | P2-01 ~ P2-09 |
| P3 | frontend 1.2 적응(SDK·실행 설정 패널·업그레이드·e2e·매뉴얼) | P3-01 ~ P3-03 |
| P4 | 그래프 표현 1수준 파이프라인(4단계 카드, 팩터 카드, 미리보기, 탭 둘로, 빈 화면 e2e) | P4-01 ~ P4-04 |
| P5 | 그래프 표현 2수준 레시피(체인 투영·트랜잭션, 팔레트, 결과 미리보기, 아이디어 5개 e2e) | P5-01 ~ P5-03 |
| P6 | 그래프 표현 3수준 고급 노드 캔버스(라이브러리 ADR, 드래그 배선, 노드 위 진단, 마감) | P6-01 ~ P6-03 |

## 5. 완료 정의(initiative)

1. 감사의 아이디어 5개가 각각 그래프 탭(파이프라인·레시피 수준)만으로 빈 문서에서 만들어져
   백테스트 실행까지 도달한다(e2e 5건, `fixtures/strategy_documents/ideas/*.yaml`이 그 결과 원문과
   같은 hash).
2. 그래프 탭 파이프라인·레시피 수준 DOM에 YAML 식별자가 없다(e2e 단언).
3. compile "검증 통과" 문서가 preview·backtest에서 422가 나지 않는다(fixture 전수 + property).
4. 1.1 fixture 전부가 업그레이더를 거쳐 1.2로 hydrate되고, 업그레이드된 문서의 백테스트 결과가
   1.1 결과와 같다(`normalization: none` 보존 검증).
5. 같은 전략을 다른 실행 설정으로 돌려도 `spec_hash`가 같다(e2e).
6. Phase 종료마다 SoT·책임분리 감사 서브에이전트가 blocking 0.

아이디어 3의 이진 주 점수 동점은 전략에 선언한 보조 팩터·방향으로 해소한다(2026-10-02 사용자 확정).
예제 `ma20_breakout.yaml`은 60일 모멘텀을 보조 팩터로 선언하고 높은 값을 우선한다. 이는 예제의
선택이며 공통 엔진이 투자 지표를 고정하지 않는다. 주 점수는 이진 팩터 하나이며 보조값은 alpha
합성에서 빠진다. 실행 결측 정책 후 잔여 결측은 같은 주 점수의 유효 보조값 뒤, 최종 동점은 기존
종목 ID 순서다. 주 이진 팩터의 4개 노드 형태는 유지하고 보조 팩터는 별도 레시피다.

정본 ID가 필요한 재현 작업은 그래프의 접힌 **식별자(YAML)**에서 팩터 ID를 바꿀 수 있다.
일반 제작은 이 영역을 열지 않아도 검증·실행할 수 있다. 영역을 닫으면 기본 파이프라인·레시피에
식별자가 노출되지 않으며, 정본 hash 검사는 ID를 포함한 `spec_hash`를 그대로 비교한다.

## 6. 테스트

- **backend**: 1.2 fixture(yaml·json·legacy·minimal) 같은 hash golden; 1.1 → 1.2 업그레이드 dict·source
  golden(주석·순서 보존); `RunEnvironment` hash·manifest; normalization 3종 수치 검증(1.1 `none`
  회귀 포함); boolean 승격·scalar 거부·field_missing이 compile에서 나는지; 횡단면 eligibility 규칙;
  `risk_factor_id`; 연산자 카탈로그 ↔ 스키마 enum 일치; group 연산자 unsupported 분기.
- **frontend 단위**: `recipe-transactions` property test(임의 단일 입력 체인 문서·임의 연산에 대해
  `parse(apply(op, source)).tree == applyToTree(op, tree)`, 체인 불변식 유지, 무관한 줄 바이트 보존);
  `recipe-projection` 체인 판정(분기·다중 입력·미참조 노드는 비체인); `pipeline-projection` 스키마
  fixture 유도; 실행 설정 패널 기본값이 실행 설정 스키마 엔드포인트(`/run-environments/schema`)에서 오는지;
  업그레이드 응답 `environment` 적용.
- **e2e**: 빈 문서 → 파이프라인에서 팩터 추가 → 레시피 3단계 → 미리보기 → 백테스트(식별자 0개
  단언); 아이디어 5개; 1.1 revision 열기 → 업그레이드 → 실행 설정 채워짐 → 백테스트; 고급 캔버스
  드래그 배선 → YAML 반영 → 되돌리기.

## 7. 롤백

- P1은 PR 단위 revert 가능. 1.1 계약을 바꾸지 않는다.
- P2는 backend만 바꾼다. P2-09(업그레이더) merge 전에는 실 DB에 1.2 revision을 저장하지 않는다.
  P2-01의 브리지 덕에 P2-01만 merge된 상태는 1.1과 완전 호환이다.
- P3 이후는 frontend feature 모듈 추가·재배치라 PR 단위 revert 가능. 그래프 탭을 숨기고 Form 탭을
  되살리면 1.1 GUI 편집 화면으로 돌아간다(P4-04 전까지 Form 코드는 남아 있다).

## 8. 대안

- **팩터 표기를 새로 만든다(`steps`)**: 배관이 문서에서 사라지고 hash가 표기와 무관해지지만 언어가
  둘이 되고(steps·nodes) 역변환·확장 엔드포인트가 필요하다. 제품 소유자가 "기존 YAML은 남긴다"로
  거부(2026-09-20). 배관 숨기기는 그래프 UI가 맡는다.
- **`portfolio`·`risk`·`signal`을 역할별 섹션으로 재구성**: 모델·컴파일러·UI가 한꺼번에 바뀌고
  기존 YAML 사용자의 문서가 전부 바뀐다. 실행 설정 분리만으로 목표(hash에서 환경 제거)가 달성되므로
  미룬다.
- **표현식 문자열 DSL**: ADR 2026-09-04 non-goal 유지.
- **템플릿 갤러리를 주 진입 경로로**: 제품 소유자 거부. 튜토리얼에만 둔다.
- **실행 설정을 revision에 함께 저장**: hash에서 뺀 이유와 모순. run manifest에만 기록한다.
- **Form 탭 유지**: 표현이 셋이 되어 "YAML과 그래프 둘"이라는 결정과 어긋난다. Form의 컨트롤은
  그래프 카드가 재사용한다.
