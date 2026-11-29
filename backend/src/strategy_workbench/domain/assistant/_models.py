"""AI 어시스턴트 순수 타입 (설계 spec D2).

공급자 SDK·HTTP·저장소를 모르는 값 타입만 둔다. 공급자 adapter는 여기 타입을 자기 형식으로
옮기고, application은 여기 타입으로 도구 루프와 제안 검증을 돌린다.

실패는 예외가 아니라 값으로 나른다(`docs/development/python.md` errors-as-values). `ProbeResult`는
연결 테스트 결과를, `Failure`는 턴이 끝난 이유를, `ProposalCompileResult`는 제안 YAML의 검증
결과를 각각 사유 enum과 함께 담는다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, TypeAlias

__all__ = [
    "DEFAULT_MAX_OUTPUT_TOKENS_PER_CALL",
    "DEFAULT_MAX_SEARCH_USES",
    "DEFAULT_MAX_TOOL_ROUNDS",
    "DEFAULT_MAX_TURN_OUTPUT_TOKENS",
    "DEFAULT_TURN_TIMEOUT_SECONDS",
    "ChatEvent",
    "ChatMessage",
    "ChatRole",
    "Done",
    "Failure",
    "FailureCode",
    "ProbeFailure",
    "ProbeResult",
    "Proposal",
    "ProposalCompileResult",
    "ProposalDiagnostic",
    "ProviderKind",
    "ProviderProfile",
    "ResearchCapability",
    "SearchActivity",
    "SearchBudgetExhausted",
    "SequencedEvent",
    "Source",
    "StrategyProposal",
    "TextDelta",
    "ThinkingSummary",
    "ToolCall",
    "ToolResult",
    "ToolResultSummary",
    "ToolSpec",
    "Turn",
    "TurnRequest",
    "TurnStatus",
    "Usage",
]

# 턴의 상한 기본값 (설계 spec D3). 이 파일이 숫자의 유일한 소유자다. 서비스·러너·adapter가 각자
# 리터럴을 들면 한쪽만 바뀌었을 때 조용히 어긋난다.
#
# 값을 정하는 쪽과 집행하는 쪽은 다르다. 라운드·검색·토큰 상한은 application이 값을 정해
# `TurnRequest`에 싣고, 실제로 세고 끊는 것은 호출 루프의 주인인 공급자 adapter다. 타임아웃만
# `AssistantTurnRunner`가 집행한다(spec D3 "턴의 상한과 종료").
DEFAULT_MAX_TOOL_ROUNDS = 12
DEFAULT_MAX_SEARCH_USES = 8
DEFAULT_MAX_OUTPUT_TOKENS_PER_CALL = 16_000
DEFAULT_MAX_TURN_OUTPUT_TOKENS = 64_000
DEFAULT_TURN_TIMEOUT_SECONDS = 300.0

# 의미 있는 호출 하나의 최소 출력 토큰. 남은 턴 예산이 이보다 작으면 adapter는 호출하지
# 않고 예산 소진으로 끝낸다. 1토큰짜리 호출은 답을 만들지 못하면서 비용과 지연만 쓴다.
#
# **집행은 adapter지만 값은 여기가 소유한다.** 두 adapter가 각자 상수를 들면 한쪽만 올렸을
# 때 같은 `TurnRequest`가 공급자에 따라 다른 지점에서 예산 소진으로 끝난다. 그 차이는 예산
# 경계에서만 드러나 재현이 어렵다. 공급자마다 다른 값이 정말 필요해지면 그때 `TurnRequest`에
# 실어 보내는 값으로 승격한다 — adapter가 자기 리터럴을 되살리는 것이 아니다.
MIN_CALL_OUTPUT_TOKENS = 256


class ProviderKind(StrEnum):
    """지원 공급자. 값은 저장·전송 계약이므로 화면 이름(Claude/Codex)과 분리한다."""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class ProbeFailure(StrEnum):
    """연결 테스트가 실패한 사유.

    화면이 "키를 확인하세요"와 "잠시 후 다시"를 구분하려면 필요하다.
    """

    AUTH = "auth"
    MODEL_NOT_FOUND = "model_not_found"
    NETWORK = "network"
    RATE_LIMIT = "rate_limit"
    UNKNOWN = "unknown"


# 사유별 고정 문구. 연결 테스트 결과로 사람에게 보여 줄 문장은 이 표가 전부다.
_PROBE_MESSAGES: Mapping[ProbeFailure, str] = MappingProxyType(
    {
        ProbeFailure.AUTH: "API 키가 거부되었습니다. 키를 다시 확인하세요.",
        ProbeFailure.MODEL_NOT_FOUND: "모델을 찾을 수 없습니다. 모델 이름을 확인하세요.",
        ProbeFailure.NETWORK: "공급자에 연결하지 못했습니다. 네트워크를 확인하세요.",
        ProbeFailure.RATE_LIMIT: "요금 한도에 걸렸습니다. 잠시 후 다시 시도하세요.",
        ProbeFailure.UNKNOWN: "연결 테스트가 알 수 없는 이유로 실패했습니다.",
    }
)
_PROBE_OK_MESSAGE = "연결을 확인했습니다."


@dataclass(frozen=True)
class ProviderProfile:
    """사용자가 등록한 공급자 연결 하나. 비밀은 여기 없고 `ProviderSecretStore`가 가진다."""

    profile_id: str
    kind: ProviderKind
    label: str
    model: str
    base_url: str | None
    created_at: datetime
    active: bool


@dataclass(frozen=True)
class ProbeResult:
    """연결 테스트 결과. `ok`가 거짓이면 `failure`가 사유를 말한다.

    **`message`는 필드가 아니라 `failure`에서 유도된다.** `Failure.message`와 같은 이유로 SDK 예외
    문자열·응답 본문이 여기 들어올 자리를 아예 없앴다(spec D2). 공급자 인증 오류 본문은
    `Incorrect API key provided: sk-proj-…`처럼 키 조각을 그대로 담는 일이 흔하고, 이 값은
    설정 화면의 "연결 테스트" 결과로 HTTP 응답 본문까지 그대로 나간다. 한 번 새면 회수 경로가
    없으므로 adapter는 사유(`ProbeFailure`)만 고르고 문장은 고르지 못한다.

    진단이 더 필요한 adapter는 자기 로컬 로그에 남긴다.
    """

    ok: bool
    latency_ms: int | None = None
    failure: ProbeFailure | None = None

    def __post_init__(self) -> None:
        if self.ok and self.failure is not None:
            raise ValueError(
                "a successful probe must not carry a failure reason — "
                f"ok={self.ok} failure={self.failure.value!r}"
            )
        if not self.ok and self.failure is None:
            raise ValueError(
                f"a failed probe must name its reason — ok={self.ok} failure=None; "
                f"expected one of {[member.value for member in ProbeFailure]}"
            )

    @property
    def message(self) -> str:
        """사유별 고정 문구. 호출자가 문장을 정하지 않는다."""
        if self.failure is None:
            return _PROBE_OK_MESSAGE
        return _PROBE_MESSAGES[self.failure]


@dataclass(frozen=True)
class ToolSpec:
    """application이 선언하고 adapter가 공급자 형식으로 옮기는 도구 정의 하나."""

    name: str
    description: str
    input_schema: Mapping[str, object]  # reason: JSON Schema는 DTO가 아니라 열린 문서다


class ResearchCapability(StrEnum):
    """턴에 켜 달라고 요청하는 리서치 능력. v1은 공급자 내장 웹 검색 하나뿐이다."""

    WEB_SEARCH = "web_search"


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True)
class ChatMessage:
    """대화 메시지 하나. `turn_id`는 이 메시지를 만든 턴이다.

    사용자 메시지는 그 질문이 시작한 턴, 어시스턴트 메시지는 그 답을 낸 턴의 id를 갖는다. 화면은 이
    값으로 질문을 턴에 붙인다 — 생성 순서로 짝지으면 메시지 수와 턴 수가 어긋나는 순간(턴 행 저장
    실패, 답 텍스트 없이 끝난 턴) 질문이 다른 턴의 답에 붙는다(C-03).

    `None`은 이 칼럼이 생기기 전(assistant DB v1)에 저장돼 어느 턴 뒤에도 오지 않는 메시지뿐이다.
    새로 쓰는 메시지는 언제나 턴 id를 갖는다.
    """

    role: ChatRole
    text: str
    created_at: datetime
    turn_id: str | None


@dataclass(frozen=True)
class TurnRequest:
    """한 턴에 공급자로 넘기는 전부. adapter는 이 값 말고 다른 컨텍스트를 만들지 않는다.

    상한 네 개는 값일 뿐이고 집행은 adapter가 한다. 루프를 도는 주인이 adapter이고 이 값은 루프가
    시작하기 전에 한 번 넘어가므로, 서비스가 도중에 호출당 상한을 낮출 통로가 없다. adapter는 자기
    루프 안에서 라운드·검색·출력 토큰을 세어 다음 호출의 `max_tokens`를 줄이거나
    `Failure(TOOL_ROUNDS_EXCEEDED)`·`Failure(TOKEN_BUDGET_EXCEEDED)`로 루프를 멈춘다.
    """

    system: str
    messages: tuple[ChatMessage, ...]
    tools: tuple[ToolSpec, ...]
    research: frozenset[ResearchCapability]
    max_tool_rounds: int
    max_search_uses: int
    max_output_tokens_per_call: int
    max_turn_output_tokens: int


@dataclass(frozen=True)
class Source:
    """근거로 인용된 출처 하나."""

    title: str
    url: str


@dataclass(frozen=True)
class ProposalDiagnostic:
    """제안 YAML 검증에서 나온 진단 하나. 모델에게 돌려줘 스스로 고치게 하는 입력이다."""

    code: str
    pointer: str
    message: str
    severity: str


@dataclass(frozen=True)
class ProposalCompileResult:
    """제안 YAML을 parse·hydrate·validate한 결과. `ok`가 참일 때만 `spec_hash`가 있다."""

    ok: bool
    spec_hash: str | None
    diagnostics: tuple[ProposalDiagnostic, ...]


@dataclass(frozen=True)
class StrategyProposal:
    """모델이 제출하고 application이 검증한 전략 제안. 문서 적용은 사용자가 한다."""

    title: str
    summary: str
    rationale: str
    sources: tuple[Source, ...]
    source_text: str
    source_format: Literal["yaml"]
    compile: ProposalCompileResult


@dataclass(frozen=True)
class ToolResult:
    """도구 실행 결과. `content`는 모델에게 그대로 돌려줄 텍스트(대개 JSON 문자열)다."""

    call_id: str
    ok: bool
    content: str


class FailureCode(StrEnum):
    """턴이 정상 종료하지 못한 사유.

    `Failure.message`는 이 코드별 고정 문장에 진단 컨텍스트만 붙인다. SDK 예외 문자열·응답 본문을
    그대로 넣지 않는다(spec D2: 비밀 스크럽). 예외는 코드로만 매핑한다.
    """

    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    NETWORK = "network"
    REFUSAL = "refusal"
    PROVIDER = "provider"
    # 러너·서비스 내부 예외. 공급자 탓이 아닌 실패를 `PROVIDER`로 찍으면 이력과 화면 모두 원인을
    # 잘못 가리킨다. `message`는 다른 코드와 같이 예외 타입 이름까지만 담는다.
    INTERNAL = "internal"
    TOOL_ROUNDS_EXCEEDED = "tool_rounds_exceeded"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    PROPOSAL_INVALID = "proposal_invalid"
    OUTPUT_TRUNCATED = "output_truncated"
    TOKEN_BUDGET_EXCEEDED = "token_budget_exceeded"


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ThinkingSummary:
    text: str


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Mapping[str, object]  # reason: 모델이 보낸 열린 JSON 객체다


@dataclass(frozen=True)
class ToolResultSummary:
    call_id: str
    name: str
    ok: bool
    summary: str


@dataclass(frozen=True)
class SearchActivity:
    """모델이 실제로 한 검색 한 번. 출처가 빈 것은 검색이 실패한 경우다."""

    query: str
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class SearchBudgetExhausted:
    """이 턴의 웹 검색 횟수 상한에 닿아 남은 호출에서 검색 도구를 뺐다는 통지.

    검색이 아니므로 `SearchActivity`와 따로 둔다. 같은 종류로 흘리면 화면은 하지 않은 검색을
    그리고, 사용량 집계는 통지와 검색을 문구로 갈라야 한다(C-03, A-07 리뷰 P2-1). 모델에게 가는
    문장(`SEARCH_BUDGET_EXHAUSTED_NOTICE`)은 이 이벤트에 싣지 않는다 — 화면 문구는 소비자가
    로케일별로 소유한다.

    상한을 집행하는 공급자 adapter가 도구를 빼기 직전에 턴당 한 번 낸다. 한 번도 검색하지 않은
    턴(상한이 0)에서는 내지 않는다.
    """


@dataclass(frozen=True)
class Proposal:
    proposal: StrategyProposal


@dataclass(frozen=True)
class Usage:
    """한 번의 공급자 호출이 쓴 토큰. **세 입력 칸은 서로 겹치지 않는다.**

    `input_tokens`는 캐시 읽기·쓰기를 **제외한** 입력이고, 나머지 두 칸이 각각 캐시 읽기와
    쓰기다. 공급자가 캐시를 `input_tokens`에 **포함해** 보고하면(OpenAI) adapter가 빼서 이
    불변식에 맞춘다. 총입력은 저장하지 않고 `total_input_tokens`로 파생한다.

    그 빼기가 음수가 되는 경우(공급자가 우리가 모르는 방식으로 계약을 바꿨을 때)에만 adapter가
    `input_tokens`를 0으로 깎고 경고를 남긴다. 그 한 경우에는 세 칸의 합이 공급자가 보고한
    총입력보다 크다. 값 자체는 음수가 아니므로 이 타입의 계약은 깨지지 않지만, 합을 청구서와
    맞대는 쪽은 그런 이력이 있을 수 있음을 알아야 한다.

    이 계약은 공급자 하나의 사실 서술이 아니라 **domain이 정한 불변식**이다. 공급자마다 같은
    이름이 반대 뜻을 갖기 때문에 — Anthropic의 `input_tokens`는 캐시를 뺀 값이고 OpenAI의
    `prompt_tokens`는 캐시를 포함한다 — 여기서 하나로 못 박지 않으면 세션 집계가 한쪽을 두 번
    센다.

    나누어 두는 이유는 성분마다 단가가 다르기 때문이다. 캐시 읽기는 싸고 쓰기는 입력보다
    비싸므로, 합쳐 저장하면 비용을 되계산할 수 없다. 반대로 `input_tokens`만 더하면 집계가
    실제 청구 입력을 과소 보고한다.

    기본값 0은 호환을 위해서다. 채우지 않는 공급자 adapter와 이 필드가 생기기 전에 저장된
    이력이 그대로 성립한다.
    """

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_input_tokens(self) -> int:
        """이 호출의 총 입력 토큰. 세 칸이 겹치지 않으므로 단순 합이다.

        **저장·전송 필드가 아니다.** 저장하면 성분과 합이 어긋난 이력이 생길 수 있고, 그때
        어느 쪽이 맞는지 판단할 근거가 없다. 합이 필요한 곳에서 그때 더한다.

        공급자가 보고한 총입력과 이 값이 어긋날 수 있는 경우는 하나뿐이다 — adapter가 성분을 빼다
        음수를 만나 0으로 깎은 이력(위 클래스 docstring). 그때는 이 값이 더 크고, 그 사실은
        adapter의 경고 로그에만 남는다.
        """
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass(frozen=True)
class Done:
    stop_reason: str


@dataclass(frozen=True)
class Failure:
    code: FailureCode
    message: str


# 공급자 → application → SSE로 그대로 흘러가는 이벤트. 공통 상위 타입을 두지 않는 이유는
# 소비자가 `match`/`isinstance`로 전부를 다루게 강제하기 위해서다(새 이벤트를 추가하면 소비자가
# 컴파일 단계에서 드러난다).
ChatEvent: TypeAlias = (
    TextDelta
    | ThinkingSummary
    | ToolCall
    | ToolResultSummary
    | SearchActivity
    | SearchBudgetExhausted
    | Proposal
    | Usage
    | Done
    | Failure
)


class TurnStatus(StrEnum):
    """진행 중 턴의 영속 상태. 종료 상태 세 개는 다시 바뀌지 않는다."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Turn:
    """한 번의 `send` 실행. 이벤트 스트림의 소유자이며 취소의 단위다.

    `accepted_sequence`는 턴이 시작되기 직전 세션의 마지막 sequence다. 클라이언트는 이 값을
    `after_sequence`로 그대로 써서, 턴 시작과 스트림 연결 사이에 생긴 이벤트를 놓치지도 않고
    이전 턴의 이벤트를 다시 받지도 않는다.
    """

    turn_id: str
    session_id: str
    status: TurnStatus
    accepted_sequence: int
    started_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class SequencedEvent:
    """저장된 이벤트 하나. `sequence`는 세션 안에서 단조 증가하며 SSE의 `id`가 된다."""

    sequence: int
    turn_id: str
    event: ChatEvent
