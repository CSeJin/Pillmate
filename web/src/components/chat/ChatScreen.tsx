"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, DEFAULT_MESSAGES } from "@/lib/api";
import {
  chatApi,
  chatTitle,
  loadAllMessages,
  newRequestId,
  replyFromResponse,
  toUiMessages,
  type ChatSummary,
  type UiMessage,
} from "@/lib/chat";
import { autoNavigateHref } from "@/lib/reply";
import { CAUTION } from "@/lib/copy";
import { ReplyCards } from "./ReplyCards";
import styles from "./ChatScreen.module.css";

type Failure = {
  error: ApiError;
  chatId: string;
  content: string;
  requestId: string;
  userMessageId: string;
};

/** 같은 요청 ID로 다시 보내도 되는 오류: 서버가 저장된 결과를 돌려주거나 처리 중이라고 알린다 */
const SAME_REQUEST_RETRY = new Set(["timeout", "busy", "network", "server"]);
/** 새 답변을 읽을 시간 */
export const AUTO_NAVIGATE_DELAY_MS = 1000;

function errorOf(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError("server", null, DEFAULT_MESSAGES.server);
}

export function ChatScreen() {
  const router = useRouter();
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [chatId, setChatId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const navTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let alive = true;
    chatApi
      .list()
      .then((page) => alive && setChats(page.items))
      .catch((e: unknown) => alive && setLoadError(errorOf(e).message));
    return () => {
      alive = false;
      abortRef.current?.abort();
      if (navTimer.current) clearTimeout(navTimer.current);
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, pending]);

  async function openChat(id: string) {
    if (pending || id === chatId) return;
    setChatId(id);
    setFailure(null);
    setLoadError(null);
    setMessages([]);
    try {
      setMessages(toUiMessages(await loadAllMessages(id)));
    } catch (e) {
      setLoadError(errorOf(e).message);
    }
  }

  function startNew() {
    if (pending) return;
    setChatId(null);
    setMessages([]);
    setFailure(null);
    setLoadError(null);
  }

  const deliver = useCallback(
    async (
      target: string,
      content: string,
      requestId: string,
      userMessageId: string,
      confirm = false,
    ) => {
      setPending(true);
      setFailure(null);
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const res = await chatApi.send(
          { chat_id: target, content, client_request_id: requestId, confirm_profile: confirm },
          controller.signal,
        );
        const reply = replyFromResponse(res);
        setMessages((list) => [
          ...list.map((m) =>
            m.id === userMessageId && m.role === "user"
              ? { id: res.user_message_id || m.id, role: "user" as const, content: m.content }
              : m,
          ),
          { id: res.message_id, role: "ai", reply },
        ]);
        const href = autoNavigateHref(reply); // 새로 도착한 답변에서만 이동
        if (href) navTimer.current = setTimeout(() => router.push(href), AUTO_NAVIGATE_DELAY_MS);
      } catch (e) {
        if (controller.signal.aborted && !(e instanceof ApiError)) return;
        setFailure({ error: errorOf(e), chatId: target, content, requestId, userMessageId });
      } finally {
        setPending(false);
      }
    },
    [router],
  );

  async function onSubmit(event?: React.FormEvent) {
    event?.preventDefault();
    const content = draft.trim();
    if (!content || pending) return;
    let target = chatId;
    if (!target) {
      try {
        const chat = await chatApi.create(chatTitle(content));
        target = chat.id;
        setChatId(chat.id);
        setChats((list) => [chat, ...list.filter((c) => c.id !== chat.id)]);
      } catch (e) {
        setLoadError(errorOf(e).message);
        return;
      }
    }
    const userMessageId = `local-${newRequestId()}`;
    setDraft("");
    setMessages((list) => [...list, { id: userMessageId, role: "user", content }]);
    await deliver(target, content, newRequestId(), userMessageId);
  }

  function retry(confirmProfile = false) {
    if (!failure) return;
    const sameId = !confirmProfile && SAME_REQUEST_RETRY.has(failure.error.kind);
    void deliver(
      failure.chatId,
      failure.content,
      sameId ? failure.requestId : newRequestId(),
      failure.userMessageId,
      confirmProfile,
    );
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void onSubmit();
    }
  }

  const profileChanged = failure?.error.code === "profile_changed";

  return (
    <div className={styles.screen}>
      <nav className={styles.history} aria-label="상담 목록">
        <button type="button" className={styles.newChat} onClick={startNew} disabled={pending}>
          + 새 상담
        </button>
        <ul>
          {chats.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                className={
                  c.id === chatId ? `${styles.chatItem} ${styles.active}` : styles.chatItem
                }
                aria-current={c.id === chatId ? "true" : undefined}
                onClick={() => void openChat(c.id)}
                disabled={pending}
              >
                {c.title}
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <section className={styles.conversation} aria-label="대화">
        <div className={styles.messages} aria-live="polite">
          {messages.length === 0 && !pending && (
            <div className={styles.empty}>
              <p>증상이나 드시는 약을 알려 주세요.</p>
              <p className={styles.hint}>
                예: &ldquo;70대인데 와파린 먹고 있어요. 이부프로펜 먹어도 돼요?&rdquo;
              </p>
            </div>
          )}
          {messages.map((m) =>
            m.role === "user" ? (
              <p key={m.id} className={styles.user}>
                {m.content}
              </p>
            ) : (
              <div key={m.id} className={styles.ai}>
                <ReplyCards reply={m.reply} />
              </div>
            ),
          )}
          {pending && (
            <p className={styles.waiting} role="status">
              답변을 만드는 중입니다… 약 정보를 확인하느라 1분 가까이 걸릴 수 있어요.
            </p>
          )}
          {loadError && (
            <p role="alert" className={styles.error}>
              {loadError}
            </p>
          )}
          {failure && (
            <div role="alert" className={styles.error}>
              <p>{failure.error.message}</p>
              {failure.error.kind === "unauthorized" ? (
                <Link href="/login?next=/chat">다시 로그인</Link>
              ) : profileChanged ? (
                <div className={styles.errorActions}>
                  <button type="button" onClick={() => retry(true)}>
                    기존 상담 정보로 계속
                  </button>
                  <button type="button" onClick={startNew}>
                    새 상담 시작
                  </button>
                </div>
              ) : failure.error.kind !== "bad_request" ? (
                <button type="button" onClick={() => retry()}>
                  다시 시도
                </button>
              ) : null}
            </div>
          )}
          <div ref={endRef} />
        </div>

        <form className={styles.composer} onSubmit={onSubmit}>
          <label htmlFor="chat-input" className={styles.srOnly}>
            메시지
          </label>
          <textarea
            id="chat-input"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            maxLength={8000}
            rows={2}
            placeholder="증상, 나이, 드시는 약을 알려 주세요"
            disabled={pending}
          />
          <button type="submit" disabled={pending || !draft.trim()}>
            보내기
          </button>
        </form>
        <p className={styles.caution}>{CAUTION}</p>
      </section>
    </div>
  );
}
