"use client";

/**
 * 상담 목록 (메뉴바와 채팅 화면이 함께 쓴다).
 * - 메뉴바: 목록을 그리고 `/chat?id=<상담>`으로 연다. 지금 보고 있는 상담(activeId)을 강조한다.
 * - 채팅 화면: 새 상담을 만들거나 답을 받으면 upsert로 목록 맨 위에 올리고, 보고 있는 상담을 setActiveId로 알린다.
 * Provider가 없으면(단위 테스트) 빈 목록과 아무것도 하지 않는 함수.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useAuth } from "@/lib/auth";
import { chatApi, type ChatSummary } from "@/lib/chat";

type ChatListValue = {
  chats: ChatSummary[];
  activeId: string | null;
  error: string | null;
  setActiveId: (id: string | null) => void;
  upsert: (chat: ChatSummary) => void;
  /** 서버에서 지우고 목록에서 뺀다. 실패하면 ApiError를 던진다 */
  remove: (id: string) => Promise<void>;
  refresh: () => void;
};

const noop = () => {};
const EMPTY: ChatListValue = {
  chats: [],
  activeId: null,
  error: null,
  setActiveId: noop,
  upsert: noop,
  remove: async () => {},
  refresh: noop,
};

const ChatListContext = createContext<ChatListValue>(EMPTY);

export function ChatListProvider({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (status !== "authenticated") return;
    let alive = true;
    chatApi
      .list()
      .then((page) => {
        if (!alive) return;
        setChats(page.items);
        setError(null);
      })
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [status, version]);

  const upsert = useCallback((chat: ChatSummary) => {
    setChats((list) => [chat, ...list.filter((c) => c.id !== chat.id)]);
  }, []);
  const remove = useCallback(async (id: string) => {
    await chatApi.remove(id);
    setChats((list) => list.filter((c) => c.id !== id));
  }, []);
  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo(
    () => ({
      chats: status === "authenticated" ? chats : [],
      activeId,
      error,
      setActiveId,
      upsert,
      remove,
      refresh,
    }),
    [status, chats, activeId, error, upsert, remove, refresh],
  );
  return <ChatListContext.Provider value={value}>{children}</ChatListContext.Provider>;
}

export const useChatList = () => useContext(ChatListContext);
