"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { memberLabel } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useChatList } from "@/lib/chat-list";
import { NAV_ITEMS } from "@/lib/nav";
import styles from "./Sidebar.module.css";

function Avatar() {
  return (
    <svg className={styles.avatar} viewBox="0 0 64 64" aria-hidden="true">
      <circle
        cx="32"
        cy="32"
        r="31"
        fill="var(--color-bg)"
        stroke="var(--color-border)"
        strokeWidth="2"
      />
      <circle cx="32" cy="25" r="10" fill="none" stroke="var(--color-primary)" strokeWidth="3" />
      <path
        d="M14 52c3-9 10-13 18-13s15 4 18 13"
        fill="none"
        stroke="var(--color-primary)"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { status, member, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [chatOpen, setChatOpen] = useState(true);
  const { chats, activeId, remove } = useChatList();
  const [deleting, setDeleting] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function onDelete(id: string, title: string) {
    if (
      !window.confirm(
        `'${title}' 상담을 삭제할까요?\n대화 기록도 함께 지워지며 되돌릴 수 없습니다.`,
      )
    )
      return;
    setDeleting(id);
    setDeleteError(null);
    try {
      await remove(id);
      if (id === activeId) router.push("/chat");
    } catch (e) {
      setDeleteError(e instanceof Error ? e.message : "삭제하지 못했습니다.");
    } finally {
      setDeleting(null);
    }
  }
  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);

  async function onLogout() {
    await logout();
    router.replace("/login");
  }

  const [chat, ...rest] = NAV_ITEMS;
  return (
    <div className={styles.panel}>
      <Link href="/" className={styles.brand} onClick={onNavigate} aria-label="Pillmate 처음 화면">
        {/* eslint-disable-next-line @next/next/no-img-element -- 작은 로고는 원본 그대로 */}
        <img src="/brand/wordmark.png" alt="" width={140} height={21} decoding="async" />
      </Link>

      <div className={styles.account}>
        <Avatar />
        {status === "authenticated" ? (
          <>
            <span className={styles.email}>{memberLabel(member)}</span>
            <button type="button" className={styles.textButton} onClick={onLogout}>
              로그아웃
            </button>
          </>
        ) : (
          <div className={styles.authLinks}>
            <Link href="/login" className={styles.login} onClick={onNavigate}>
              로그인
            </Link>
            <span aria-hidden="true">·</span>
            <Link href="/signup" className={styles.login} onClick={onNavigate}>
              회원가입
            </Link>
          </div>
        )}
      </div>

      <nav aria-label="주 메뉴" className={styles.nav}>
        <div className={styles.group}>
          <div className={styles.row}>
            <Link
              href={chat.href}
              className={isActive(chat.href) ? `${styles.link} ${styles.active}` : styles.link}
              aria-current={isActive(chat.href) ? "page" : undefined}
              onClick={onNavigate}
            >
              {chat.label}
            </Link>
            <button
              type="button"
              className={styles.caret}
              aria-expanded={chatOpen}
              aria-controls="chat-history"
              aria-label={chatOpen ? "상담 목록 접기" : "상담 목록 펼치기"}
              onClick={() => setChatOpen((v) => !v)}
            >
              <span aria-hidden="true">{chatOpen ? "▾" : "▸"}</span>
            </button>
          </div>
          {chatOpen && (
            <div id="chat-history" className={styles.history}>
              <Link href="/chat" className={styles.newChat} onClick={onNavigate}>
                + 새 상담
              </Link>
              {status === "authenticated" && chats.length > 0 && (
                <ul className={styles.chats} aria-label="지난 상담">
                  {chats.map((c) => {
                    const current = pathname === "/chat" && c.id === activeId;
                    return (
                      <li key={c.id} className={styles.chatRow}>
                        <Link
                          href={`/chat?id=${encodeURIComponent(c.id)}`}
                          className={
                            current ? `${styles.chatItem} ${styles.chatActive}` : styles.chatItem
                          }
                          aria-current={current ? "true" : undefined}
                          title={c.title}
                          onClick={onNavigate}
                        >
                          {c.title}
                        </Link>
                        <button
                          type="button"
                          className={styles.deleteChat}
                          aria-label={`'${c.title}' 상담 삭제`}
                          title="상담 삭제"
                          disabled={deleting === c.id}
                          onClick={() => void onDelete(c.id, c.title)}
                        >
                          <span aria-hidden="true">×</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
              {deleteError && (
                <p role="alert" className={styles.muted}>
                  {deleteError}
                </p>
              )}
            </div>
          )}
        </div>
        {rest.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className={isActive(item.href) ? `${styles.link} ${styles.active}` : styles.link}
            aria-current={isActive(item.href) ? "page" : undefined}
            onClick={onNavigate}
          >
            {item.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
