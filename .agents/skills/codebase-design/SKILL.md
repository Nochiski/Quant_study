---
name: codebase-design
description: 깊은 모듈(작은 인터페이스 뒤에 많은 동작)을 설계하는 공용 어휘와 원칙 — 모듈 · 인터페이스 · 깊이 · seam · adapter · leverage · 지역성, 삭제 시험. 모듈 인터페이스를 설계 · 개선할 때, 깊게 만들 후보를 찾을 때, seam 을 어디에 둘지 정할 때, 테스트하기 쉽게 · 에이전트가 찾아가기 쉽게 고칠 때, 다른 스킬이 이 어휘를 쓸 때 쓴다.
metadata:
  source: mattpocock/skills@4ae2317ddb22 skills/engineering/codebase-design (MIT — 고지는 THIRD-PARTY-NOTICES). 한국어로 옮기고 예시를 turbot 의 Python 코드로 바꾸고, 테스트 · 레이어 규칙을 `docs/development/testing.md` · `backend/docs/development/package-boundary.md` · `frontend/docs/development/fsd.md` 에 연결했다
---

# codebase-design — 깊은 모듈 설계

**깊은 모듈**을 설계한다: 작은 인터페이스 뒤에 많은 동작을 두고, 깔끔한 seam 에 놓고, 그 인터페이스로 테스트한다. 코드를 설계하거나 구조를 바꾸는 모든 자리에서 이 어휘와 원칙을 쓴다. 목표는 호출자에게 leverage, 유지보수하는 사람에게 지역성, 모두에게 테스트하기 쉬움이다.

이 어휘는 레이어 규칙 안에서 모듈 모양을 따질 때 쓴다 — 아래 방향을 바꾸지 않는다.

- **backend**: 헥사고날 `adapters/inbound · adapters/outbound → application → domain`, 구체 adapter 를 고르는 곳은 composition root `bootstrap` 하나다. 노드(`<layer>/<responsibility>`)끼리는 `facade/` 로만 import 하고 `facade/__init__.py` 의 `DEPENDS_ON` 에 선언한다. 정본은 `backend/docs/development/package-boundary.md`, 게이트는 `backend/tests/architecture/`(`test_dependency_direction.py` 등)다.
- **frontend**: FSD `app → pages → widgets → features → entities → shared`, slice 밖에서는 `index.ts` 만 거친다. 정본은 `frontend/docs/development/fsd.md`, 게이트는 `npm run lint` 의 `boundaries/dependencies` 다.

backend 에서 바깥 seam 은 대개 application 이 소유한 outgoing port(`application/<use_case>/ports/outgoing/`)이고, 그 adapter 는 `adapters/outbound/<provider>` 다. 노드의 `facade/` 는 다른 노드가 이 모듈을 쓰는 인터페이스다.

## 어휘

같은 말을 정확히 쓴다 — 말이 일정한 것이 이 어휘의 핵심이다.

**모듈** (module): 인터페이스와 구현이 있는 모든 것. 크기를 따지지 않는다 — 함수 · 클래스 · 패키지 · 여러 레이어에 걸친 묶음. _피할 말_: 유닛. 추상적인 모듈을 「컴포넌트」 · 「서비스」로 부르지 않는다 — backend application 의 `*Service` 클래스(예: `BacktestRunService`) · frontend React 컴포넌트처럼 실제 종류를 가리킬 때만 그 이름을 쓴다.

**인터페이스** (interface): 호출자가 모듈을 바르게 쓰려면 알아야 하는 전부 — 타입 시그니처뿐 아니라 불변식 · 순서 제약 · 오류 모드 · 필요한 설정 · 성능 특성. _피할 말_: 시그니처(타입 표면만 가리켜 좁다). 「API」는 HTTP endpoint(`/api/v1/…`)를 가리킬 때만 쓴다.

**구현** (implementation): 모듈 안의 코드. adapter 와 다르다 — adapter 는 작은데 구현이 클 수도(`equity_duckdb` 원장 adapter), 반대일 수도(`fake_broker` 같은 인메모리 fake) 있다. seam 이 논점이면 「adapter」, 아니면 「구현」.

**깊이** (depth): 인터페이스에서의 leverage. 호출자(또는 테스트)가 배워야 하는 인터페이스 한 단위로 쓸 수 있는 동작의 양. 작은 인터페이스 뒤에 많은 동작이 있으면 **깊은** 모듈, 인터페이스가 구현만큼 복잡하면 **얕은** 모듈이다.

**seam** _(Michael Feathers)_: 그 자리를 고치지 않고도 동작을 바꿀 수 있는 곳 — 모듈의 인터페이스가 놓이는 *위치*. seam 을 어디에 둘지는 그 뒤에 무엇을 둘지와 따로 정하는 설계 결정이다. _피할 말_: seam 을 「경계」라고 부르기 — 이 저장소의 「레이어 경계」(의존 방향) · 「책임 경계」와 뜻이 다르다.

**adapter**: seam 에서 인터페이스를 채우는 구체적인 것. 안에 든 것이 아니라 *역할*(어느 자리를 채우나)을 말한다.

**leverage**: 깊이가 호출자에게 주는 것. 배운 인터페이스 한 단위로 더 많은 일을 한다. 구현 하나가 호출처 N 곳과 테스트 M 개에서 값을 한다.

