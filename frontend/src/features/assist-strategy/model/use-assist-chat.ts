import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useReducer, useState } from "react";

import {
  ASSISTANT_TURN_IN_PROGRESS,
  AssistantRequestError,
  assistantChatReducer,
  assistantRejectionMessage,
  assistantSessionKey,
  assistantTurn,
  assistantSessionQuery,
  assistantSessionsQuery,
  assistantStreamTarget,
  emptyAssistantChatState,
  runningAssistantTurn,
  useAssistantEventStream,
  useCancelAssistantTurn,
  useCreateAssistantSession,
  useStartAssistantTurn,
  type AssistantEventEnvelopeView,
  type AssistantStreamClose,
  type AssistantStreamStatus,
  type AssistantTurnState,
  type DocumentRefView,
  type SessionHistoryView,
  type SessionView,
  type TurnContextPayload,
} from "../../../entities/assistant";
import { assistTranscript, type AssistTranscriptEntry } from "./transcript";

/**
 * 어느 세션을 보고 있는가. `auto`는 "이 문서의 가장 최근 대화"라는 뜻이고, 사용자가 고른 뒤에는
 * 목록이 갱신되어도 그 선택이 남는다. `new`는 아직 서버에 없는 대화다 — 첫 전송에서 만든다.
 */
type Selection =
  { kind: "auto" } | { kind: "new" } | { kind: "session"; id: string };

/**
 * 턴 시작 시점에 실어 보낸 질문과 문서 원문. 원문은 제안 적용 전 확인의 기준이다(spec D9).
 * 결과 설명 세션은 문서를 싣지 않으므로 원문이 없다.
 */
type TurnPrompt = { text: string; sourceText: string | null };

export type UseAssistChatOptions = {
  documentRef: DocumentRefView;
  /**
   * 턴을 시작하는 순간의 편집기 상태. 값이 아니라 함수인 이유는 타이핑마다 사이드바를 다시 그리지 않기 위함이다.
   *
   * 결과 설명 세션(`documentRef.run_id`)은 주지 않는다. 서버가 실행 결과를 읽어 요약하며, 문서를 실으면
   * 422 `assistant.turn_context_mismatch`다(결과 설명 spec R5).
   */
  readContext?: () => TurnContextPayload;
  /**
   * 패널이 보이는가. 꺼져 있으면 대화 목록·이력을 조회하지 않고, 새 스트림도 열지 않는다(진행 중 턴의 스트림은
   * 끝까지 둔다). 상태를 화면 위쪽이 들고 패널이 접히거나 숨는 화면(안내의 AI 탭, 편집기 AI 열)이 쓴다.
   * 기본은 켬이다.
   */
  enabled?: boolean;
};

/** 보내지 못한 질문을 입력칸으로 되돌리는 지시. `nonce`가 바뀔 때만 복원한다. */
export type AssistDraftRestore = { text: string; nonce: number };

export type AssistChat = {
  sessions: readonly SessionView[];
  sessionId: string | null;
  selectSession: (sessionId: string) => void;
  startNewSession: () => void;
  entries: readonly AssistTranscriptEntry[];
  /** 서버가 아직 턴 id를 주지 않은 질문. 도착하면 `entries`로 옮겨 간다. */
  pendingPrompt: string | null;
  /** 서버가 받지 않아 되돌려 줄 질문. 입력칸이 이 값을 다시 채운다. */
  draftRestore: AssistDraftRestore | null;
  running: AssistantTurnState | null;
  /**
   * 화면이 진행을 지켜본 뒤 끝난 턴. 완료를 한 번 announce할 자리다.
   *
   * 이력을 열자마자 "완료"를 읽지 않도록, 진행 중이던 것을 실제로 본 턴만 여기 온다.
   */
  finishedTurn: AssistantTurnState | null;
  busy: boolean;
  rejection: string | null;
  historyFailed: boolean;
  /** 이벤트 스트림의 현재 상태. `exhausted`면 화면이 다시 연결을 권한다(spec D7, B-02 리뷰 P1-1). */
  streamStatus: AssistantStreamStatus;
  /** 상한을 소진한 스트림을 다시 연다. 되살릴지는 화면이 정한다. */
  retryStream: () => void;
  /** 이 대화를 보는 동안 갈래를 좁히지 못해 버린 프레임 수. 0이 아니면 서버와 계약이 어긋났다. */
  droppedFrames: number;
  baseSourceText: (turnId: string) => string | null;
  send: (text: string) => void;
  cancel: () => void;
};

