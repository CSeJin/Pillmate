/**
 * 채팅 목록·기록 API와 기록 → 화면 메시지 변환.
 * 응답 모양은 backend/api/chats.py (OpenAPI에 응답 모델이 없어 여기서 정한다).
 */
import { api, request, type ChatReply, type ChatRequest } from "@/lib/api";
import type { ReplyView } from "@/lib/reply";

export type ChatSummary = { id: string; title: string; updated_at?: string };
export type ChatPage = { items: ChatSummary[]; next_cursor: string | null };

export type StoredMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  metadata?: Record<string, unknown> | null;
  sequence: number;
  request_id?: string | null;
};
export type MessagePage = { items: StoredMessage[]; next_cursor: number | null };

export type UiMessage =
  | { id: string; role: "user"; content: string; pending?: boolean }
  | { id: string; role: "ai"; reply: ReplyView };

export const chatApi = {
  list: (cursor?: string) =>
    request<ChatPage>(`/api/chats${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`),
  create: (title: string) =>
    request<ChatSummary>("/api/chats", { method: "POST", body: { title } }),
  messages: (chatId: string, cursor = 0) =>
    request<MessagePage>(`/api/chats/${encodeURIComponent(chatId)}/messages?cursor=${cursor}`),
  send: (body: ChatRequest, signal?: AbortSignal) => api.diagnosis(body, signal),
  /** 상담과 그 대화 기록 삭제 (되돌릴 수 없음) */
  remove: (chatId: string) =>
    request<void>(`/api/diagnosis/${encodeURIComponent(chatId)}`, { method: "DELETE" }),
};

/** 대화 기록 전체 (100개씩 이어 받음) */
export async function loadAllMessages(chatId: string): Promise<StoredMessage[]> {
  const out: StoredMessage[] = [];
  let cursor = 0;
  for (let page = 0; page < 50; page++) {
    const res = await chatApi.messages(chatId, cursor);
    out.push(...res.items);
    if (res.next_cursor == null) break;
    cursor = res.next_cursor;
  }
  return out;
}

export function replyFromMetadata(
  content: string,
  metadata?: Record<string, unknown> | null,
): ReplyView {
  const meta = (metadata ?? {}) as Partial<ReplyView>;
  return {
    content,
    data_sources: meta.data_sources ?? null,
    action: meta.action ?? null,
    data_version: meta.data_version ?? null,
    reasoning_trace: meta.reasoning_trace ?? null,
    details_omitted: meta.details_omitted ?? null,
    progress: meta.progress ?? null,
  };
}

export function toUiMessages(rows: StoredMessage[]): UiMessage[] {
  return rows.map((row) =>
    row.role === "user"
      ? { id: row.id, role: "user", content: row.content }
      : { id: row.id, role: "ai", reply: replyFromMetadata(row.content, row.metadata) },
  );
}

export function replyFromResponse(res: ChatReply): ReplyView {
  return {
    content: res.content,
    data_sources: res.data_sources ?? null,
    action: res.action ?? null,
    data_version: res.data_version ?? null,
    reasoning_trace: res.reasoning_trace ?? null,
    details_omitted: res.details_omitted ?? null,
    progress: res.progress ?? null,
  };
}

/** 새 상담 제목: 첫 질문 앞부분 */
export function chatTitle(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > 30 ? `${clean.slice(0, 30)}…` : clean || "새 상담";
}

export function newRequestId(): string {
  return crypto.randomUUID();
}