**지역성** (locality): 깊이가 유지보수하는 사람에게 주는 것. 변경 · 버그 · 지식 · 검증이 호출자들에게 흩어지지 않고 한 곳에 모인다 — 한 번 고치면 모든 곳이 고쳐진다. 이 저장소의 「정본(SoT) 하나」와 같은 방향이다.

## 깊은 모듈과 얕은 모듈

**깊은 모듈** = 작은 인터페이스 + 많은 구현:

```
┌─────────────────────┐
│   작은 인터페이스    │  ← 메서드 적음, 인자 단순
├─────────────────────┤
│                     │
│      깊은 구현       │  ← 복잡한 로직이 숨어 있음
│                     │
└─────────────────────┘
```

**얕은 모듈** = 큰 인터페이스 + 적은 구현(피한다):

```
┌─────────────────────────────────┐
│          큰 인터페이스           │  ← 메서드 많음, 인자 복잡
├─────────────────────────────────┤
│  얇은 구현                       │  ← 그대로 넘기기만 함
└─────────────────────────────────┘
```

인터페이스를 설계할 때 묻는다:

- 메서드 수를 줄일 수 있나?
- 인자를 단순하게 할 수 있나?
- 복잡한 것을 더 안쪽에 숨길 수 있나?

## 원칙

- **깊이는 구현이 아니라 인터페이스의 성질이다.** 깊은 모듈도 안은 작고 바꿔 끼울 수 있는 부품으로 이뤄질 수 있다 — 그 부품이 인터페이스에 드러나지 않을 뿐이다. 모듈은 인터페이스의 **바깥 seam** 말고도 자기 구현과 자기 테스트만 쓰는 **안쪽 seam** 을 가질 수 있다.
- **삭제 시험.** 그 모듈을 지운다고 상상한다. 복잡함이 사라지면 그냥 넘겨주기만 하던 모듈이다. 복잡함이 호출처 N 곳에 다시 나타나면 제 몫을 하던 모듈이다.
- **인터페이스가 곧 테스트 표면이다.** 호출자와 테스트는 같은 seam 을 지난다. 인터페이스를 *지나쳐* 안을 테스트하고 싶다면 모듈 모양이 틀렸을 가능성이 크다.
- **adapter 가 하나면 가정한 seam, 둘이면 진짜 seam.** seam 너머에서 실제로 바뀌는 것이 없으면 seam 을 만들지 않는다.

## 테스트하기 쉬운 인터페이스

좋은 인터페이스는 테스트를 자연스럽게 만든다. 대역 우선순위(real > fake > mock) · 주입 규칙은 `docs/development/testing.md` 「테스트 대역: real > fake > mock」(frontend 는 `frontend/docs/development/testing.md`)이 정한다.

1. **의존성을 만들지 말고 받는다.**

   ```python
   # 테스트하기 쉽다 — 테스트는 fake_broker 를 넣는다
   def send_intent(intent: Intent, broker: BrokerPort) -> OrderFact: ...

   # 테스트하기 어렵다 — 키움 모의 서버 없이는 돌릴 수 없다
   def send_intent(intent: Intent) -> OrderFact:
       broker = KiwoomMockBroker(...)
   ```

2. **부수 효과 대신 결과를 돌려준다.**

   ```python
   # 테스트하기 쉽다 — 돌려받은 주문안을 현금 · 비중 같은 성질로 단언한다(domain/rebalance 의 모양)
   def plan_rebalance(...) -> RebalancePlan: ...

   # 테스트하기 어렵다 — 결과를 보려면 계좌 상태를 뒤져야 한다
   def apply_rebalance(account: Account, ...) -> None:
       account.cash_krw -= cost
   ```

3. **표면을 작게.** 메서드가 적으면 필요한 테스트가 적고, 인자가 적으면 테스트 준비가 단순하다.

## 관계

- **모듈**은 **인터페이스**를 하나 갖는다(호출자와 테스트에 보이는 표면).
- **깊이**는 **모듈**의 성질이고 **인터페이스**를 기준으로 잰다.
- **seam** 은 **모듈**의 **인터페이스**가 놓이는 곳이다.
- **adapter** 는 **seam** 에 놓여 **인터페이스**를 채운다.
- **깊이**는 호출자에게 **leverage**, 유지보수하는 사람에게 **지역성**을 준다.

## 버린 틀

- **구현 줄 수 ÷ 인터페이스 줄 수로 재는 깊이**(Ousterhout): 구현을 부풀리면 점수가 오른다. 대신 leverage 로 잰다.
- **「인터페이스」를 TypeScript `interface` 키워드 · `Protocol` · 클래스의 public 메서드로 보는 것**: 너무 좁다. 여기서 인터페이스는 호출자가 알아야 하는 모든 사실이다.

## 더 깊이

- **의존성을 보고 얕은 모듈 묶음을 깊게 만들기** — [deepening](references/deepening.md): 의존성 분류, seam 원칙, 테스트를 겹치지 말고 바꾸기.
- **인터페이스 대안 탐색** — [design-it-twice.md](references/design-it-twice.md): 병렬 서브에이전트가 인터페이스를 서로 아주 다르게 설계하고 깊이 · 지역성 · seam 위치로 비교한다.
