import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

import type { DocumentRefView, TurnContextPayload } from "../../../entities/assistant";
import { useAssistChat, type AssistChat } from "./use-assist-chat";

export type UseAssistSidebarStateOptions = {
  documentRef: DocumentRefView;
  readContext?: () => TurnContextPayload;
};

/**
 * 사이드바 한 벌의 대화·입력칸 상태. 사이드바가 스스로 만들 수도 있고, 같은 문서를 두 자리(새 전략 안내의 AI 탭과
 * 편집기 AI 열)가 번갈아 보이는 화면은 `AssistSidebarStateProvider` 가 한 번 만들어 그 아래 사이드바들이 함께
 * 그린다 — 자리를 옮겨도 치던 문장과 진행 중 답변이 이어진다(가이드 재리뷰 4).
 */
export type AssistSidebarState = {
  chat: AssistChat;
  /** 입력칸 문장. 되돌아온 질문·추천 질문은 여기서 한 번만 소비된다(가이드 리뷰 3). */
  draft: string;
  setDraft: (text: string) => void;
  /** 추천 질문을 넣는다. 보내지 않는다. */
  pickSuggestion: (suggestion: string) => void;
  /**
   * 추천 질문이 속한 맥락(안내 단계 id)을 알린다. 바뀌면 고치지 않은 채 남은 앞 맥락의 추천 질문을 입력칸에서
   * 지운다. 맥락은 그리는 자리(사이드바)가 알므로 그 자리가 commit 때 부른다. identity 는 바뀌지 않는다.
   */
  noteSuggestionsKey: (key: string | undefined) => void;
  /** 입력칸 문장을 보낸다. 보낼 수 없으면 아무것도 하지 않는다. */
  submitDraft: () => void;
  /**
   * 이 상태를 그리는 사이드바가 지금 보이는지 알린다. 보이는 동안만 대화 목록·이력을 조회한다(`useAssistChat`의
   * `enabled`). 보임 여부의 정본은 사이드바를 품은 자리(편집기 AI 열·안내 탭)이고 사이드바가 commit 때 알린다 —
   * 화면이 사본을 따로 들지 않는다(5차 리뷰 9). identity 는 바뀌지 않는다.
   */
  setVisible: (visible: boolean) => void;
};

type Composer = {
  draft: string;
  /** 마지막으로 넣은 추천 질문. 입력칸이 아직 그 문장 그대로면 사용자가 쓴 글이 아니다. */
  suggested: string | null;
  seenSuggestionsKey: string | undefined;
};

const EMPTY: Composer = { draft: "", suggested: null, seenSuggestionsKey: undefined };

export const useAssistSidebarState = ({
  documentRef,
  readContext,
}: UseAssistSidebarStateOptions): AssistSidebarState => {
  // 처음에는 아무 사이드바도 그리지 않았으므로 보이지 않는다 — 숨은 패널이 조회를 시작하지 않는다.
  const [visible, setVisible] = useState(false);
  const chat = useAssistChat({ documentRef, readContext, enabled: visible });
  const [composer, setComposer] = useState<Composer>(EMPTY);
  const [restoredNonce, setRestoredNonce] = useState<number | null>(null);

  // 되돌아온 질문을 렌더 중에 입력칸으로 옮긴다. effect로 미루면 빈 칸이 한 프레임 보이고,
  // 그 사이 타이핑은 다음 렌더에 덮인다(`frontend/docs/development/react-effects.md`).
  //
  // 왕복이 도는 동안 사용자가 이미 다른 문장을 치고 있으면 덮지 않는다 — 되돌려 받는 문장보다
  // 지금 치고 있는 문장이 새 것이다. 보내지 못한 질문은 배너가 알린다(B-03 2차 리뷰 P3).
  if (chat.draftRestore !== null && chat.draftRestore.nonce !== restoredNonce) {
    setRestoredNonce(chat.draftRestore.nonce);
    if (composer.draft.trim() === "")
      setComposer({ ...composer, draft: chat.draftRestore.text, suggested: null });
  }

  // 맥락(안내 단계)이 바뀌면 고치지 않은 앞 단계 추천 질문을 지운다. 사용자가 고친 문장은 남긴다(가이드 리뷰 6).
  const noteSuggestionsKey = useCallback((key: string | undefined) => {
    setComposer((previous) =>
      previous.seenSuggestionsKey === key
        ? previous
        : {
            draft:
              previous.suggested !== null && previous.draft === previous.suggested
                ? ""
                : previous.draft,
            suggested: null,
            seenSuggestionsKey: key,
          },
    );
  }, []);

  /**
   * 사용자가 직접 쓴 미전송 문장이 있으면 덮지 않고 줄을 바꿔 뒤에 잇는다 — 쓴 글을 경고 없이 지우면 되돌릴 길이
   * 없고, 확인 대화상자는 칩 한 번의 가벼운 동작에 비해 무겁다. 입력칸이 앞서 넣은 추천 질문 그대로이면 사용자의
   * 글이 아니므로 바꿔 넣는다(가이드 리뷰 4).
   */
  const pickSuggestion = (suggestion: string) => {
    setComposer((previous) => {
      const userText = previous.draft.trim() !== "" && previous.draft !== previous.suggested;
      return {
        ...previous,
        draft: userText ? `${previous.draft.trimEnd()}\n${suggestion}` : suggestion,
        suggested: userText ? null : suggestion,
      };
    });
  };

  const submitDraft = () => {
    // 보내는 문장은 지금 그려진 입력칸 그대로다. 비우는 것은 그 사이 들어온 갱신과 겹치지 않게 함수형으로 한다.
    if (chat.running !== null || chat.busy || composer.draft.trim() === "") return;
    chat.send(composer.draft);
    setComposer((previous) => ({ ...previous, draft: "", suggested: null }));
  };

  return {
    chat,
    draft: composer.draft,
    setDraft: (text) => setComposer((previous) => ({ ...previous, draft: text })),
    pickSuggestion,
    noteSuggestionsKey,
    submitDraft,
    setVisible,
  };
};

const SharedAssistSidebarState = createContext<AssistSidebarState | null>(null);

/**
 * 화면이 한 벌 드는 대화·입력칸 상태를 품는다. 상태가 바뀌어도(답변 토큰·입력 글자) 다시 그리는 것은 이 공급자와
 * 상태를 읽는 사이드바뿐이다 — 화면이 상태를 직접 들면 토큰마다 편집 화면 전체(숨은 그래프 탭·디버거 포함)를 다시
 * 그린다. 화면은 자기 트리를 감싸기만 하고, 공급자를 두 갈래(안내·편집기)의 같은 자리에 두어 상태가 이어지게 한다.
 */
export const AssistSidebarStateProvider = ({
  children,
  ...options
}: UseAssistSidebarStateOptions & { children: ReactNode }) => {
  const state = useAssistSidebarState(options);
  return createElement(SharedAssistSidebarState.Provider, { value: state }, children);
};

/** 위쪽 공급자가 든 상태. 공급자 밖이면 null 이고, 그때 사이드바는 스스로 상태를 만든다. */
export const useSharedAssistSidebarState = (): AssistSidebarState | null =>
  useContext(SharedAssistSidebarState);