/** 세션 제목은 첫 질문의 한 줄로 만든다. 서버는 빈 제목도 받지만 목록이 구분되지 않는다. */
const sessionTitle = (text: string): string => {
  const line = text.split("\n", 1)[0].trim();
  return line.length > 40 ? `${line.slice(0, 40)}…` : line;
};

/**
 * 사이드바 한 벌의 상태를 조립한다.
 *
 * 서버 이력의 owner는 query cache이고 이 훅이 드는 것은 그 위의 투영(리듀서)과 UI 선택뿐이다
 * (spec D9). 스트림을 여닫는 판단은 투영에서 뽑은 `assistantStreamTarget`이 한다.
 */
export const useAssistChat = ({
  documentRef,
  readContext,
  enabled = true,
}: UseAssistChatOptions): AssistChat => {
  const queryClient = useQueryClient();
  const [selection, setSelection] = useState<Selection>({ kind: "auto" });
  const [prompts, setPrompts] = useState<Record<string, TurnPrompt>>({});
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [rejection, setRejection] = useState<string | null>(null);
  const [droppedFrames, setDroppedFrames] = useState(0);
  const [draftRestore, setDraftRestore] = useState<AssistDraftRestore | null>(
    null,
  );
  const [watchedTurnId, setWatchedTurnId] = useState<string | null>(null);
  const [state, dispatch] = useReducer(
    assistantChatReducer,
    emptyAssistantChatState,
  );

  const sessions = useQuery({ ...assistantSessionsQuery(documentRef), enabled });
  const list = useMemo(() => sessions.data ?? [], [sessions.data]);
  // 목록은 오래된 대화부터 온다 — 문서를 다시 열면 마지막 대화를 이어 본다.
  const sessionId =
    selection.kind === "session"
      ? selection.id
      : selection.kind === "new"
        ? null
        : (list.at(-1)?.session_id ?? null);

  // 아직 세션이 없으면 조회하지 않는다. 빈 id는 `enabled: false`인 동안 쓰이지 않는 자리 표시다.
  const history = useQuery({
    ...assistantSessionQuery(sessionId ?? ""),
    enabled: enabled && sessionId !== null,
  });

  /**
   * 보는 대화를 바꾼다. 선택과 투영 비우기를 같은 호출에서 한다.
   *
   * effect로 미루면 그 사이에 들어온 이벤트·턴이 reset에 쓸려 나간다 — 세션을 만든 직후의 턴 시작
   * 응답이 같은 배치에 담기면 새 세션의 첫 턴이 사라졌다.
   */
  const openSession = (next: string | null) => {
    setSelection(
      next === null ? { kind: "new" } : { kind: "session", id: next },
    );
    dispatch({ type: "session", sessionId: next });
  };

  /** 사용자가 대화를 바꿀 때. 앞 대화에 매달린 질문과 거부 문구를 함께 버린다. */
  const switchSession = (next: string | null) => {
    setPendingPrompt(null);
    setRejection(null);
    setDroppedFrames(0);
    setDraftRestore(null);
    setWatchedTurnId(null);
    // 턴 시점 원문은 항목 하나가 수 KB다. 앞 대화의 턴은 다시 그려지지 않으므로 함께 버린다.
    setPrompts({});
    openSession(next);
  };

  /**
   * 목록에서 저절로 고른 대화(auto)가 바뀌면 투영을 그 자리에서 맞춘다.
   *
   * passive effect로 미루면 커밋과 reset 사이에 한 프레임이 생기고, 그 틈에 들어온 이벤트가
   * 쓸려 나간다(`frontend/docs/development/react-effects.md`, B-03 리뷰 P3). React가 권하는 "입력이 바뀔 때 렌더
   * 중에 상태를 조정하는" 자리이며, 리듀서가 같은 id에는 아무 것도 하지 않으므로 한 번에 수렴한다.
   */
  if (sessionId !== state.sessionId) {
    dispatch({ type: "session", sessionId });
  }

  // 진행을 지켜본 턴만 기억한다 — 이력을 열자마자 완료를 알리지 않기 위해서다.
  const runningNow = runningAssistantTurn(state);
  if (runningNow !== null && runningNow.turnId !== watchedTurnId) {
    setWatchedTurnId(runningNow.turnId);
  }

  useEffect(() => {
    if (history.data !== undefined) {
      dispatch({ type: "history", history: history.data });
    }
  }, [history.data]);

  const onEvent = useCallback(
    (envelope: AssistantEventEnvelopeView) =>
      dispatch({ type: "event", envelope }),
    [],
  );
  const onHistory = useCallback(
    (value: SessionHistoryView) =>
      dispatch({ type: "history", history: value }),
    [],
  );

  /**
   * 스트림이 닫힌 사정 중 화면이 쥐는 것은 버린 프레임 수뿐이다.
   *
   * 사유(`exhausted`·`rejected`)는 훅의 `status`가 이미 들고 있고, 턴의 최종 상태는 이력이 정한다 —
   * 여기서 다시 세면 같은 사실이 두 곳에 산다.
   */
  const onClose = useCallback((close: AssistantStreamClose) => {
    if (close.droppedFrames > 0) {
      setDroppedFrames((previous) => previous + close.droppedFrames);
    }
  }, []);

  const { status: streamStatus, retry: retryStream } = useAssistantEventStream({
    // 접힌 동안에도 진행 중인 턴의 스트림은 끊지 않는다(B-04 리뷰 P3) — 답이 끝나면 다시 열지 않는다.
    target: enabled || runningNow !== null ? assistantStreamTarget(state) : null,
    lastSequence: state.lastSequence,
    onEvent,
    onHistory,
    onClose,
  });

  const createSession = useCreateAssistantSession();
  const startTurn = useStartAssistantTurn();
  const cancelTurn = useCancelAssistantTurn();
  const running = runningNow;
  const finishedTurn =
    running === null && watchedTurnId !== null
      ? assistantTurn(state, watchedTurnId)
      : null;
  // 대화 목록을 읽는 동안 보내면 이어 쓸 대화를 모른 채 새 대화를 만든다. 목록이 올 때까지 보내기·추천 질문을
  // 막는다(최종 리뷰 3). 꺼진 패널은 목록을 읽지 않으므로 막지 않는다.
  const busy =
    createSession.isPending || startTurn.isPending || (enabled && sessions.isPending);

  const promptTexts = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(prompts).map(([turnId, prompt]) => [
          turnId,
          prompt.text,
        ]),
      ),
    [prompts],
  );
  const entries = useMemo(
    () => assistTranscript(state, promptTexts),
    [state, promptTexts],
  );

  const beginTurn = (id: string, text: string) => {
    const context = readContext?.();
    startTurn.mutate(
      {
        sessionId: id,
        request: context === undefined ? { text } : { text, context },
      },
      {
        onSuccess: (turn) => {
          setPrompts((previous) => ({
            ...previous,
            [turn.turn_id]: {
              text,
              sourceText: context?.source_text ?? null,
            },
          }));
          setPendingPrompt(null);
          dispatch({ type: "turn", turn });
        },
        onError: (error) => {
          setPendingPrompt(null);
          // 이미 도는 턴이 있다는 답은 배너가 아니라 이력으로 따라잡을 신호다(spec D7).
          if (
            error instanceof AssistantRequestError &&
            error.code === ASSISTANT_TURN_IN_PROGRESS
          ) {
            // 이 질문은 서버에 닿지 않았다. 입력칸으로 되돌리지 않으면 친 문장이 어디에도 남지
            // 않고, 사용자는 진행 중인 **다른** 턴의 답을 자기 질문의 답으로 읽는다(리뷰 P2).
            setDraftRestore({ text, nonce: Date.now() });
            setRejection(assistantRejectionMessage(error));
            void queryClient.invalidateQueries({
              queryKey: assistantSessionKey(id),
            });
            return;
          }
          setRejection(assistantRejectionMessage(error));
        },
      },
    );
  };

  const send = (text: string) => {
    const trimmed = text.trim();
    if (trimmed === "" || running !== null || busy) return;
    setRejection(null);
    setPendingPrompt(trimmed);
    if (sessionId !== null) {
      beginTurn(sessionId, trimmed);
      return;
    }
    createSession.mutate(
      { document_ref: documentRef, title: sessionTitle(trimmed) },
      {
        onSuccess: (created) => {
          openSession(created.session_id);
          beginTurn(created.session_id, trimmed);
        },
        onError: (error) => {
          setPendingPrompt(null);
          setRejection(assistantRejectionMessage(error));
        },
      },
    );
  };

  const cancel = () => {
    if (sessionId === null || running === null) return;
    cancelTurn.mutate(
      { sessionId, turnId: running.turnId },
      {
        onSuccess: (turn) => dispatch({ type: "turn", turn }),
        onError: (error) => setRejection(assistantRejectionMessage(error)),
      },
    );
  };

  return {
    sessions: list,
    sessionId,
    selectSession: switchSession,
    startNewSession: () => switchSession(null),
    entries,
    pendingPrompt,
    draftRestore,
    running,
    finishedTurn,
    busy,
    rejection,
    historyFailed: history.isError,
    streamStatus,
    retryStream,
    droppedFrames,
    baseSourceText: (turnId: string) => prompts[turnId]?.sourceText ?? null,
    send,
    cancel,
  };
};
